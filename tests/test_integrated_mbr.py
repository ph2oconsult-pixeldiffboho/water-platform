"""
Integrated MBR option ("mbr"): registration and the municipal design basis.

Basis follows the ph2O MBR Designer municipal preset: sludge age 20 d; hollow fibre
9,000 mg/L, 20 LMH, scour 0.30 Nm³/m²·h; flat sheet 11,000 mg/L, 18 LMH, 0.50;
peak flux 1.4 × average. Reactor inventory carries biological plus inert solids.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.project.project_model import DomainType
from core.assumptions.assumptions_manager import AssumptionsManager
from domains.wastewater.domain_interface import (
    WastewaterDomainInterface, TECHNOLOGY_REGISTRY, TECHNOLOGY_INPUT_CLASSES,
)
from domains.wastewater.input_model import WastewaterInputs
from domains.wastewater.technologies.mbr import MBRInputs, MBR_CONFIG_DEFAULTS
from domains.wastewater.decision_engine import _build_profile, _TECH_LABELS


def _run(inp, code="mbr", params=None):
    a = AssumptionsManager().load_defaults(DomainType.WASTEWATER)
    r = WastewaterDomainInterface(a).run_scenario(inp, [code], {code: params or {}})
    return r, r.engineering_summary[f"{code}_performance"]


# Designer municipal preset as far as WaterPoint inputs allow
MUNI = dict(design_flow_mld=5.0, peak_flow_factor=2.0, influent_bod_mg_l=230,
            influent_cod_mg_l=500, influent_tss_mg_l=220, influent_tkn_mg_l=45,
            influent_nh4_mg_l=30, influent_temperature_celsius=18,
            effluent_nh4_mg_l=1, effluent_tn_mg_l=10)


def test_registered_and_selectable():
    assert "mbr" in TECHNOLOGY_REGISTRY and TECHNOLOGY_INPUT_CLASSES["mbr"] is MBRInputs
    assert "bnr_mbr" in TECHNOLOGY_REGISTRY                    # hybrid stays a separate option
    assert _TECH_LABELS["mbr"] == "MBR (Integrated)"
    r, p = _run(WastewaterInputs(**MUNI))
    assert r.cost_result.capex_total > 0 and p["reactor_volume_m3"] > 0


def test_municipal_defaults_by_configuration():
    d = MBRInputs()
    assert d.srt_days == 20.0 and d.peak_flux_ratio == 1.4
    assert MBR_CONFIG_DEFAULTS["hollow_fibre"] == {"flux_lmh": 20.0, "mlss_mg_l": 9000.0, "sad_m3_m2_h": 0.30}
    assert MBR_CONFIG_DEFAULTS["flat_sheet"]   == {"flux_lmh": 18.0, "mlss_mg_l": 11000.0, "sad_m3_m2_h": 0.50}
    _, hf = _run(WastewaterInputs(**MUNI))
    _, fs = _run(WastewaterInputs(**MUNI), params={"membrane_configuration": "flat_sheet"})
    assert hf["mlss_mg_l"] == 9000.0 and hf["design_flux_lmh"] == 20.0 and hf["peak_flux_lmh"] == 28.0
    assert fs["mlss_mg_l"] == 11000.0 and fs["design_flux_lmh"] == 18.0
    assert fs["reactor_volume_m3"] < hf["reactor_volume_m3"]   # higher MLSS, smaller tank
    assert fs["membrane_area_m2"] > hf["membrane_area_m2"]     # lower flux, more area


def test_explicit_inputs_override_defaults():
    _, p = _run(WastewaterInputs(**MUNI), params={"mlss_mg_l": 10000.0, "design_flux_lmh": 25.0,
                                                  "peak_flux_lmh": 40.0})
    assert p["mlss_mg_l"] == 10000.0 and p["design_flux_lmh"] == 25.0 and p["peak_flux_lmh"] == 40.0


def test_reactor_carries_inert_solids():
    r, p = _run(WastewaterInputs(**MUNI))
    solids = p["mlss_solids_production_kgds_day"]
    expected = solids * 20.0 * 1000.0 / 9000.0
    assert abs(p["reactor_volume_m3"] - expected) / expected < 0.01
    inert = 5000.0 * 220 * 0.20 / 1000.0                       # 220 kg/d at VSS/TSS 0.80
    assert solids > inert * 2
    assert abs(p["sludge_production_kgds_day"] - solids) < 1.0  # waste sludge includes inerts
    hrt_h = p["reactor_volume_m3"] / 5000.0 * 24.0
    assert 4.0 <= hrt_h <= 12.0, hrt_h


def test_membrane_area_peak_flux_rule():
    # peak factor 2.0 against 1.4 x flux: peak governs
    _, p = _run(WastewaterInputs(**MUNI))
    assert p["membrane_area_governed_by"] == "peak flow"
    assert p["membrane_area_m2"] == p["membrane_area_peak_m2"] > p["membrane_area_average_m2"]
    # ratio check: peak/average area = PF x net-gross / 1.4
    assert abs(p["membrane_area_peak_m2"] / p["membrane_area_average_m2"] - 2.0 * 0.90 / 1.4) < 0.01
    # the scenario's peak factor is used, not a fixed 2.5
    _, lo = _run(WastewaterInputs(**{**MUNI, "peak_flow_factor": 1.2}))
    assert lo["membrane_area_governed_by"] == "average flow"
    _, hi = _run(WastewaterInputs(**{**MUNI, "peak_flow_factor": 3.0}))
    assert abs(hi["membrane_area_m2"] / p["membrane_area_m2"] - 1.5) < 0.01


def test_integrated_is_more_compact_than_hybrid_and_bnr():
    inp = WastewaterInputs(design_flow_mld=10.0)
    _, m = _run(inp)
    _, h = _run(inp, "bnr_mbr")
    _, b = _run(inp, "bnr")
    assert m["reactor_volume_m3"] < b["reactor_volume_m3"] < h["reactor_volume_m3"]
    assert m["footprint_m2"] < 0.6 * b["footprint_m2"]


def test_energy_within_mbr_benchmark():
    r, _ = _run(WastewaterInputs(design_flow_mld=10.0))
    kwh_ml = r.engineering_summary["total_energy_kwh_day"] / 10.0
    assert 350 <= kwh_ml <= 900, kwh_ml
    # recirculation pumping is a minor share, not the largest item
    t = r.technology_results["mbr"]
    assert t.energy.pumping_kwh_day < 0.25 * (t.energy.aeration_kwh_day + t.energy.membrane_kwh_day)


def test_nitrification_check_reported_and_temperature_sensitive():
    _, warm = _run(WastewaterInputs(design_flow_mld=10.0))
    assert warm["aerobic_srt_days"] == 14.0 and warm["nit_srt_status"] == "Adequate"
    assert warm["effluent_nh4_mg_l"] == 1.0
    cold = WastewaterInputs(design_flow_mld=10.0, influent_temperature_celsius=10)
    _, c20 = _run(cold)
    assert c20["nit_srt_safety_factor"] < warm["nit_srt_safety_factor"]
    assert c20["membrane_area_m2"] > warm["membrane_area_m2"]   # viscosity de-rating
    _, c8 = _run(cold, params={"srt_days": 8.0})
    assert c8["effluent_nh4_mg_l"] > 1.0 and c8["nit_srt_safety_factor"] < 1.0


def test_decision_profile_complete():
    p = _build_profile("mbr", 10.0, 600.0)
    assert all([p.delivery, p.constructability, p.staging, p.ops_complexity,
                p.failure_modes, p.regulatory])
    assert "cassettes" in " ".join(p.staging.stages)            # not the hybrid's BNR-first staging
    h = _build_profile("bnr_mbr", 10.0, 1700.0)
    assert h.staging.upgrade_from == ["bnr"]


def test_no_secondary_clarifier_checks():
    from apps.wastewater_app.waterpoint_engine import clarifier_flux_check
    from apps.wastewater_app.waterpoint_adapter import WaterPointInput, WPLoad
    base = dict(average_flow_mld=22.0, current_load=WPLoad(bod_kg_d=7559.9, nh4_kg_d=1126.4),
                nh4_target_mg_l=1.0, temperature_c=15.0, reactor_volume_m3=6052.0,
                aerobic_volume_m3=3619.0, sludge_kgds_day=3431.9, clarifier_area_m2=1589.0,
                mlss_mgL=9000.0, ras_ratio=1.0, svi_mLg=125.0)
    assert clarifier_flux_check(WaterPointInput(technology_code="bnr", **base)) is not None
    assert clarifier_flux_check(WaterPointInput(technology_code="mbr", **base)) is None


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t(); print(f"  ✅ {t.__name__}")
        except Exception as e:                                   # noqa: BLE001
            failed += 1; print(f"  ❌ {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
