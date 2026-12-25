"""
tests/test_nitrification_srt.py

Nitrification sludge-age check — core/engineering/nitrification.py
==================================================================

    mu_net  = mu_max(T) × NH4/(K_N + NH4) × DO/(K_O + DO) − b(T)
    SRT_min = 1 / mu_net ;  safety factor = aerobic SRT / SRT_min

Cases:
  1. Kinetics — reference values and direction of each driver
  2. Unachievable target (growth cannot exceed decay)
  3. Status bands — Adequate / Marginal / Insufficient at the 1.5 and 1.0 thresholds
  4. Aerobic sludge age from solids inventory
  5. BNR sizing model reports the check and warns below the design margin
  6. MABR + BNR sizing model reports it for suspended growth, biofilm not credited
  7. Main stress engine raises the domain and failure mode only below the margin
  8. Scenario adapter carries aerobic sludge age and temperature through
  9. Reference train — inDENSE without MABR vs the MABR hybrid
"""
from __future__ import annotations
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.engineering.nitrification import (  # noqa: E402
    min_aerobic_srt_days, assess_nitrification_srt, aerobic_srt_from_inventory,
    NitrifierKinetics, NIT_ADEQUATE, NIT_MARGINAL, NIT_INSUFFICIENT, NIT_UNACHIEVABLE,
)
from core.project.project_model import DomainType  # noqa: E402
from core.assumptions.assumptions_manager import AssumptionsManager  # noqa: E402
from domains.wastewater.domain_interface import WastewaterDomainInterface  # noqa: E402
from domains.wastewater.input_model import WastewaterInputs  # noqa: E402
from apps.wastewater_app.waterpoint_adapter import WaterPointInput, WPLoad  # noqa: E402
from apps.wastewater_app.waterpoint_engine import (  # noqa: E402
    analyse, nitrification_check, calculate_system_stress, detect_failure_modes,
)
from apps.wastewater_app.waterpoint_mabr import (  # noqa: E402
    calculate_mabr_stress, detect_mabr_failure_modes, generate_mabr_decisions,
)


def _close(a, b, tol=0.02):
    return abs(a - b) <= tol * max(1.0, abs(b))


def test_kinetics_reference_values():
    # hand calculation at 15°C, NH4 1 mg/L, DO 2 mg/L
    mu = 0.90 * 1.072 ** -5; b = 0.17 * 1.029 ** -5
    expected = 1.0 / (mu * (1 / 1.5) * (2 / 2.5) - b)
    assert _close(min_aerobic_srt_days(15.0, 1.0), expected, 1e-9)
    assert _close(min_aerobic_srt_days(15.0, 1.0), 5.2)
    assert _close(min_aerobic_srt_days(20.0, 1.0), 3.2)
    assert _close(min_aerobic_srt_days(15.0, 5.0), 3.2)
    # colder, tighter target or lower DO all need a longer sludge age
    assert min_aerobic_srt_days(10.0, 1.0) > min_aerobic_srt_days(15.0, 1.0) > min_aerobic_srt_days(20.0, 1.0)
    assert min_aerobic_srt_days(15.0, 0.5) > min_aerobic_srt_days(15.0, 1.0) > min_aerobic_srt_days(15.0, 3.0)
    assert min_aerobic_srt_days(15.0, 1.0, do_mg_l=1.0) > min_aerobic_srt_days(15.0, 1.0, do_mg_l=2.0)
    # kinetics are overridable
    slow = NitrifierKinetics(mu_max_20=0.60)
    assert min_aerobic_srt_days(15.0, 1.0, kinetics=slow) > min_aerobic_srt_days(15.0, 1.0)


def test_unachievable_target():
    assert min_aerobic_srt_days(15.0, 0.1) == float("inf")
    c = assess_nitrification_srt(20.0, 15.0, 0.1)
    assert c.status == NIT_UNACHIEVABLE and c.safety_factor == 0.0
    assert "not achievable" in c.message


def test_status_bands():
    m = min_aerobic_srt_days(15.0, 1.0)
    ok   = assess_nitrification_srt(m * 1.6, 15.0, 1.0)
    edge = assess_nitrification_srt(m * 1.5, 15.0, 1.0)
    marg = assess_nitrification_srt(m * 1.2, 15.0, 1.0)
    out  = assess_nitrification_srt(m * 0.9, 15.0, 1.0)
    assert ok.status == NIT_ADEQUATE and edge.status == NIT_ADEQUATE
    assert marg.status == NIT_MARGINAL and out.status == NIT_INSUFFICIENT
    assert _close(marg.safety_factor, 1.2) and _close(marg.utilisation, 1 / 1.2)
    assert _close(marg.required_aerobic_srt_days, m * 1.5)
    assert "wash out" in out.message and "design margin" in marg.message


def test_aerobic_srt_from_inventory():
    # Reference train, DuPont sheet: 6,052 m³ at 5,023 mg/L, 3,432 kg/d leaving, 3,619 m³ aerobic
    aer = aerobic_srt_from_inventory(6052.0, 5023.0, 3431.9, aerobic_volume_m3=3619.0)
    assert _close(aer, 5.3)                                      # DuPont reports 5.3 d aerobic
    assert _close(aerobic_srt_from_inventory(6052.0, 5023.0, 3431.9, aerobic_fraction=0.598), 5.3)
    assert aerobic_srt_from_inventory(6052.0, 5023.0, 3431.9) is None
    assert aerobic_srt_from_inventory(None, 5023.0, 3431.9, aerobic_fraction=0.6) is None


def _run(code, params, temp, **kw):
    a = AssumptionsManager().load_defaults(DomainType.WASTEWATER)
    inp = WastewaterInputs(design_flow_mld=22.0, influent_bod_mg_l=343.6, influent_cod_mg_l=718.0,
                           influent_tss_mg_l=449.3, influent_nh4_mg_l=51.2, influent_tkn_mg_l=70.4,
                           influent_tp_mg_l=9.1, influent_temperature_celsius=temp,
                           effluent_nh4_mg_l=1.0, effluent_tn_mg_l=12.0, effluent_tp_mg_l=5.0, **kw)
    r = WastewaterDomainInterface(a).run_scenario(inp, [code], {code: params})
    return r, r.engineering_summary[f"{code}_performance"], r.technology_results[code]


def test_bnr_model_reports_and_warns():
    _, perf, tr = _run("bnr", {"srt_days": 8.9, "mlss_mg_l": 5000}, 15.0)
    assert _close(perf["aerobic_srt_days"], 8.9 * 0.6)
    assert _close(perf["nit_min_aerobic_srt_days"], 5.2)
    assert _close(perf["nit_srt_safety_factor"], 8.9 * 0.6 / 5.22)
    assert perf["nit_srt_status"] == NIT_MARGINAL
    assert any("Nitrification sludge age" in w for w in tr.notes.warnings)
    # a long sludge age at 20°C is adequate and is logged as an assumption, not a warning
    _, perf, tr = _run("bnr", {"srt_days": 15.0}, 20.0)
    assert perf["nit_srt_status"] == NIT_ADEQUATE
    assert not any("Nitrification sludge age" in w for w in tr.notes.warnings)
    assert any("Nitrification sludge age" in x for x in tr.notes.assumptions)


def test_bnr_with_mbr_has_the_same_check():
    """Blue Team W2: BNR with MBR carried no nitrification check, so it showed 1 mg/L ammonia at any temperature."""
    cold, warm = _run("bnr_mbr", {}, 8.0)[2], _run("bnr_mbr", {}, 20.0)[2]
    for r in (cold, warm):
        for k in ("aerobic_srt_days", "nit_min_aerobic_srt_days", "nit_srt_safety_factor", "nit_srt_status", "effluent_nh4_kinetic_mg_l"):
            assert k in r.performance.additional, k
    assert warm.performance.additional["nit_srt_status"] == "Adequate" and warm.performance.effluent_nh4_mg_l == 1.0
    assert cold.performance.additional["nit_srt_safety_factor"] < 1.0
    assert cold.performance.effluent_nh4_mg_l > 1.0
    assert cold.performance.effluent_nh4_mg_l == cold.performance.additional["effluent_nh4_kinetic_mg_l"]


def test_ifas_reports_a_shortfall_when_the_media_limit_is_reached():
    """Blue Team W1: IFAS sizes media for the temperature; past the fill limit the shortfall must show in the effluent."""
    warm, cold = _run("ifas_mbbr", {}, 20.0)[2], _run("ifas_mbbr", {}, 8.0)[2]
    aw, ac = warm.performance.additional, cold.performance.additional
    assert ac["media_total_area_m2"] > 2.0 * aw["media_total_area_m2"]          # colder needs more media
    assert aw["nitrification_shortfall_kg_n_day"] == 0 and warm.performance.effluent_nh4_mg_l == 1.0
    tight = _run("ifas_mbbr", {"media_fill_ratio": 0.10}, 8.0)[2]
    assert tight.performance.additional["nitrification_shortfall_kg_n_day"] > 0
    assert tight.performance.effluent_nh4_mg_l > 1.0
    assert any("fill limit" in w for w in tight.notes.warnings)


def test_mabr_model_reports_suspended_growth_only():
    _, perf, tr = _run("mabr_bnr", {"mode": "retrofit", "srt_days": 8.9, "mlss_mg_l": 5000}, 15.0)
    assert perf["nit_srt_status"] in (NIT_MARGINAL, NIT_INSUFFICIENT)
    w = [x for x in tr.notes.warnings if "nitrification sludge age" in x.lower()]
    assert w and "biofilm not credited" in w[0] and "relies on the MABR biofilm" in w[0]


def _bnr_wp(aerobic_srt, temp=15.0, **kw) -> WaterPointInput:
    return WaterPointInput(average_flow_mld=22.0, technology_code="bnr",
                           current_load=WPLoad(bod_kg_d=7559.9, nh4_kg_d=1126.4),
                           nh4_target_mg_l=1.0, aerobic_srt_days=aerobic_srt, temperature_c=temp, **kw)


def test_main_stress_engine_domain_and_failure_mode():
    # safety factor 2.0 — adequate: no domain, no failure mode
    wp = _bnr_wp(10.4)
    assert nitrification_check(wp).status == NIT_ADEQUATE
    assert "Nitrification" not in calculate_system_stress(wp).primary_constraint
    assert not any("Nitrification" in m.title for m in detect_failure_modes(wp, calculate_system_stress(wp)).items)
    # safety factor ~1.15 — marginal: domain governs, Medium failure mode
    wp = _bnr_wp(6.0)
    s = calculate_system_stress(wp)
    assert s.primary_constraint.startswith("Nitrification sludge age"), s.primary_constraint
    assert s.state in ("Fragile", "Tightening")
    fm = [m for m in detect_failure_modes(wp, s).items if "Nitrification" in m.title]
    assert fm and fm[0].severity == "Medium"
    # safety factor 0.9 — washout: Failure Risk, High failure mode
    wp = _bnr_wp(4.7)
    s = calculate_system_stress(wp)
    assert s.state == "Failure Risk", s.state
    fm = [m for m in detect_failure_modes(wp, s).items if "Nitrification" in m.title]
    assert fm and fm[0].severity == "High"
    # no temperature → no check
    assert nitrification_check(WaterPointInput(nh4_target_mg_l=1.0, aerobic_srt_days=5.0)) is None


def test_adapter_carries_the_check_through():
    from apps.wastewater_app.waterpoint_adapter import build_waterpoint_input
    r, perf, _ = _run("bnr", {"srt_days": 8.9, "mlss_mg_l": 5000}, 15.0)

    class _Scenario:   # minimal stand-in for a saved scenario
        scenario_name = "Reference BNR"; treatment_pathway = None
        domain_inputs = {"design_flow_mld": 22.0, "influent_bod_mg_l": 343.6, "influent_tkn_mg_l": 70.4,
                         "influent_nh4_mg_l": 51.2, "influent_temperature_celsius": 15.0,
                         "effluent_nh4_mg_l": 1.0, "effluent_tn_mg_l": 12.0}
        domain_specific_outputs = {"technology_performance": {"bnr": perf},
                                   "engineering_summary": r.engineering_summary}
        cost_result = r.cost_result; carbon_result = r.carbon_result
        assumptions = None

    class _Pathway:
        technology_sequence = ["bnr"]
    _Scenario.treatment_pathway = _Pathway()
    wp = build_waterpoint_input(_Scenario(), None)
    assert _close(wp.aerobic_srt_days, 5.3) and wp.temperature_c == 15.0
    assert nitrification_check(wp).status == NIT_MARGINAL


def _reference_train(mlss, mabr):
    kw = dict(average_flow_mld=22.0, current_load=WPLoad(bod_kg_d=7559.9, nh4_kg_d=1126.4),
              nh4_target_mg_l=1.0, temperature_c=15.0, reactor_volume_m3=6052.0, aerobic_volume_m3=3619.0,
              mlss_mgL=mlss, sludge_kgds_day=3431.9)
    if mabr:
        kw.update(technology_code="mabr_oxyfas", mabr_enabled=True, mabr_mode="oxyfas", mabr_module_count=80,
                  mabr_membrane_area_m2=128000.0, mabr_design_nh4_fraction=0.239, mabr_mixing_mode="airlift")
    else:
        kw.update(technology_code="bnr")
    return WaterPointInput(**kw)


def test_reference_train_indense_only_versus_mabr():
    # inDENSE without MABR at 4,500 mg/L: aerobic sludge age 4.7 d < 5.2 d minimum
    wp = _reference_train(4500.0, mabr=False)
    c = nitrification_check(wp)
    assert _close(c.aerobic_srt_days, 4.7) and c.status == NIT_INSUFFICIENT and c.safety_factor < 1.0
    assert analyse(wp).system_stress.state == "Failure Risk"
    # MABR hybrid at 5,000 mg/L: suspended growth alone at ~1.0, so it depends on the biofilm —
    # reported as a failure mode and an action, not as a stress-state change
    wp = _reference_train(5000.0, mabr=True)
    m = calculate_mabr_stress(wp)
    assert m.nit_checked and _close(m.nit_aerobic_srt_days, 5.3) and _close(m.nit_safety_factor, 1.01)
    assert m.state == "Tightening"                               # membrane at 80%, unchanged
    modes = detect_mabr_failure_modes(wp, m)
    dep = [x for x in modes if x.title == "Nitrification depends on the membrane biofilm"]
    assert dep and dep[0].severity == "Medium"
    medium = generate_mabr_decisions(wp, m, modes)["medium_term"]
    assert any("module-out-of-service" in x for x in medium)


def _run_all():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    passed = failed = 0
    print("\nNitrification Sludge Age — Test Suite")
    print("=" * 55)
    for fn in tests:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
            passed += 1
        except Exception as exc:
            print(f"  FAIL  {fn.__name__}: {exc!r}")
            failed += 1
    print(f"\n  {passed} passed, {failed} failed")
    print("  ✅ ALL NITRIFICATION TESTS PASSED" if failed == 0 else "  ❌ FAILURES DETECTED")
    return failed == 0


if __name__ == "__main__":
    sys.exit(0 if _run_all() else 1)
