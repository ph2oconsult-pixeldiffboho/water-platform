"""
One bill of quantities standard across the suite.

Every product builds a core.boq.BillOfQuantities with the same sections, exports through
the same CSV and Excel writers, carries its sizing basis, and contains no currency.
Also covers the BioPoint digestion configuration BoQ.
"""
import logging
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

from core.boq import BillOfQuantities, SECTION_TITLES, boq_to_csv, boqs_to_xlsx

CURRENCY = re.compile(r"\$|\bAUD\b|CAPEX|OPEX|NPV|\bcost|\bprice|revenue", re.I)


def _waterpoint():
    from tests.support.sample_project import make_project
    from core.boq import boq_for_scenario
    project = make_project(techs=(("bnr", "BNR"), ("mbr", "MBR")))
    scenarios = project.scenarios.values() if isinstance(project.scenarios, dict) else project.scenarios
    return [b for b in (boq_for_scenario(sc) for sc in scenarios) if b is not None]


def _aquapoint():
    from apps.drinking_water_app.engine import run_full_analysis
    sw = {"turbidity_ntu": 5, "toc_mg_l": 5, "tds_mg_l": 300, "hardness_mg_l": 150,
          "iron_mg_l": 0.1, "manganese_mg_l": 0.02, "colour_hu": 10, "algal_cells_ml": 500}
    r = run_full_analysis({"plant_type": "conventional", "flow_ML_d": 10.0, "peak_factor": 1.5, "source_water": sw,
                           "coagulant": "alum", "selected_technologies": [
                               "coagulation_flocculation", "sedimentation", "rapid_gravity_filtration", "chlorination"]})
    return [r["boq"]]


def _biopoint_pathways():
    from engine.input_schema import BioPointV1Inputs, FeedstockInputsV2, AssetInputs, StrategicInputs
    from engine.biopoint_v1_runner import run_biopoint_v1
    from engine.boq import build_all_boqs
    r = run_biopoint_v1(BioPointV1Inputs(
        feedstock=FeedstockInputsV2(dry_solids_tpd=10.0, dewatered_ds_percent=20.0, volatile_solids_percent=70.0,
                                    gross_calorific_value_mj_per_kg_ds=12.0),
        assets=AssetInputs(anaerobic_digestion_present=True), strategic=StrategicInputs()))
    return build_all_boqs(r["flowsheets"])


def _biopoint_configs():
    from engine.mad_compare import run_comparison, ComparisonSiteInputs, ALL_CONFIGS
    from engine.config_boq import build_config_boqs
    return build_config_boqs(run_comparison(ComparisonSiteInputs(), None, list(ALL_CONFIGS)))


def _purepoint():
    from apps.prw_app.engine.reasoning import EffluentInputs
    from apps.prw_app.engine.boq import build_all_prw_boqs
    return list(build_all_prw_boqs(EffluentInputs(product_flow_mld=10.0, peak_factor=1.2)).values())


BUILDERS = {"WaterPoint": _waterpoint, "AquaPoint": _aquapoint, "BioPoint pathways": _biopoint_pathways,
            "BioPoint configurations": _biopoint_configs, "PurePoint": _purepoint}


def _all():
    out = {}
    for name, fn in BUILDERS.items():
        out[name] = fn()
        assert out[name], name
    return out


def test_every_product_builds_the_shared_boq_type():
    for name, boqs in _all().items():
        for boq in boqs:
            assert isinstance(boq, BillOfQuantities), name
            assert boq.title, name


def test_sections_and_references_follow_the_standard():
    for name, boqs in _all().items():
        for boq in boqs:
            letters = {i.section for i in boq.items}
            assert letters <= set(SECTION_TITLES), (name, letters)
            for must in ("A", "C", "F", "G"):
                assert boq.section(must), (name, boq.title, must)
            refs = [i.ref for i in boq.items]
            assert len(refs) == len(set(refs)), (name, boq.title)
            for i in boq.items:
                assert re.fullmatch(rf"{i.section}\d\d+", i.ref), (name, i.ref)
                assert i.description, (name, i.ref)
                assert i.quantity is None or isinstance(i.quantity, float), (name, i.ref)


def test_capital_sections_are_present_where_the_product_sizes_plant():
    got = _all()
    for name in ("WaterPoint", "AquaPoint", "BioPoint pathways", "PurePoint"):
        for boq in got[name]:
            assert boq.section("B") and boq.section("D") and boq.section("E"), (name, boq.title)
            assert boq.find("Total structural concrete", "E") is not None, (name, boq.title)
    for name in ("WaterPoint", "AquaPoint", "PurePoint"):
        for boq in got[name]:
            assert boq.find("Estimated maximum demand", "D") is not None, (name, boq.title)
            assert boq.find("PLC input/output points", "D") is not None, (name, boq.title)


def test_basis_is_stated_and_nothing_is_priced():
    for name, boqs in _all().items():
        for boq in boqs:
            assert boq.process_assumptions or boq.civil_basis_notes or boq.me_basis_notes, (name, boq.title)
            csv = boq_to_csv(boq)
            assert csv.startswith("Bill of quantities:"), name
            if name != "WaterPoint":                        # WaterPoint's own cost-free check is in test_boq.py
                m = CURRENCY.search(csv)
                assert not m, (name, boq.title, csv[max(0, m.start() - 40):m.end() + 40])


def test_one_workbook_writer_serves_every_product():
    from openpyxl import load_workbook
    with tempfile.TemporaryDirectory() as d:
        for name, boqs in _all().items():
            path = boqs_to_xlsx(boqs, os.path.join(d, f"{name}.xlsx"))
            wb = load_workbook(path)
            assert len(wb.sheetnames) == len(boqs), (name, wb.sheetnames)
            ws = wb[wb.sheetnames[0]]
            assert str(ws.cell(1, 1).value).startswith("Bill of quantities:"), name


def test_digestion_configuration_boq():
    boqs = {b.technology_codes[0]: b for b in _biopoint_configs()}
    assert len(boqs) == 7
    ss = boqs["solidstream"]
    assert ss.find("Pre-dewatering centrifuge", "C").quantity == 2              # duty + standby
    assert "t dry solids/h" in ss.find("Final dewatering centrifuge", "C").basis
    assert ss.find("Cake storage silo", "B") is not None
    assert "steam demand" in ss.find("steam boiler", "C").basis
    side = ss.find("Sidestream nitrogen treatment plant", "C")
    assert side is not None and "kg ammonia-N/d" in side.basis
    assert boqs["optimised_mad"].find("Gravity belt thickener", "C").quantity == 2  # "duty+standby" without spaces
    base = boqs["base"]
    assert base.find("Existing primary sludge digester volume", "B").quantity == 3000.0
    assert abs(base.find("Haulage", "F").quantity - base.find("Wet cake to disposal", "F").quantity * 50.0) < 1e-6


def test_configuration_boq_is_on_the_page_and_in_the_report():
    import io
    from streamlit.testing.v1 import AppTest
    from pypdf import PdfReader
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "biopoint_harness.py"), default_timeout=600)
    at.session_state["bp_page_mod"] = "page_09_compare"; at.run()
    [b for b in at.button if "Run Comparison" in b.label][0].click().run()
    assert not at.exception, [str(e.value)[:200] for e in at.exception]
    assert any("Bill of quantities — by configuration" in s.value for s in at.subheader)
    assert sum(1 for e in at.expander if e.label.startswith("Bill of quantities — ")) >= 3
    [b for b in at.button if "Generate comparison report" in b.label][0].click().run()
    text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(bytes(at.session_state["cmp_report_pdf"]))).pages)
    assert "Equipment Added by Configuration" in text and "Sidestream nitrogen treatment plant" in text
    assert not re.search(r"\$\s?[\d,.]+|CAPEX|OPEX", text)


def test_aquapoint_comparison_offers_a_workbook_of_both_scenarios():
    src = (ROOT / "apps" / "drinking_water_app" / "pages" / "page_07_scenario_comparison.py").read_text()
    assert "Download BoQ, both scenarios (Excel)" in src and "boqs_to_xlsx" in src


if __name__ == "__main__":
    fns = [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn(); print(f"  PASS {fn.__name__}")
        except Exception as e:  # noqa: BLE001
            failed += 1; print(f"  FAIL {fn.__name__}: {str(e)[:500]}")
    print(f"{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
