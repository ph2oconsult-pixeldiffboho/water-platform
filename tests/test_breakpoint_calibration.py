"""
tests/test_breakpoint_calibration.py

Updates made after cross-checking WaterPoint against an ASM1 / layered-settler simulation
(Breakpoint Core) of one reference train, December 2026.

  1. Shared clarifier check (core/engineering/clarifier.py) and its use in the main stress engine
  2. Clarifier-limited sludge age and nitrifying capacity (core/engineering/capacity_link.py)
  3. Nitrification kinetics as a range (textbook and BSM1 sets); ammonia held at a sludge age
  4. BNR model: effluent ammonia follows nitrifier kinetics at the aerobic sludge age
  5. Denitrification balance (core/engineering/denitrification.py): recycle and carbon limits, range
  6. BNR / MABR with a primary clarifier: carbon sized for the nitrate shortfall
  7. Solids: inorganic solids not double-counted with a primary clarifier; tanks sized for biological plus inert solids
  8. Benchmark behaviour unchanged where no primary clarifier is used
"""
from __future__ import annotations
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.engineering.clarifier import assess_clarifier, settling_velocity_m_h  # noqa: E402
from core.engineering.capacity_link import clarifier_limited_capacity  # noqa: E402
from core.engineering.nitrification import (  # noqa: E402
    assess_nitrification_srt, min_aerobic_srt_range, effluent_nh4_at_srt, min_aerobic_srt_days, BSM1_KINETICS,
)
from core.engineering.denitrification import predict_tn, denitrification_potential  # noqa: E402
from core.project.project_model import DomainType  # noqa: E402
from core.assumptions.assumptions_manager import AssumptionsManager  # noqa: E402
from domains.wastewater.domain_interface import WastewaterDomainInterface  # noqa: E402
from domains.wastewater.input_model import WastewaterInputs  # noqa: E402
from apps.wastewater_app.waterpoint_adapter import WaterPointInput, WPLoad  # noqa: E402
from apps.wastewater_app.waterpoint_engine import (  # noqa: E402
    calculate_system_stress, detect_failure_modes, clarifier_flux_check, clarifier_limited_capacity_check,
)


def _close(a, b, tol=0.03):
    return abs(a - b) <= tol * max(1.0, abs(b))


# ── 1. Clarifier ──────────────────────────────────────────────────────────────

def test_assess_clarifier():
    avg = assess_clarifier(22.0, 1589.0, 5000.0, 125.0)
    assert _close(avg.utilisation, 0.84) and "solids flux at average flow" in avg.governing
    assert avg.max_mlss_event_mg_l == 0.0 and _close(avg.max_mlss_avg_mg_l, 5950)
    peak = assess_clarifier(22.0, 1589.0, 5000.0, 125.0, event_flow_mld=66.0)
    assert peak.overloaded and "overflow rate vs settling velocity" in peak.governing
    assert _close(peak.event_sor_limit_m_h, 0.8 * settling_velocity_m_h(125.0, 5.0))
    assert _close(peak.max_mlss_event_mg_l, 3030) and peak.ras_required_ratio == 0.0
    lean = assess_clarifier(22.0, 1589.0 * 1.5, 3000.0, 125.0, event_flow_mld=66.0)
    assert not lean.overloaded and lean.ras_required_ratio > 0
    # the simulation carried a 10-hour 3× peak on one clarifier at ~3,900 mg/L: this check is conservative
    assert assess_clarifier(22.0, 1589.0, 3900.0, 110.0, event_flow_mld=66.0).utilisation > 1.0


def _bnr(**kw):
    base = dict(average_flow_mld=22.0, technology_code="bnr", current_load=WPLoad(bod_kg_d=7559.9, nh4_kg_d=1126.4),
                nh4_target_mg_l=1.0, temperature_c=15.0, reactor_volume_m3=6052.0, aerobic_volume_m3=3619.0,
                sludge_kgds_day=3431.9, clarifier_area_m2=1589.0, mlss_mgL=4500.0, ras_ratio=1.0)
    base.update(kw)
    return WaterPointInput(**base)


def test_main_engine_clarifier_flux_domain():
    assert clarifier_flux_check(_bnr()) is None                          # no SVI: SOR-only behaviour as before
    assert clarifier_flux_check(_bnr(svi_mLg=125.0, technology_code="bnr_mbr")) is None   # no secondary clarifier
    ok = _bnr(svi_mLg=80.0, mlss_mgL=3000.0, aerobic_srt_days=12.0)
    assert clarifier_flux_check(ok).utilisation < 0.85
    assert not any("Clarifier solids flux" in m.title for m in detect_failure_modes(ok, calculate_system_stress(ok)).items)
    bad = _bnr(svi_mLg=225.0, aerobic_srt_days=12.0)                      # today's sludge at the reference plant at 4,500 mg/L
    s = calculate_system_stress(bad)
    assert s.primary_constraint.startswith("Clarifier solids flux") and s.state == "Failure Risk"
    fm = [m for m in detect_failure_modes(bad, s).items if m.title == "Clarifier solids flux limit"]
    assert fm and fm[0].severity == "High" and "SVI of 225" in fm[0].description


# ── 2. Clarifier-limited sludge age ───────────────────────────────────────────

def test_clarifier_limited_capacity():
    c = clarifier_limited_capacity(22.0, 6052.0, 3619.0, 3431.9, 1589.0, 125.0, 15.0, 1.0)
    # the simulation stalled at about 10 d and 5,150 mg/L on one clarifier
    assert _close(c.max_mlss_mg_l, 5950) and _close(c.max_total_srt_days, 10.5) and _close(c.safety_factor_at_limit, 1.2)
    assert c.binding == "clarifier" and c.capacity_mld_design < 22.0 < c.capacity_mld_no_margin
    worse = clarifier_limited_capacity(22.0, 6052.0, 3619.0, 3431.9, 1589.0, 225.0, 15.0, 1.0)
    better = clarifier_limited_capacity(22.0, 6052.0, 3619.0, 3431.9, 1589.0 * 1.5, 80.0, 15.0, 1.0)
    assert worse.capacity_mld_design < c.capacity_mld_design < better.capacity_mld_design
    assert worse.safety_factor_at_limit < 1.0 and better.binding == "tank"
    assert clarifier_limited_capacity(22.0, 6052.0, 3619.0, 3431.9, None, 125.0, 15.0, 1.0) is None
    wp = _bnr(svi_mLg=125.0)
    assert clarifier_limited_capacity_check(wp).binding == "clarifier"
    assert any(m.title == "Clarifier limits the sludge age for nitrification"
               for m in detect_failure_modes(wp, calculate_system_stress(wp)).items)


# ── 3. Kinetics ───────────────────────────────────────────────────────────────

def test_kinetic_range_and_ammonia_at_sludge_age():
    default, bsm1 = min_aerobic_srt_range(15.0, 1.0)
    assert _close(default, 5.2) and _close(bsm1, 6.3)
    assert _close(min_aerobic_srt_days(15.0, 1.0, kinetics=BSM1_KINETICS), 1 / (0.5 * 0.5 * (2 / 2.4) - 0.05))
    c = assess_nitrification_srt(5.3, 15.0, 1.0)
    assert _close(c.min_aerobic_srt_days_bsm1, 6.3) and _close(c.safety_factor_bsm1, 0.84) and "Kinetic range" in c.message
    # the ammonia a mixed tank holds falls with sludge age and is infinite at washout
    assert effluent_nh4_at_srt(4.2, 15.0) > effluent_nh4_at_srt(5.3, 15.0) > effluent_nh4_at_srt(10.0, 15.0)
    assert _close(effluent_nh4_at_srt(min_aerobic_srt_days(15.0, 1.0), 15.0), 1.0, 1e-6)      # inverse of the minimum
    assert effluent_nh4_at_srt(2.0, 15.0) == float("inf")


# ── 4–7. Sizing models ────────────────────────────────────────────────────────

def _run(code, params, temp=15.0, nh4_target=1.0, **kw):
    a = AssumptionsManager().load_defaults(DomainType.WASTEWATER)
    base = dict(design_flow_mld=22.0, influent_bod_mg_l=343.6, influent_cod_mg_l=718.0, influent_tss_mg_l=449.3,
                influent_nh4_mg_l=51.2, influent_tkn_mg_l=70.4, influent_tp_mg_l=9.1, influent_temperature_celsius=temp,
                effluent_nh4_mg_l=nh4_target, effluent_tn_mg_l=12.0, effluent_tp_mg_l=5.0)
    base.update(kw)
    r = WastewaterDomainInterface(a).run_scenario(WastewaterInputs(**base), [code], {code: params})
    return r, r.engineering_summary[f"{code}_performance"], r.technology_results[code]


def test_ammonia_follows_kinetics():
    # 15 °C, sludge age 8 d (4.8 d aerobic): the old temperature rule said full nitrification
    _, perf, tr = _run("bnr", {"srt_days": 8.0, "mlss_mg_l": 4500})
    assert perf["effluent_nh4_mg_l"] > 1.05 and _close(perf["effluent_nh4_mg_l"], perf["effluent_nh4_kinetic_mg_l"])
    assert any("does not reach the target" in w for w in tr.notes.warnings)
    # a long sludge age meets the target
    _, perf, _ = _run("bnr", {"srt_days": 15.0}, temp=20.0)
    assert perf["effluent_nh4_mg_l"] == 1.0 and perf["effluent_nh4_kinetic_mg_l"] < 1.0
    # 12 °C: a 12-day sludge age holds a 3 mg/L target on kinetics (the old rule gave 6 mg/L)
    _, perf, _ = _run("bnr", {"srt_days": 12.0}, temp=12.0, nh4_target=3.0)
    assert perf["effluent_nh4_mg_l"] == 3.0 and perf["effluent_nh4_kinetic_mg_l"] < 1.5
    # 10 °C and a 1 mg/L target — benchmark S2 as re-posed: the same sludge age fails
    _, perf, _ = _run("bnr", {"srt_days": 12.0}, temp=10.0, nh4_target=1.0)
    assert 1.2 < perf["effluent_nh4_mg_l"] < 1.8
    # colder still, or a shorter sludge age, is worse; washout reports the ammonia available
    _, cold, _ = _run("bnr", {"srt_days": 12.0}, temp=8.0)
    _, short, _ = _run("bnr", {"srt_days": 6.0}, temp=10.0)
    assert cold["effluent_nh4_mg_l"] > perf["effluent_nh4_mg_l"] and short["effluent_nh4_mg_l"] > cold["effluent_nh4_mg_l"]
    assert short["effluent_nh4_mg_l"] <= 51.2 + 1e-6


def test_denitrification_balance():
    # the anoxic potential reproduces the simulation when given its inputs (31.2 mg N/L denitrified)
    assert _close(denitrification_potential(372.0, 0.40, 0.40, 8.9, 15.0, 2.0, 1.0, 0.0, 0.0), 31.7)
    p = predict_tn(22000.0, 62.0, 223.3, 2480.0, 1.0, 12.0, 0.40, 8.9, 15.0, settled=True, mlr_ratio=2.0)
    assert p.governing == "carbon" and p.tn_low_mg_l < p.tn_mg_l <= p.tn_high_mg_l
    assert not p.target_reachable_with_carbon and "recycle floor" in p.message      # 200% recycle cannot reach 12 mg/L
    more = predict_tn(22000.0, 62.0, 223.3, 2480.0, 1.0, 12.0, 0.40, 8.9, 15.0, settled=True, mlr_ratio=5.0)
    assert more.tn_recycle_floor_mg_l < p.tn_recycle_floor_mg_l and more.target_reachable_with_carbon
    # more anoxic volume, longer sludge age or warmer water all raise the potential
    base = denitrification_potential(300.0, 0.25, 0.30, 10.0, 15.0)
    assert denitrification_potential(300.0, 0.25, 0.45, 10.0, 15.0) > base
    assert denitrification_potential(300.0, 0.25, 0.30, 10.0, 20.0) > base
    assert denitrification_potential(300.0, 0.35, 0.30, 10.0, 15.0) > base
    # strong sewage with plenty of recycle is recycle-limited, not carbon-limited
    rich = predict_tn(10000.0, 40.0, 400.0, 1200.0, 1.0, 10.0, 0.35, 12.0, 20.0)
    assert rich.governing == "recycle" and rich.methanol_kg_d == 0.0


def test_carbon_sized_for_the_shortfall_and_solids_fixes():
    P = {"srt_days": 8.9, "mlss_mg_l": 5000, "include_primary_clarifier": True}
    r, perf, tr = _run("bnr", P)
    dose = r.aggregated["total_chemical_consumption"].get("methanol_kg_day", 0.0) if isinstance(r.aggregated.get("total_chemical_consumption"), dict) else None
    legacy = 22000.0 * max(0.0, 10.0 * 70.4 - 343.6 * 2.0 * (1 - 0.35 * 1.2)) / 1000.0 / 1.5      # raise COD/TKN to 10
    assert perf["methanol_for_shortfall_kg_day"] < 0.5 * legacy
    assert any("sized for the nitrate shortfall" in x for x in tr.notes.assumptions)
    assert perf["tn_balance_low_mg_l"] <= perf["tn_balance_mg_l"] <= perf["tn_balance_high_mg_l"]
    assert perf["effluent_tn_mg_l"] >= 12.0 and perf["effluent_tn_mg_l"] == max(12.0, perf["tn_recycle_floor_mg_l"])
    # the tank is sized for biological plus inert solids: close to the real 6,052 m³ train (was 3,953)
    assert 4800 < perf["reactor_volume_m3"] < 6600
    assert _close(perf["reactor_volume_m3"], perf["mlss_solids_production_kgds_day"] * 8.9 / 5.0, 0.01)
    assert any("biological plus inert solids" in x for x in tr.notes.assumptions)
    # inorganic solids: only what passes the primary clarifier reaches the secondary sludge
    sec = tr.sludge.biological_sludge_kgds_day - 22000.0 * 449.3 * 0.55 / 1000.0
    assert sec < 22000.0 * 449.3 * 0.20 / 1000.0 + perf["mlss_solids_production_kgds_day"]
    _, mperf, mtr = _run("mabr_bnr", dict(P, mode="retrofit"))
    assert mperf["methanol_for_shortfall_kg_day"] < 0.5 * legacy
    assert any("membrane biofilm is not credited" in x for x in mtr.notes.assumptions)


def test_no_primary_clarifier_behaviour_unchanged():
    # the benchmark scenarios use no primary clarifier: effluent TN and sludge follow the existing rules
    _, perf, tr = _run("bnr", {}, temp=20.0, influent_bod_mg_l=120.0, influent_cod_mg_l=240.0, influent_tss_mg_l=160.0,
                       influent_tkn_mg_l=45.0, influent_nh4_mg_l=35.0, design_flow_mld=10.0, effluent_tn_mg_l=10.0, nh4_target=5.0)
    assert 14.0 <= perf["effluent_tn_mg_l"] <= 25.0            # benchmark S5 range
    assert perf["tn_governing_limit"] == "carbon" and perf["tn_balance_mg_l"] > 10.0


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    passed = failed = 0
    print("\nBreakpoint Calibration — Test Suite")
    print("=" * 55)
    for fn in tests:
        try:
            fn(); print(f"  PASS  {fn.__name__}"); passed += 1
        except Exception as exc:
            print(f"  FAIL  {fn.__name__}: {exc!r}"); failed += 1
    print(f"\n  {passed} passed, {failed} failed")
    print("  ✅ ALL CALIBRATION TESTS PASSED" if failed == 0 else "  ❌ FAILURES DETECTED")
    return failed == 0


if __name__ == "__main__":
    sys.exit(0 if _run_all() else 1)
