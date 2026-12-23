"""
BioPoint bill of quantities per pathway, hand-checked.

Reference case: 10 t dry solids/d at 20% dry solids (50 wet t/d), 70% volatile, 12 MJ/kg.
"""
import logging
import math
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "apps" / "biosolids_app"
for p in (str(ROOT), str(APP)):
    if p not in sys.path:
        sys.path.insert(0, p)
logging.disable(logging.CRITICAL)

from core.boq import boq_to_csv, boqs_to_xlsx
from engine.input_schema import BioPointV1Inputs, FeedstockInputsV2, AssetInputs, StrategicInputs
from engine.biopoint_v1_runner import run_biopoint_v1
from engine.boq import build_pathway_boq, build_all_boqs, BPBasis, EXCLUSIONS
from engine.quantities import pathway_quantities

CURRENCY = re.compile(r"\$|AUD|CAPEX|OPEX|NPV|\bcost|\bprice|revenue", re.I)


def _run(ds=10.0, ad=True):
    r = run_biopoint_v1(BioPointV1Inputs(
        feedstock=FeedstockInputsV2(dry_solids_tpd=ds, dewatered_ds_percent=20.0, volatile_solids_percent=70.0,
                                    gross_calorific_value_mj_per_kg_ds=12.0),
        assets=AssetInputs(anaerobic_digestion_present=ad, average_transport_distance_km=50.0),
        strategic=StrategicInputs()))
    return {fs.flowsheet_id: fs for fs in r["flowsheets"]}


def _q(boq, text, section=None):
    i = boq.find(text, section)
    assert i is not None, text
    return i.quantity


def test_every_pathway_builds_with_all_sections():
    fss = _run()
    assert len(fss) == 11
    for fid, fs in fss.items():
        boq = build_pathway_boq(fs)
        for s in "ABCDEFG":
            assert boq.section(s), (fid, s)
        assert len(boq.section("G")) == len(EXCLUSIONS)
        for i in boq.items:
            assert i.quantity is None or math.isfinite(i.quantity), (fid, i.description)
            if i.section != "F":
                assert i.quantity is None or i.quantity >= 0, (fid, i.description, i.quantity)


def test_cake_reception():
    boq = build_pathway_boq(_run()["FS01"])
    assert abs(_q(boq, "Cake reception bunkers", "B") - 50 * 3 / 1.05) < 0.1            # 142.9 m³
    assert boq.find("No new electrical load", "D") is not None                          # baseline adds no plant


def test_dryer_and_pyrolysis_sizing():
    fs = _run()["FS04"]
    boq = build_pathway_boq(fs)
    water_kg_d = (50 - 10 / 0.87) * 1000                                                # 38,506 kg/d
    assert abs(fs.drying_calc.water_removed_kg_per_day - water_kg_d) < 5
    dryer = boq.find("Sludge dryers", "C")
    assert dryer.quantity == 1 and "1,888 kg water/h" in dryer.basis                    # 1,604 ÷ 0.85
    assert abs(_q(boq, "Dryer heat input", "C") - water_kg_d * 0.8 / 0.75 / 24 / 0.85) < 1.0   # 2,013 kW
    line = boq.find("Pyrolysis lines", "C")
    assert line.quantity == 1 and "11.8 t dry solids/d" in line.basis                   # 10 ÷ 0.85
    assert abs(_q(boq, "Biochar storage silos", "B") - fs.mass_balance.residual_wet_mass_tpd * 7 / 0.30) < 0.1
    assert boq.find("Thermal oxidiser", "C") is not None


def test_line_counts_scale_with_throughput():
    small, large = _run(10.0)["FS04"], _run(80.0)["FS04"]
    assert _q(build_pathway_boq(small), "Pyrolysis lines", "C") == 1
    big = build_pathway_boq(large)
    assert _q(big, "Pyrolysis lines", "C") == math.ceil(80 / 0.85 / 25)                 # 4
    assert _q(big, "Sludge dryers", "C") == math.ceil(8 * 1604.4 / 0.85 / 4000)         # 4
    assert _q(build_pathway_boq(_run(80.0)["FS09"]), "Fluidised bed incineration lines", "C") == 1


def test_digesters_only_where_the_site_has_none():
    with_ad = build_pathway_boq(_run(ad=True)["FS02"])
    assert with_ad.find("Anaerobic digesters", "B") is None
    assert any("existing anaerobic digesters are retained" in a for a in with_ad.process_assumptions)
    without = build_pathway_boq(_run(ad=False)["FS02"])
    assert abs(_q(without, "Anaerobic digesters", "B") - 10 / 0.05 * 20) < 0.1          # 4,000 m³
    d = (4 * 2000 / (math.pi * 0.7)) ** (1 / 3)
    assert f"{d:.1f} m diameter" in without.find("Anaerobic digesters", "B").basis      # 15.4 m
    assert _q(without, "Total structural concrete", "E") > _q(with_ad, "Total structural concrete", "E")


def test_chp_listed_from_the_energy_balance():
    fs = _run()["FS02"]
    boq = build_pathway_boq(fs)
    chp = boq.find("Combined heat and power units", "C")
    assert chp.quantity == 1 and f"{fs.energy_balance.chp_capacity_kwe:,.0f} kWe" in chp.basis


def test_htc_sizing_and_sidestream_warning():
    fs = _run()["FS11"]
    boq = build_pathway_boq(fs)
    feed = 50 / 1.05 / 24 / 0.85                                                         # 2.33 m³/h
    r = boq.find("HTC reactors", "C")
    assert r.quantity == 2 and f"{feed * 4 / 2:,.1f} m³ each" in r.basis
    # sidestream plant is sized: load = 10 t/d × 5% N × 40% to liquor = 200 kg N/d → 400 m³ at 0.5 kg N/m³·d
    assert abs(_q(boq, "Sidestream nitrogen treatment reactors", "B") - 400.0) < 0.1
    assert boq.find("Sidestream aeration blowers", "C") is not None
    assert boq.find("Sidestream reactors: wall concrete", "E") is not None
    assert abs(_q(boq, "Sidestream alkalinity", "F") - 200 * 7.14 * 0.365) < 0.1
    assert any("estimated from feed nitrogen" in w for w in boq.warnings)


def test_sidestream_sizing_by_hand():
    from engine.sidestream import size_sidestream, SidestreamBasis
    sz = size_sidestream(n_load_kg_d=212.0)
    assert sz.reactor_volume_m3 == 424.0 and not sz.load_estimated and sz.flow_estimated
    assert abs(sz.o2_kg_d - 212 * 4.6) < 1e-6                                           # 975 kg O2/d
    assert abs(sz.air_nm3_h - 975.2 * 1.3 / 24 / (0.279 * 0.12)) < 0.5                  # 1,578 Nm³/h
    assert 30 < sz.blower_kw < 42                                                        # about 36 kW at 60 kPa
    assert abs(sz.alkalinity_kg_d - 212 * 7.14) < 1e-6
    assert sz.flow_m3_d == 212.0                                                         # at 1,000 mg/L
    low = size_sidestream(n_load_kg_d=212.0, basis=SidestreamBasis(o2_per_kg_n=1.9))     # deammonification
    assert abs(low.air_nm3_h / sz.air_nm3_h - 1.9 / 4.6) < 1e-6


def test_configuration_boq_has_sized_sidestream_electrical_and_civil():
    from engine.mad_compare import run_comparison, ComparisonSiteInputs
    from engine.config_boq import build_config_boqs
    r = run_comparison(ComparisonSiteInputs(), None, ["base", "pre_thp", "solidstream"])
    boqs = {b.technology_codes[0]: b for b in build_config_boqs(r)}
    ss, cr = boqs["solidstream"], r.configs["solidstream"]
    assert abs(_q(ss, "Sidestream nitrogen treatment reactors", "B") - cr.centrate_nh4_kg_per_d / 0.5) < 0.1
    duty = _q(ss, "Duty motor load", "D")
    assert abs(_q(ss, "Estimated maximum demand", "D") - duty * 0.85 * 1.10 / 0.90) < 0.5
    parts = sum(i.quantity for i in ss.section("E")
                if i.unit == "m³" and ("wall concrete" in i.description or "slab concrete" in i.description))
    assert abs(_q(ss, "Total structural concrete", "E") - parts) < 0.01
    # the electrical load the configuration adds is its parasitic power less the base case's
    added = (cr.elec_gross_kw - cr.elec_net_kw) - (r.configs["base"].elec_gross_kw - r.configs["base"].elec_net_kw)
    line = ss.find("Electrical load added by the new process equipment", "C")
    assert (line is not None) == (added > 0.5)
    assert boqs["base"].find("Electrical load added by the new process equipment", "C") is None


def test_tier1_report_carries_the_bill_of_quantities():
    import io
    from streamlit.testing.v1 import AppTest
    from pypdf import PdfReader
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "biopoint_harness.py"), default_timeout=600)
    at.session_state["bp_page_mod"] = "page_07_mad"; at.run()
    [b for b in at.button if "Run" in b.label][0].click().run()
    at.session_state["bp_page_mod"] = "page_09_compare"; at.run()
    [b for b in at.button if "Run Comparison" in b.label][0].click().run()
    at.session_state["bp_page_mod"] = "page_11_report"; at.run()
    [b for b in at.button if "Generate Tier 1" in b.label][0].click().run()
    assert not at.exception, [str(e.value)[:300] for e in at.exception]
    text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(bytes(at.session_state["t1_report_pdf"]))).pages)
    assert "Bill of Quantities" in text and "Recommended configuration in full" in text
    for word in ("Sidestream nitrogen treatment reactors", "Estimated maximum demand", "Total structural concrete",
                 "Annual operating quantities", "Not quantified"):
        assert word.replace("\n", " ") in " ".join(text.split()), word
    assert not re.search(r"\$\s?[\d,.]+|CAPEX|OPEX", text)


def test_electrical_follows_the_load_list():
    boq = build_pathway_boq(_run()["FS04"])
    duty = _q(boq, "Duty motor load", "D")
    assert abs(_q(boq, "Estimated maximum demand", "D") - duty * 0.85 * 1.10 / 0.90) < 0.5
    assert any("Process power in section F is therefore lower" in w for w in boq.warnings)


def test_operating_quantities_match_the_balance():
    fs = _run()["FS04"]
    boq, q = build_pathway_boq(fs), pathway_quantities(fs)
    assert _q(boq, "Residual to disposal", "F") == q["Residual to disposal (wet t/yr)"]
    assert _q(boq, "Haulage", "F") == q["Haulage (t·km/yr)"]
    assert _q(boq, "Product: biochar", "F") == q["Product (t/yr)"]
    assert abs(_q(boq, "Truck loads", "F") - fs.mass_balance.residual_wet_mass_tpd * 365 / 20) <= 1


def test_basis_is_editable():
    fs = _run(80.0)["FS04"]
    assert _q(build_pathway_boq(fs, basis=BPBasis(pyrolysis_max_line_tds_d=50.0)), "Pyrolysis lines", "C") == 2


def test_no_currency_and_workbook_of_all_pathways():
    fss = list(_run().values())
    boqs = build_all_boqs(fss)
    for boq in boqs:
        assert not CURRENCY.search(boq_to_csv(boq)), boq.title
    with tempfile.TemporaryDirectory() as d:
        path = boqs_to_xlsx(boqs, os.path.join(d, "boq.xlsx"))
        from openpyxl import load_workbook
        assert len(load_workbook(path).sheetnames) == len(boqs)


def test_rankings_page_shows_the_boq():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "biopoint_harness.py"), default_timeout=300)
    at.session_state["bp_page_mod"] = "page_01_inputs"; at.run()
    at.session_state["bp_page_mod"] = "page_02_results"; at.run()
    assert not at.exception, [str(e.value)[:200] for e in at.exception]
    assert any("Bill of quantities" in s.value for s in at.subheader)
    labels = [e.label for e in at.expander]
    assert any(l.startswith("C. Mechanical equipment") for l in labels)
    assert any(l.startswith("F. Annual operating quantities") for l in labels)


if __name__ == "__main__":
    fns = [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn(); print(f"  PASS {fn.__name__}")
        except Exception as e:  # noqa: BLE001
            failed += 1; print(f"  FAIL {fn.__name__}: {str(e)[:400]}")
    print(f"{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
