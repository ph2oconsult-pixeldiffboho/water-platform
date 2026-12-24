"""
AquaPoint residuals balance: wash water and sludge, hour by hour, with zero discharge sizing.

1. The daily requirement is the hand calculation.
2. The hourly run closes on water and on dry solids.
3. With no discharge allowed the result is a storage size, or a statement that no size holds it.
4. Outages and events set the storage; a clarifier cuts the return needed.
5. The page renders and the planning values are in the register.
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
