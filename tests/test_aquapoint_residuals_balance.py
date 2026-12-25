"""
AquaPoint residuals: the system is selected to match the main process, and balanced hour by hour.

1. Selection: wash water and clarifier sludge apart; sludge above 2% straight to the sludge tank,
   thinner sludge thickened; centrifuges by default; one return stream capped at 10% of raw water.
2. The daily balance is the hand calculation, with the centrate recycle solved.
3. The hourly run closes on water and on dry solids and agrees with the daily balance.
4. With no discharge allowed the result is a storage size for each tank, or a statement that
   no size holds it. Outages set the storage.
5. The train analysis carries the system and its balance; the page fills from it and draws it.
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
    ResidualsBasis, ResidualsCase, case_from_analysis, select_residuals_system, simulate_residuals,
    size_for_zero_discharge, steady_requirement)

B = ResidualsBasis()
# 100 ML/d, 30 kg/ML, a clarifier passing 8% to the filters, 6 washes of 250 kL
C = ResidualsCase(flow_ml_d=100.0, solids_kg_ml=30.0, washes_per_day=6, wash_volume_kl=250.0, share_to_filters=0.08)
DS, WASH = 3000.0, 1500.0


def test_register_holds_the_four_rules():
    assert B.return_cap_share == 0.10 and B.direct_dewatering_min_pct == 2.0
    assert C.wash_water_lamella is True and C.dewatering == "centrifuge"
    t = B.clarifier_sludge_pct_by_type
    assert t["densadeg"] > 2.0 and t["daf"] > 2.0 and t["sedimentation"] <= 2.0 and t["actiflo"] <= 2.0 and t["daff"] <= 2.0


def test_system_is_selected_to_match_the_main_process():
    den = select_residuals_system(replace(C, clarifier="densadeg"))
    sed = select_residuals_system(replace(C, clarifier="sedimentation"))
    act = select_residuals_system(replace(C, clarifier="actiflo"))
    direct = select_residuals_system(replace(C, share_to_filters=1.0))
    for s in (den, sed, act, direct):
        assert s["wash_water_train"] == ["wash water recovery tank", "wash water lamella"]        # wash water on its own
        assert s["dewatering_train"] == ["sludge tank", "centrifuges"] and s["centrate_to"] == "wash water recovery tank"
        assert s["return_streams"] == ["wash water lamella overflow", "thickener supernatant"] and s["return_cap_share"] == 0.10
        assert "One supernatant return tank and one return stream" in s["description"] and "capped at 10%" in s["description"]
    assert den["clarifier_sludge_direct"] and den["clarifier_sludge_train"] == ["sludge tank"]
    assert not sed["clarifier_sludge_direct"] and sed["clarifier_sludge_train"] == ["gravity thickener", "sludge tank"]
    assert not act["clarifier_sludge_direct"] and direct["clarifier_sludge_train"] == []
    # exactly 2% is not above 2%; flooded DAF float is thickened, scraped float is not
    assert not select_residuals_system(replace(C, clarifier="daf", clarifier_sludge_pct=2.0))["clarifier_sludge_direct"]
    assert select_residuals_system(replace(C, clarifier="daf"))["clarifier_sludge_direct"]
    assert not select_residuals_system(replace(C, clarifier="daf", clarifier_sludge_pct=0.5))["clarifier_sludge_direct"]
    # only DAF and Densadeg go straight to the sludge tank, whatever concentration is entered for the others
    assert B.direct_to_sludge_tank == ("daf", "densadeg")
    for k in ("sedimentation", "actiflo", "actiflo_carb", "daff", "chemical_softening", None):
        assert not select_residuals_system(replace(C, clarifier=k, clarifier_sludge_pct=5.0))["clarifier_sludge_direct"], k
    liquid = select_residuals_system(replace(C, dewatering="none"))
    assert liquid["centrate_to"] is None and "centrifuges" not in liquid["dewatering_train"]


def test_daily_balance_is_the_hand_calculation():
    # liquid sludge out, so there is no recycle: every figure by hand
    n = steady_requirement(replace(C, clarifier="densadeg", dewatering="none"), B)
    clar = DS * 0.92 / 30.0                                   # 3% sludge
    assert abs(n["clarifier_sludge_kl_d"] - clar) < 1e-9 and abs(n["sludge_direct_kl_d"] - clar) < 1e-9
    assert abs(n["lamella_return_kl_d"] - 0.95 * WASH) < 1e-9 and abs(n["thickener_feed_kl_d"] - 0.05 * WASH) < 1e-9
    thickened = 0.95 * (0.9 * DS * 0.08) / 20.0
    assert abs(n["thickened_sludge_kl_d"] - thickened) < 1e-9
    assert abs(n["sludge_tank_feed_kl_d"] - (thickened + clar)) < 1e-9
    assert abs(n["return_kl_d"] - (0.95 * WASH + 0.05 * WASH - thickened)) < 1e-9
    assert abs(n["thickener_area_m2"] - 0.05 * WASH / 24.0) < 1e-9
    # thin sludge is thickened with the lamella sludge
    s = steady_requirement(replace(C, clarifier="sedimentation", dewatering="none"), B)
    assert abs(s["thickener_feed_kl_d"] - (0.05 * WASH + DS * 0.92 / 5.0)) < 1e-9 and s["sludge_direct_kl_d"] == 0


def test_centrate_recycle_is_solved_and_the_balance_closes():
    for k in ("densadeg", "sedimentation", "actiflo", None):
        c = replace(C, clarifier=k, share_to_filters=0.08 if k else 1.0)
        n = steady_requirement(c, B)
        assert n["centrate_kl_d"] > 0 and abs(n["lamella_feed_with_centrate_kl_d"] - (WASH + n["centrate_kl_d"])) < 1e-6
        assert abs(n["return_kl_d"] + n["sludge_out_kl_d"] - n["inflow_kl_d"]) < 1e-6          # water in is water out
        assert abs(n["cake_wet_t_d"] - n["cake_dry_solids_kg_d"] / 200.0) < 1e-9
        assert 0.80 * DS < n["cake_dry_solids_kg_d"] <= DS


def test_hourly_run_closes_and_agrees_with_the_daily_balance():
    for c in (replace(C, clarifier="densadeg"), replace(C, clarifier="sedimentation", outage_hours=10),
              replace(C, clarifier="actiflo", event_hours=72, event_solids_kg_ml=60.0, thickener_area_m2=400.0),
              replace(C, share_to_filters=1.0, washes_per_day=20, dewatering="none"),
              replace(C, clarifier="sedimentation", wash_water_lamella=False, storage_kl=300.0, outage_hours=12)):
        r = simulate_residuals(c, B)
        assert abs(r["water_balance_kl"]) < 1e-6 and abs(r["solids_balance_kg"]) < 1e-6
        assert min(r["stored_kl"]) >= -1e-9 and min(r["return_kl_h"]) >= -1e-9 and r["hours_over_return_cap"] == 0
    c = replace(C, clarifier="sedimentation")
    r, n = simulate_residuals(c, B), steady_requirement(c, B)
    assert abs(r["return_l_s_avg"] - n["return_l_s"]) < 0.02 * n["return_l_s"]
    assert abs(r["cake_wet_t_d"] - n["cake_wet_t_d"]) < 0.02 * n["cake_wet_t_d"]


def test_return_is_one_stream_capped_at_ten_percent_of_raw_water():
    cap_kl_h = 0.10 * 100.0 * 1000.0 / 24.0
    # 60 washes of 250 kL is 15% of 100 ML/d: more than the cap can return
    over = replace(C, share_to_filters=1.0, washes_per_day=60)
    n = steady_requirement(over, B)
    assert n["return_over_cap"] and n["return_share_of_flow"] > 0.10 and abs(n["return_cap_kl_d"] - 10000.0) < 1e-9
    z = size_for_zero_discharge(over, B)
    assert not z["contained"] and max(z["run"]["return_kl_h"]) <= cap_kl_h + 1e-6
    assert any("return allowed is below" in x for x in z["notes"]) and any("no tank size" in x for x in z["notes"])
    ok = steady_requirement(C, B)
    assert not ok["return_over_cap"] and ok["return_share_of_flow"] < 0.10
    # the cap can be lifted, and a fixed limit can sit beside it
    assert size_for_zero_discharge(replace(over, return_cap_share=None), B)["contained"]
    r = simulate_residuals(replace(C, return_limit_l_s=10.0), B)
    assert r["return_l_s_peak"] <= 10.0 + 1e-6


def test_zero_discharge_sizing_gives_each_tank_and_outages_set_it():
    c = replace(C, clarifier="sedimentation")
    s = [size_for_zero_discharge(replace(c, outage_hours=h), B) for h in (0, 4, 8, 12)]
    assert all(z["contained"] for z in s)
    tot = [z["storage_needed_kl"] for z in s]
    assert tot[0] < tot[1] < tot[2] < tot[3]
    z = s[2]
    assert z["storage_needed_kl"] <= z["wash_water_tank_kl"] + z["thickener_feed_tank_kl"] + z["sludge_tank_kl"] + 1e-6
    assert z["wash_water_tank_kl"] >= C.wash_volume_kl and z["system"]["thickener"]
    small = simulate_residuals(replace(c, outage_hours=8, storage_kl=0.5 * z["storage_needed_kl"]), B)
    big = simulate_residuals(replace(c, outage_hours=8, storage_kl=1.01 * z["storage_needed_kl"]), B)
    assert small["overflow_kl"] > 0 and small["first_overflow_h"] >= c.outage_start_h and big["overflow_kl"] == 0


def test_thickener_follows_the_clarifier():
    area = {k: steady_requirement(replace(C, clarifier=k), B)["thickener_area_m2"] for k in ("densadeg", "sedimentation", "actiflo")}
    assert area["densadeg"] < area["sedimentation"] < area["actiflo"]
    nolam = steady_requirement(replace(C, clarifier="densadeg", wash_water_lamella=False), B)
    assert nolam["thickener_area_m2"] > 10 * area["densadeg"]                     # the lamella takes the wash water off the thickener
    z = size_for_zero_discharge(replace(C, clarifier="actiflo", thickener_area_m2=0.5 * area["actiflo"]), B)
    assert not z["contained"] and any("thickener area" in n for n in z["notes"]) and z["run"]["thickener_rise_m_h_peak"] <= 1.0 + 1e-9


def test_train_analysis_carries_the_system_and_its_balance():
    from apps.drinking_water_app.engine import run_full_analysis
    base = {"plant_type": "conventional", "flow_ML_d": 50.0, "peak_factor": 1.0,
            "source_water": {"turbidity_ntu": 8.0, "true_colour_hu": 20.0, "toc_mg_l": 4.0}}
    run = lambda *t: run_full_analysis(dict(base, selected_technologies=["coagulation_flocculation", *t, "rapid_gravity_filtration", "chlorination"]))
    direct, sed, den = run(), run("sedimentation"), run("densadeg")
    assert run_full_analysis(dict(base, selected_technologies=["chlorination"]))["residuals_balance"] is None
    for res in (direct, sed, den):
        rb, cap = res["residuals_balance"], res["filter_capacity"]
        assert rb["summary"].startswith("Residuals: Wash water: wash water recovery tank to wash water lamella")
        c = rb["case"]
        assert c["flow_ml_d"] == cap["demand_ML_d"] and abs(c["solids_kg_ml"] - cap["solids_total_mg_l"]) < 1e-9
        assert c["share_to_filters"] == cap["share_to_filters"] and c["wash_volume_kl"] == cap["backwash_volume_m3"]
        assert c["clarifier"] == cap["clarifier"] and c["washes_per_day"] <= cap["backwash_capacity_per_day"]
        assert rb["system"]["return_cap_share"] == 0.10
    assert den["residuals_balance"]["system"]["clarifier_sludge_direct"] and not sed["residuals_balance"]["system"]["clarifier_sludge_direct"]
    assert den["residuals_balance"]["requirement"]["thickener_area_m2"] < sed["residuals_balance"]["requirement"]["thickener_area_m2"]
    nf = sed["filter_capacity"]["filters"]["number"]
    assert sed["residuals_balance"]["case"]["washes_per_day"] >= nf * 24 / 72 and any("72 hours" in n for n in sed["residuals_balance"]["notes"])
    cap = dict(direct["filter_capacity"], backwashes_needed_per_day=500.0, backwash_capacity_per_day=96.0, backwashes_taken_per_day=96.0)
    link = case_from_analysis({}, {"filter_capacity": cap})
    assert link["case"].washes_per_day == 96 and any("wash system" in n for n in link["notes"])


def test_reservoir_return_takes_what_the_inlet_cannot():
    over = replace(C, share_to_filters=1.0, washes_per_day=60)          # 15% of raw water: above the 10% cap
    n0, n1 = steady_requirement(over, B), steady_requirement(replace(over, reservoir_return=True), B)
    assert n0["return_to_reservoir_kl_d"] == 0 and n0["return_not_placed_kl_d"] > 0
    assert abs(n1["return_to_inlet_kl_d"] - 10000.0) < 1e-6 and n1["return_not_placed_kl_d"] == 0
    assert abs(n1["return_to_inlet_kl_d"] + n1["return_to_reservoir_kl_d"] - n1["return_kl_d"]) < 1e-6
    assert not size_for_zero_discharge(over, B)["contained"]
    z = size_for_zero_discharge(replace(over, reservoir_return=True), B)
    assert z["contained"] and any("duty route" in x for x in z["notes"])
    r = z["run"]
    assert abs(r["water_balance_kl"]) < 1e-6 and abs(r["solids_balance_kg"]) < 1e-6
    assert abs(r["reservoir_l_s_avg"] - n1["return_to_reservoir_l_s"]) < 0.05 * n1["return_to_reservoir_l_s"] + 0.5
    # an inlet outage or off-specification period: storage is needed without the route, none with it
    out = replace(C, share_to_filters=1.0, outage_hours=8)
    a, b_ = size_for_zero_discharge(out, B), size_for_zero_discharge(replace(out, reservoir_return=True), B)
    base = size_for_zero_discharge(replace(C, share_to_filters=1.0), B)
    # the reservoir pumps run at the day's average return, so the tanks only have to even out the washes
    assert a["storage_needed_kl"] > base["storage_needed_kl"] + 100
    assert b_["storage_needed_kl"] <= base["storage_needed_kl"] + 1.5 * C.wash_volume_kl
    n = steady_requirement(out, B)
    assert b_["run"]["reservoir_hours"] == 8 and base["run"]["reservoir_kl"] == 0
    assert b_["run"]["reservoir_l_s_peak"] <= n["return_l_s"] + 1e-6
    # nothing goes to the reservoir when the inlet can take it, and a pump limit holds
    assert simulate_residuals(replace(C, reservoir_return=True), B)["reservoir_kl"] == 0
    lim = simulate_residuals(replace(over, reservoir_return=True, reservoir_limit_l_s=20.0), B)
    assert lim["reservoir_l_s_peak"] <= 20.0 + 1e-6 and not lim["contained"]
    s = select_residuals_system(replace(C, reservoir_return=True), B)
    assert s["reservoir_return"] and "raw water reservoir" in s["description"]
    from apps.drinking_water_app.pages.residuals_balance import flowsheet_dot
    assert "ret -> resv" in flowsheet_dot(s, steady_requirement(replace(C, reservoir_return=True), B))
    assert "ret -> resv" not in flowsheet_dot(select_residuals_system(C, B), steady_requirement(C, B))


def test_page_renders_fills_from_the_analysis_and_draws_the_flowsheet():
    from apps.drinking_water_app.engine import basis_register as R
    text = R.render()
    assert "| Residuals balance: return_cap_share | 0.1 |" in text and "| Residuals balance: direct_dewatering_min_pct | 2 |" in text
    from apps.drinking_water_app.pages.residuals_balance import flowsheet_dot
    c = replace(C, clarifier="densadeg")
    dot = flowsheet_dot(select_residuals_system(c), steady_requirement(c))
    assert "clar -> tank" in dot and "lam -> ret" in dot and "thk -> ret" in dot and "ret -> head" in dot and "cen -> wwt" in dot
    c = replace(C, clarifier="sedimentation")
    assert "clar -> thk" in flowsheet_dot(select_residuals_system(c), steady_requirement(c))
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        print("     (streamlit not installed: page rendering not checked)"); return
    from apps.drinking_water_app.engine import run_full_analysis
    res = run_full_analysis({"plant_type": "conventional", "flow_ML_d": 50.0, "peak_factor": 1.0,
                             "source_water": {"turbidity_ntu": 8.0, "true_colour_hu": 20.0, "toc_mg_l": 4.0},
                             "selected_technologies": ["coagulation_flocculation", "densadeg", "rapid_gravity_filtration", "chlorination"]})
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=120)
    at.session_state["ap_page"] = "residuals_balance"
    at.session_state["last_results"] = res
    at.run()
    assert not at.exception, [str(e.value)[:300] for e in at.exception]
    shown = " ".join(m.value for m in at.markdown)
    assert "Residuals system selected" in shown and "Zero liquid discharge" in shown
    assert any(m.label == "Return, share of raw water" for m in at.metric)
    at.button(key="rb_fill").click().run()
    assert not at.exception, [str(e.value)[:300] for e in at.exception]
    c = res["residuals_balance"]["case"]
    assert abs(at.number_input(key="rb_flow").value - c["flow_ml_d"]) < 1e-9 and at.number_input(key="rb_washes").value == c["washes_per_day"]
    assert at.selectbox(key="rb_clar").value == "densadeg"
    at2 = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=300)
    at2.session_state["ap_page"] = "results"
    at2.run()
    assert not at2.exception, [str(e.value)[:300] for e in at2.exception]
    assert any("**Residuals.**" in str(x.value) for x in list(at2.info) + list(at2.warning))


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
