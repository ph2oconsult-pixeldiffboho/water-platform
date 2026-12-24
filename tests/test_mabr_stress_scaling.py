"""
tests/test_mabr_stress_scaling.py

MABR stress engine — membrane utilisation scaling
=================================================

The stress engine's membrane utilisation used to be a module-count proxy
calibrated to Kawana (4 modules). It ignored plant load, so an 80-module
plant read as ~3% utilised whatever its size. Utilisation is now load-based
whenever a nitrogen load is supplied:

    duty      = NH4-N load × event load ratio × membrane design share
    required  = duty × 4.57 kg O2/kg N
    util      = required / installed membrane O2 capacity

Cases:
  1. Scale invariance — same specific loading at 1× and 20× plant size
  2. Utilisation rises with load and falls with installed area
  3. Vendor-design check — Reference train, DuPont OxyMem basis (Dec 2026)
  4. Default design share (30%) and explicit override
  5. Event load: mass-load ratio preferred over flow ratio
  6. TN load used when NH4 load is absent
  7. Supplied O2 capacity overrides the area-based default
  8. Legacy proxy retained, and labelled, when no nitrogen load exists
"""
from __future__ import annotations
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from apps.wastewater_app.waterpoint_adapter import WaterPointInput, WPLoad  # noqa: E402
from apps.wastewater_app.waterpoint_mabr import (  # noqa: E402
    calculate_mabr_stress, UTIL_BASIS_LOAD, UTIL_BASIS_LEGACY,
)

MODULE_AREA = 1452.0      # m² per module (engine default)
O2_FLUX     = 12.0        # g O2/m²·d on air (engine default)


def _wp(n_modules=4, nh4=None, tn=None, bod=None, flow=5.0, **kw) -> WaterPointInput:
    return WaterPointInput(
        average_flow_mld=flow, technology_code="mabr_oxyfas",
        current_load=WPLoad(nh4_kg_d=nh4, tn_kg_d=tn, bod_kg_d=bod),
        mabr_enabled=True, mabr_mode="oxyfas", mabr_module_count=n_modules,
        mabr_mixing_mode="airlift", **kw,
    )


def _close(a, b, tol=0.01):
    return abs(a - b) <= tol * max(1.0, abs(b))


def test_scale_invariance():
    small = calculate_mabr_stress(_wp(n_modules=4, nh4=50.0, flow=1.0))
    large = calculate_mabr_stress(_wp(n_modules=80, nh4=1000.0, flow=20.0))
    assert small.util_basis == large.util_basis == UTIL_BASIS_LOAD
    assert _close(small.membrane_util, large.membrane_util), (small.membrane_util, large.membrane_util)
    assert small.state == large.state


def test_util_tracks_load_and_area():
    base    = calculate_mabr_stress(_wp(n_modules=40, nh4=500.0))
    more_n  = calculate_mabr_stress(_wp(n_modules=40, nh4=1000.0))
    more_m  = calculate_mabr_stress(_wp(n_modules=80, nh4=500.0))
    assert _close(more_n.membrane_util, 2 * base.membrane_util)
    assert _close(more_m.membrane_util, 0.5 * base.membrane_util)
    # the old proxy gave ~1-5% for any plant with tens of modules
    assert base.membrane_util > 0.5


def test_reference_train_vendor_design():
    # DuPont OxyMem design summary rev 1 (18/12/26): 80 modules, 128,000 m²,
    # influent NH4-N 1,126.4 kg/d, MABR nitrifies 268.8 kg/d (23.9% of load).
    r = calculate_mabr_stress(_wp(
        n_modules=80, nh4=1126.4, flow=22.0,
        mabr_membrane_area_m2=128000.0, mabr_design_nh4_fraction=0.239,
    ))
    assert _close(r.membrane_nh4_duty_kgd, 269.2), r.membrane_nh4_duty_kgd
    assert _close(r.available_o2_kgd, 1536.0), r.available_o2_kgd
    assert _close(r.membrane_nh4_capacity_kgd, 336.1), r.membrane_nh4_capacity_kgd
    assert _close(r.membrane_util, 0.80), r.membrane_util          # was 0.02 under the proxy
    assert _close(r.membrane_share_supported_pct, 29.8), r.membrane_share_supported_pct
    assert r.state == "Tightening", r.state


def test_design_share_default_and_override():
    default = calculate_mabr_stress(_wp(n_modules=80, nh4=1000.0))
    low     = calculate_mabr_stress(_wp(n_modules=80, nh4=1000.0, mabr_design_nh4_fraction=0.15))
    assert default.design_nh4_fraction == 0.30
    assert _close(default.membrane_nh4_duty_kgd, 300.0)
    assert _close(low.membrane_util, 0.5 * default.membrane_util)
    capped = calculate_mabr_stress(_wp(n_modules=80, nh4=1000.0, mabr_design_nh4_fraction=1.7))
    assert capped.design_nh4_fraction == 1.0


def test_event_uses_mass_load_ratio_before_flow_ratio():
    dry = calculate_mabr_stress(_wp(n_modules=80, nh4=1000.0, bod=5000.0, flow=20.0))
    # 3× hydraulic peak, pollutant load only 1.2× (dilute wet-weather flow)
    wet = calculate_mabr_stress(_wp(n_modules=80, nh4=1000.0, bod=5000.0, flow=20.0,
                                    flow_adjusted_flow_mld=60.0, flow_adjusted_bod_kg_d=6000.0))
    assert _close(wet.membrane_util, 1.2 * dry.membrane_util), (wet.membrane_util, dry.membrane_util)
    # no event load supplied → flow ratio is used (conservative) and said so
    blind = calculate_mabr_stress(_wp(n_modules=80, nh4=1000.0, flow=20.0, flow_adjusted_flow_mld=60.0))
    assert _close(blind.membrane_util, 3.0 * dry.membrane_util)
    assert "flow ratio" in blind.domains[0][2]


def test_tn_load_fallback():
    r = calculate_mabr_stress(_wp(n_modules=80, tn=1000.0))
    assert r.util_basis == UTIL_BASIS_LOAD
    assert _close(r.nh4_load_kgd, 700.0)
    assert "TN" in r.domains[0][2]


def test_supplied_o2_capacity_is_used():
    area_based = calculate_mabr_stress(_wp(n_modules=80, nh4=1000.0))
    assert _close(area_based.available_o2_kgd, 80 * MODULE_AREA * O2_FLUX / 1000.0)
    derated = calculate_mabr_stress(_wp(n_modules=80, nh4=1000.0,
                                        mabr_oxygen_capacity_kgod=area_based.available_o2_kgd / 2))
    assert _close(derated.membrane_util, 2 * area_based.membrane_util)


def test_legacy_proxy_when_no_nitrogen_load():
    r = calculate_mabr_stress(_wp(n_modules=4))
    assert r.util_basis == UTIL_BASIS_LEGACY
    assert _close(r.membrane_util, 0.50)          # Kawana calibration unchanged
    assert r.state == "Stable"
    assert r.confidence != "High"
    assert "not scale-aware" in r.domains[0][2]


def _run_all():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    passed = failed = 0
    print("\nMABR Stress Scaling — Test Suite")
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
    print("  ✅ ALL MABR SCALING TESTS PASSED" if failed == 0 else "  ❌ FAILURES DETECTED")
    return failed == 0


if __name__ == "__main__":
    sys.exit(0 if _run_all() else 1)
