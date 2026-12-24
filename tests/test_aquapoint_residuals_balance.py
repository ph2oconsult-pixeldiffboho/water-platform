"""
AquaPoint residuals balance: wash water and sludge, hour by hour, with zero discharge sizing.

1. The daily requirement is the hand calculation.
2. The hourly run closes on water and on dry solids.
3. With no discharge allowed the result is a storage size, or a statement that no size holds it.
4. Outages and events set the storage; a clarifier cuts the return needed.
5. The page renders and the planning values are in the register.
6. The train analysis carries the daily requirement, and the page fills from it.
7. Clarifier sludge thick enough as drawn misses the thickeners; wash water can have its own lamella.
"""
import logging
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from apps.drinking_water_app.engine.residuals_balance import (
    ResidualsBasis, ResidualsCase, simulate_residuals, size_for_zero_discharge, steady_requirement)

B = ResidualsBasis(thickened_solids_pct=1.0)
C = ResidualsCase(flow_ml_d=100.0, solids_kg_ml=16.0, washes_per_day=20, wash_volume_kl=250.0, thickener_area_m2=250.0)


def test_daily_requirement_is_the_hand_calculation():
    n = steady_requirement(C, B)
    ds = 100.0 * 16.0; wash = 20 * 250.0; sludge = 0.95 * ds / 10.0
    assert abs(n["dry_solids_kg_d"] - ds) < 1e-9 and abs(n["wash_water_kl_d"] - wash) < 1e-9
    assert abs(n["thickened_sludge_kl_d"] - sludge) < 1e-6
    assert abs(n["return_l_s"] - (wash - sludge) / 86.4) < 1e-6
    assert abs(n["thickener_area_m2"] - wash / 24.0 / 1.0) < 1e-6
    assert abs(n["return_share_of_flow"] - (wash - sludge) / 100000.0) < 1e-9


def test_hourly_run_closes_on_water_and_solids():
    for case in (replace(C, return_limit_l_s=50.0, storage_kl=400.0),
                 replace(C, return_limit_l_s=70.0, outage_hours=10),
                 replace(C, share_to_filters=0.1, return_limit_l_s=40.0, event_hours=72, event_solids_kg_ml=60.0)):
        r = simulate_residuals(case, B)
        assert abs(r["water_balance_kl"]) < 1e-6 and abs(r["solids_balance_kg"]) < 1e-6
        assert min(r["stored_kl"]) >= -1e-9 and min(r["return_kl_h"]) >= -1e-9


def test_return_below_the_requirement_is_not_contained():
    need = steady_requirement(C, B)["return_l_s"]
    z = size_for_zero_discharge(replace(C, return_limit_l_s=need - 5.0), B)
    assert not z["contained"] and z["storage_needed_kl"] is None
    assert abs(z["growth_kl_d"] - 5.0 * 86.4 / (1 - 0.95 * 0.32 / 10)) < 15          # the shortfall, a day
    assert any("no tank size" in n for n in z["notes"]) and any("return limit is below" in n for n in z["notes"])


def test_return_above_the_requirement_gives_a_storage_size():
    need = steady_requirement(C, B)["return_l_s"]
    z = size_for_zero_discharge(replace(C, return_limit_l_s=need + 5.0), B)
    assert z["contained"] and 0 <= z["storage_needed_kl"] < 2 * C.wash_volume_kl
    assert abs(z["run"]["return_l_s_avg"] - need) < 0.5 and not z["notes"]
    assert z["run"]["return_l_s_peak"] <= need + 5.0 + 1e-6


def test_an_existing_tank_overflows_where_sizing_says_it_is_too_small():
    need = steady_requirement(C, B)["return_l_s"]
    case = replace(C, return_limit_l_s=need + 10.0, outage_hours=8)
    z = size_for_zero_discharge(case, B)
    small = simulate_residuals(replace(case, storage_kl=0.5 * z["storage_needed_kl"]), B)
    big = simulate_residuals(replace(case, storage_kl=1.01 * z["storage_needed_kl"]), B)
    assert small["overflow_kl"] > 0 and small["first_overflow_h"] >= case.outage_start_h
    assert big["overflow_kl"] == 0


def test_storage_is_set_by_the_outage():
    need = steady_requirement(C, B)["return_l_s"]
    base = replace(C, return_limit_l_s=need + 10.0)
    s = [size_for_zero_discharge(replace(base, outage_hours=h), B)["storage_needed_kl"] for h in (0, 4, 8, 12)]
    assert s[0] < s[1] < s[2] < s[3]
    assert abs(s[2] - 8 * 20 * 250.0 / 24.0) < 0.35 * s[2]                           # about eight hours of wash water


def test_thickener_area_caps_the_feed():
    z = size_for_zero_discharge(replace(C, thickener_area_m2=150.0, return_limit_l_s=200.0), B)
    assert not z["contained"] and z["run"]["thickener_rise_m_h_peak"] <= 1.0 + 1e-9
    assert any("thickener area" in n for n in z["notes"])


def test_a_clarifier_cuts_the_return_needed():
    direct = steady_requirement(replace(C, flow_ml_d=100.0, solids_kg_ml=30.0, washes_per_day=24), ResidualsBasis())
    clar = steady_requirement(replace(C, flow_ml_d=100.0, solids_kg_ml=30.0, washes_per_day=4, share_to_filters=0.08), ResidualsBasis())
    assert clar["return_l_s"] < 0.5 * direct["return_l_s"]
    assert abs(clar["clarifier_sludge_kl_d"] - 3000.0 * 0.92 / 5.0) < 1e-6
    r = simulate_residuals(replace(C, lagoon_volume_kl=10000.0, lagoon_decant_share=0.5, return_limit_l_s=100.0), B)
    assert abs(r["lagoon"]["days_to_fill"] - 10000.0 / (0.5 * r["thickened_sludge_kl_d"])) < 1e-6


def test_page_renders_and_values_are_registered():
    from apps.drinking_water_app.engine import basis_register as R
    text = R.render()
    assert "| Residuals balance: thickener_rise_m_h | 1 |" in text and "| Residuals balance: thickener_capture | 0.95 |" in text
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        print("     (streamlit not installed: page rendering not checked)"); return
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=120)
    at.session_state["ap_page"] = "residuals_balance"
    at.run()
    assert not at.exception, [str(e.value)[:300] for e in at.exception]
    shown = " ".join(m.value for m in at.markdown)
    assert "Residuals balance" in shown and ("Zero liquid discharge" in shown)
    assert any(m.label == "Return needed" for m in at.metric)


def test_train_analysis_carries_the_residuals_requirement():
    from apps.drinking_water_app.engine import run_full_analysis
    from apps.drinking_water_app.engine.residuals_balance import case_from_analysis
    base = {"plant_type": "conventional", "flow_ML_d": 50.0, "peak_factor": 1.0,
            "source_water": {"turbidity_ntu": 8.0, "true_colour_hu": 20.0, "toc_mg_l": 4.0}}
    direct = run_full_analysis(dict(base, selected_technologies=["coagulation_flocculation", "rapid_gravity_filtration", "chlorination"]))
    clar = run_full_analysis(dict(base, selected_technologies=["coagulation_flocculation", "sedimentation", "rapid_gravity_filtration", "chlorination"]))
    nofilt = run_full_analysis(dict(base, selected_technologies=["chlorination"]))
    assert nofilt["residuals_balance"] is None
    for res in (direct, clar):
        rb, cap = res["residuals_balance"], res["filter_capacity"]
        assert rb and rb["summary"].startswith("Residuals: ")
        c = rb["case"]
        assert c["flow_ml_d"] == cap["demand_ML_d"] and abs(c["solids_kg_ml"] - cap["solids_total_mg_l"]) < 1e-9
        assert c["share_to_filters"] == cap["share_to_filters"] and c["wash_volume_kl"] == cap["backwash_volume_m3"]
        assert c["washes_per_day"] <= cap["backwash_capacity_per_day"]
        n = rb["requirement"]
        assert abs(n["wash_water_kl_d"] - c["washes_per_day"] * c["wash_volume_kl"]) < 1e-6
        assert abs(n["return_kl_d"] + n["thickened_sludge_kl_d"] - n["inflow_kl_d"]) < 1e-6
    assert direct["residuals_balance"]["case"]["share_to_filters"] == 1.0 and clar["residuals_balance"]["case"]["share_to_filters"] < 0.2
    assert clar["residuals_balance"]["requirement"]["clarifier_sludge_kl_d"] > 0
    # long runs are ended on time: every filter is washed at least each 72 hours
    nf = clar["filter_capacity"]["filters"]["number"]
    assert clar["residuals_balance"]["case"]["washes_per_day"] >= nf * 24 / 72 and any("72 hours" in n for n in clar["residuals_balance"]["notes"])
    # the wash system's capacity caps the washes, and the balance says so
    cap = dict(direct["filter_capacity"], backwashes_needed_per_day=500.0, backwash_capacity_per_day=96.0)
    link = case_from_analysis({}, {"filter_capacity": cap})
    assert link["case"].washes_per_day == 96 and any("wash system" in n for n in link["notes"])


def test_page_fills_from_the_last_train_analysis():
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        print("     (streamlit not installed: page rendering not checked)"); return
    from apps.drinking_water_app.engine import run_full_analysis
    res = run_full_analysis({"plant_type": "conventional", "flow_ML_d": 50.0, "peak_factor": 1.0,
                             "source_water": {"turbidity_ntu": 8.0, "true_colour_hu": 20.0, "toc_mg_l": 4.0},
                             "selected_technologies": ["coagulation_flocculation", "rapid_gravity_filtration", "chlorination"]})
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=120)
    at.session_state["ap_page"] = "residuals_balance"
    at.session_state["last_results"] = res
    at.run()
    assert not at.exception, [str(e.value)[:300] for e in at.exception]
    assert any("Last train analysis" in c.value for c in at.caption)
    at.button(key="rb_fill").click().run()
    assert not at.exception, [str(e.value)[:300] for e in at.exception]
    c = res["residuals_balance"]["case"]
    assert abs(at.number_input(key="rb_flow").value - c["flow_ml_d"]) < 1e-9
    assert at.number_input(key="rb_washes").value == c["washes_per_day"]
    assert abs(at.number_input(key="rb_washv").value - c["wash_volume_kl"]) < 1e-9
    # the results page shows the requirement beside the filter capacity
    at2 = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=300)
    at2.session_state["ap_page"] = "results"
    at2.run()
    assert not at2.exception, [str(e.value)[:300] for e in at2.exception]
    assert any("**Residuals.**" in str(x.value) for x in list(at2.info) + list(at2.warning))


def test_thick_clarifier_sludge_misses_the_thickener_and_thin_sludge_does_not():
    base = replace(C, flow_ml_d=100.0, solids_kg_ml=30.0, washes_per_day=6, share_to_filters=0.08)
    b = ResidualsBasis()
    den, daf, act, sed = (steady_requirement(replace(base, clarifier=k), b) for k in ("densadeg", "daf", "actiflo", "sedimentation"))
    wash = 6 * 250.0
    assert den["clarifier_sludge_bypasses_thickener"] and abs(den["thickener_feed_kl_d"] - wash) < 1e-6
    assert abs(den["sludge_direct_kl_d"] - 3000.0 * 0.92 / 30.0) < 1e-6 and den["clarifier_sludge_pct"] == 3.0
    assert daf["clarifier_sludge_bypasses_thickener"] and daf["clarifier_sludge_pct"] == 2.0
    assert not act["clarifier_sludge_bypasses_thickener"] and abs(act["clarifier_sludge_kl_d"] - 3000.0 * 0.92 / 1.0) < 1e-6
    assert not sed["clarifier_sludge_bypasses_thickener"]
    assert den["thickener_area_m2"] < sed["thickener_area_m2"] < act["thickener_area_m2"]
    assert den["return_l_s"] < sed["return_l_s"] < act["return_l_s"]
    # flooded DAF float is thin: entering it sends the float to the thickeners
    flooded = steady_requirement(replace(base, clarifier="daf", clarifier_sludge_pct=0.5), b)
    assert not flooded["clarifier_sludge_bypasses_thickener"] and abs(flooded["thickener_feed_kl_d"] - sed["thickener_feed_kl_d"]) < 1e-6
    for k in ("densadeg", "actiflo"):
        r = simulate_residuals(replace(base, clarifier=k, return_limit_l_s=80.0, outage_hours=6), b)
        assert abs(r["water_balance_kl"]) < 1e-6 and abs(r["solids_balance_kg"]) < 1e-6
        n = steady_requirement(replace(base, clarifier=k), b)
        assert abs(r["sludge_out_kl_d"] - n["sludge_out_kl_d"]) < 0.03 * n["sludge_out_kl_d"] + 1


def test_wash_water_lamella_takes_the_load_off_the_thickener():
    b = ResidualsBasis(thickened_solids_pct=1.0)
    plain, lam = steady_requirement(C, b), steady_requirement(replace(C, wash_water_lamella=True), b)
    assert abs(lam["thickener_feed_kl_d"] - 0.05 * plain["wash_water_kl_d"]) < 1e-6
    assert abs(lam["thickener_area_m2"] - 0.05 * plain["thickener_area_m2"]) < 1e-6
    assert abs(lam["lamella_return_kl_d"] - 0.95 * plain["wash_water_kl_d"]) < 1e-6
    assert abs(lam["return_kl_d"] + lam["sludge_out_kl_d"] - lam["inflow_kl_d"]) < 1e-6
    r = simulate_residuals(replace(C, wash_water_lamella=True, return_limit_l_s=70.0, outage_hours=8, thickener_area_m2=20.0), b)
    assert abs(r["water_balance_kl"]) < 1e-6 and abs(r["solids_balance_kg"]) < 1e-6
    assert r["return_l_s_peak"] <= 70.0 + 1e-6 and r["contained"]
    short = size_for_zero_discharge(replace(C, wash_water_lamella=True, return_limit_l_s=lam["return_l_s"] - 5.0), b)
    assert not short["contained"]


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn(); print(f"  PASS  {name}")
        except Exception as e:                       # noqa: BLE001
            failed += 1; print(f"  FAIL  {name}: {type(e).__name__}: {str(e)[:600]}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
