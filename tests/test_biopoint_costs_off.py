"""
BioPoint with cost estimation switched off (the default).

  - pathway ranking and configuration ranking use non-cost dimensions
  - each pathway carries unpriced quantities (capital duty and annual operating quantities)
  - no currency on any page
  - the PDF reports carry no cost content
  - the economic engine still runs when costs are switched on
"""
import io
import logging
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "apps" / "biosolids_app"
for p in (str(ROOT), str(APP)):
    if p not in sys.path:
        sys.path.insert(0, p)
logging.disable(logging.CRITICAL)

from core.costing.cost_mode import costs_enabled, set_costs_enabled
from engine.input_schema import BioPointV1Inputs, FeedstockInputsV2, AssetInputs, StrategicInputs
from engine.biopoint_v1_runner import run_biopoint_v1
from engine.optimisation_engine import active_dimension_weights, _DIMENSION_WEIGHTS
from engine.quantities import all_quantities, quantities_to_csv, COLUMNS
from engine import mad_compare
from engine.report_filter import scrub, Table

HARNESS = str(ROOT / "tests" / "support" / "biopoint_harness.py")
CURRENCY = re.compile(r"\$\s?[\d,.]+|\$/\w+|\$M|CAPEX|OPEX|NPV", re.I)


def _inputs(**assets):
    return BioPointV1Inputs(
        feedstock=FeedstockInputsV2(dry_solids_tpd=10.0, dewatered_ds_percent=20.0, volatile_solids_percent=70.0,
                                    gross_calorific_value_mj_per_kg_ds=12.0),
        assets=AssetInputs(anaerobic_digestion_present=True, **assets),
        strategic=StrategicInputs(optimisation_priority="balanced"),
    )


def _fss(result):
    for k in ("ranked_flowsheets", "flowsheets", "ranked"):
        if k in result:
            return result[k]
    raise KeyError(list(result))


def test_costs_are_off_by_default():
    set_costs_enabled(None)
    assert costs_enabled() is False


def test_pathway_weights_drop_cost_for_every_priority():
    for prio, w0 in _DIMENSION_WEIGHTS.items():
        w = active_dimension_weights(prio)
        assert "cost" not in w
        assert abs(sum(w.values()) - 1.0) < 1e-9
    # the cost priority is not available: it scores as balanced
    assert active_dimension_weights("lowest_cost") == active_dimension_weights("balanced")
    b = active_dimension_weights("balanced")
    assert abs(b["carbon"] - 0.20 / 0.80) < 1e-9


def test_pathway_scores_have_no_cost_dimension():
    fss = _fss(run_biopoint_v1(_inputs()))
    assert len(fss) >= 5
    for fs in fss:
        assert "cost" not in fs.score_breakdown, fs.name
        assert 0 <= fs.score <= 100


def test_quantities_per_pathway():
    fss = _fss(run_biopoint_v1(_inputs(average_transport_distance_km=50.0)))
    rows = all_quantities(fss)
    assert len(rows) == len(fss)
    for fs, r in zip(fss, rows):
        assert set(r) == {c for c, _ in COLUMNS}
        wet = fs.mass_balance.residual_wet_mass_tpd * 365
        assert abs(r["Residual to disposal (wet t/yr)"] - wet) <= 1
        assert abs(r["Truck loads (/yr)"] - wet / 20.0) <= 1
        assert abs(r["Haulage (t·km/yr)"] - wet * 50.0) <= 50
        assert abs(r["Net energy (MWh/yr)"] - fs.energy_balance.net_energy_kwh_per_day * 0.365) <= 1
    csv = quantities_to_csv(rows)
    assert not CURRENCY.search(csv)


def test_configuration_drivers_exclude_cost():
    assert list(mad_compare.DRIVER_IDS) == ["energy", "biosolids", "dewatering", "return_load", "carbon", "headroom"]
    set_costs_enabled(True)
    try:
        assert "opex" in mad_compare.DRIVER_IDS and "capex" in mad_compare.DRIVER_IDS
        assert len(mad_compare.DRIVER_IDS) == 8
    finally:
        set_costs_enabled(None)


def test_report_filter_text_and_tables():
    assert scrub("Biogas rises 17%. OPEX saving is $0.3M/yr. Class A is achieved.") == \
        "Biogas rises 17%. Class A is achieved."
    assert scrub("Annual OPEX is $1.2M.") == ""
    assert scrub("Mass reduction is 76%.") == "Mass reduction is 76%."
    t = Table([["Item", "Base", "CAPEX ($M)"], ["Biogas (m³/d)", "3,559", "1.2"], ["OPEX ($/yr)", "$10k", "x"]],
              colWidths=[60, 40, 40])
    assert t._cellvalues == [["Item", "Base"], ["Biogas (m³/d)", "3,559"]]
    assert abs(sum(t._colWidths) - 140) < 1e-6
    from reportlab.platypus import TableStyle
    t.setStyle(TableStyle([("BACKGROUND", (0, 2), (-1, 2), "#eeeeee"), ("FONTSIZE", (2, 0), (2, -1), 8),
                           ("GRID", (0, 0), (-1, -1), 0.3, "#000000")]))      # must not raise


def _texts(at):
    import pandas as pd
    out = []
    for kind in ("markdown", "caption", "info", "warning", "success", "error", "metric", "dataframe",
                 "number_input", "slider", "button", "tabs", "expander", "selectbox", "subheader", "text"):
        for e in getattr(at, kind, []):
            for attr in ("value", "label", "body"):
                v = getattr(e, attr, None)
                if v is None:
                    continue
                if isinstance(v, pd.DataFrame):
                    v = " ".join(map(str, v.columns)) + " " + v.astype(str).to_string()
                out.append(str(v))
    return out


PAGES = ["page_01_inputs", "page_02_results", "page_03_drying", "page_04_pathways", "page_05_pyrolysis",
         "page_07_mad", "page_08_carbon", "page_09_compare", "page_13_strategy", "page_12_separate"]


def test_pages_show_no_currency():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(HARNESS, default_timeout=300)
    for page in PAGES:
        at.session_state["bp_page_mod"] = page
        at.run()
        if page == "page_09_compare":
            [b for b in at.button if "Run Comparison" in b.label][0].click().run()
        assert not at.exception, (page, [str(e.value)[:200] for e in at.exception])
        tx = _texts(at)
        assert sum(map(len, tx)) > 800, page
        for t in tx:
            m = CURRENCY.search(t)
            assert not m, (page, t[max(0, m.start() - 60):m.end() + 60])


def test_rankings_page_shows_quantities():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(HARNESS, default_timeout=300)
    at.session_state["bp_page_mod"] = "page_01_inputs"; at.run()
    at.session_state["bp_page_mod"] = "page_02_results"; at.run()
    assert any("Quantities" in s.value for s in at.subheader)
    cols = " ".join(" ".join(map(str, d.value.columns)) for d in at.dataframe)
    assert "Residual to disposal (wet t/yr)" in cols and "Dryer duty (kg water/h)" in cols
    assert "Net $/yr" not in cols


def test_reports_carry_no_cost_content():
    from streamlit.testing.v1 import AppTest
    from pypdf import PdfReader
    at = AppTest.from_file(HARNESS, default_timeout=600)
    at.session_state["bp_page_mod"] = "page_07_mad"; at.run()
    [b for b in at.button if "Run" in b.label][0].click().run()
    at.session_state["bp_page_mod"] = "page_09_compare"; at.run()
    [b for b in at.button if "Run Comparison" in b.label][0].click().run()
    [b for b in at.button if "Generate comparison report" in b.label][0].click().run()
    at.session_state["bp_page_mod"] = "page_11_report"; at.run()
    [b for b in at.button if "Generate Tier 1" in b.label][0].click().run()
    assert not at.exception, [str(e.value)[:300] for e in at.exception]
    bad = re.compile(r"\$\s?[\d,.]+|\$/\w+|CAPEX|OPEX|NPV|\bcosts?\b|payback|revenue", re.I)
    for key, min_pages in (("cmp_report_pdf", 8), ("t1_report_pdf", 30)):
        assert key in at.session_state, key
        r = PdfReader(io.BytesIO(bytes(at.session_state[key])))
        assert len(r.pages) >= min_pages, (key, len(r.pages))
        text = "\n".join((p.extract_text() or "") for p in r.pages)
        hits = [text[max(0, m.start() - 50):m.end() + 50].replace("\n", " ") for m in bad.finditer(text)]
        assert not hits, (key, hits[:3])
    comp = "\n".join((p.extract_text() or "") for p in
                     PdfReader(io.BytesIO(bytes(at.session_state["cmp_report_pdf"]))).pages)
    assert "Annual Operating Quantities" in comp and "Wet cake to disposal (t/yr)" in comp


def test_economic_engine_still_runs_when_switched_on():
    set_costs_enabled(True)
    try:
        fss = _fss(run_biopoint_v1(_inputs()))
        assert all("cost" in fs.score_breakdown for fs in fss)
        assert any(abs(fs.economics.net_annual_value) > 0 for fs in fss)
        assert "cost" in active_dimension_weights("balanced")
    finally:
        set_costs_enabled(None)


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
