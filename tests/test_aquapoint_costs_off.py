"""
AquaPoint with cost estimation switched off (the default).

  - the MCA score and archetype scoring use non-cost criteria
  - results carry unpriced quantities: capital scope and annual operating quantities
  - no currency appears on any page or in the report
  - the costing code still runs when costs are switched on
"""
import logging
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from core.costing.cost_mode import costs_enabled, set_costs_enabled
from apps.drinking_water_app.engine import run_full_analysis, MCA_DEFAULT_WEIGHTS
from apps.drinking_water_app.engine.calculations import active_mca_weights, non_cost_mca_weights
from apps.drinking_water_app.engine.quantities import quantities_to_csv

TRAIN = ["screening", "coagulation_flocculation", "sedimentation", "rapid_gravity_filtration",
         "uv_disinfection", "chlorination", "sludge_thickening"]
SOURCE = {"turbidity_ntu": 5, "toc_mg_l": 5, "tds_mg_l": 300, "hardness_mg_l": 150,
          "iron_mg_l": 0.1, "manganese_mg_l": 0.02, "colour_hu": 10, "algal_cells_ml": 500}
INPUTS = {"plant_type": "conventional", "flow_ML_d": 10.0, "source_water": SOURCE,
          "selected_technologies": TRAIN, "coagulant": "alum", "peak_factor": 1.5}
CURRENCY = re.compile(r"\$\s?\d|\$M|\$/|AUD|CAPEX|OPEX|NPV", re.I)
HARNESS = str(ROOT / "tests" / "support" / "aquapoint_harness.py")


def test_costs_are_off_by_default():
    set_costs_enabled(None)
    assert costs_enabled() is False


def test_mca_weights_drop_cost_and_sum_to_one():
    w = non_cost_mca_weights(MCA_DEFAULT_WEIGHTS)
    assert "lifecycle_cost" not in w
    assert abs(sum(w.values()) - 1.0) < 1e-9
    # relative proportions of the remaining criteria are unchanged
    assert abs(w["water_quality"] / w["risk"] - 0.30 / 0.20) < 1e-9
    assert active_mca_weights(MCA_DEFAULT_WEIGHTS) == w


def test_mca_score_has_no_cost_criterion():
    r = run_full_analysis(dict(INPUTS))
    assert "lifecycle_cost" not in r["mca"]["scores"]
    assert "lifecycle_cost" not in r["mca"]["weights"]
    assert 0 < r["mca"]["total_score"] <= 100


def test_mca_score_does_not_change_with_financial_inputs():
    a = run_full_analysis(dict(INPUTS))
    b = run_full_analysis(dict(INPUTS, electricity_cost_AUD_kWh=0.45,
                               lifecycle_params={"discount_rate_pct": 2.0, "capex_contingency_pct": 40}))
    assert a["mca"]["total_score"] == b["mca"]["total_score"]


def test_quantities_cover_scope_and_operating_quantities():
    r = run_full_analysis(dict(INPUTS))
    q = r["quantities"]
    names = list(q["sections"])
    assert names[0].startswith("A ") and any(n.startswith("C ") for n in names) and names[-1].startswith("D ")
    units = q["sections"]["B Capital scope — unit processes"]
    assert len(units) == len(TRAIN) and all(u["Unit"] == "ML/d" for u in units)
    # electricity: 10 ML/d × 365 × kWh/ML / 1000
    spec = r["energy"]["specific_energy_kWh_ML"]["typical"]
    assert abs(q["annual_energy_MWh"] - round(spec * 3650 / 1000, 0)) <= 1
    # chemicals: dose (mg/L) × ML/yr = kg/yr
    for c in r["chemical_use"]["chemicals"].values():
        assert abs(c["annual_kg_pure"] - c["dose_mg_L"] * 3650) <= 1
    assert q["annual_chemicals_t"] > 0
    csv = quantities_to_csv(q)
    assert csv.splitlines()[0] == "Section,Item,Description,Quantity,Unit,Basis"
    assert not CURRENCY.search(csv)


def test_archetype_tier4_excludes_cost():
    from apps.drinking_water_app.engine.reasoning import SourceWaterInputs, run_reasoning_engine
    res = run_reasoning_engine(SourceWaterInputs())
    for s in res.scores:
        expect = round((s.expandability * 0.15 + s.delivery_risk * 0.20) / 0.35, 1)
        assert s.tier4_score == expect, (s.archetype_key, s.tier4_score, expect)


def _texts(at):
    import pandas as pd
    out = []
    for kind in ("markdown", "caption", "info", "warning", "success", "error", "metric", "dataframe",
                 "number_input", "slider", "button", "tabs", "expander", "selectbox", "code"):
        for e in getattr(at, kind, []):
            for attr in ("value", "label", "body"):
                v = getattr(e, attr, None)
                if v is None:
                    continue
                if isinstance(v, pd.DataFrame):
                    v = " ".join(map(str, v.columns)) + " " + v.astype(str).to_string()
                out.append(str(v))
    return out


def test_pages_show_no_currency():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(HARNESS, default_timeout=180)
    for page in ("project_setup", "technology_selection", "treatment_philosophy", "pfd",
                 "results", "report", "scenario_comparison"):
        at.session_state["ap_page"] = page
        at.run()
        assert not at.exception, (page, [str(e.value)[:200] for e in at.exception])
        tx = _texts(at)
        assert sum(map(len, tx)) > 300, page
        for t in tx:
            m = CURRENCY.search(t)
            assert not m, (page, t[max(0, m.start() - 60):m.end() + 60])


def test_results_page_shows_quantities_tabs():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(HARNESS, default_timeout=180)
    at.session_state["ap_page"] = "results"
    at.run()
    labels = [t.label for t in at.tabs]
    assert "📦 Bill of Quantities" in labels and "📦 Operating Quantities" in labels
    assert not any("CAPEX" in l or "OPEX" in l for l in labels)


def test_costing_code_still_runs_when_switched_on():
    set_costs_enabled(True)
    try:
        r = run_full_analysis(dict(INPUTS))
        assert "lifecycle_cost" in r["mca"]["scores"]
        assert r["capex"]["total_capex_AUD"]["typical"] > 0
        assert r["lifecycle_cost"]["npv_total_AUD"] > 0
    finally:
        set_costs_enabled(None)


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
