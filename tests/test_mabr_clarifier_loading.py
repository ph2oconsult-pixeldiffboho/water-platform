"""
tests/test_mabr_clarifier_loading.py

MABR stress engine — calculated secondary clarifier loading
===========================================================

In hybrid (OxyFAS) mode the clarifier used to be represented only by a manual
clarifier_stress_flag plus a flow-ratio heuristic. When a clarifier area is
supplied the engine now calculates:

    SOR = Q / A                       limit 1.0 m/h average, 1.5 m/h event
    SLR = (Q + Q_RAS) × MLSS / A      limit 6 kg/m²·h average, 8 kg/m²·h event

with RAS held at ratio × average flow. The worst ratio becomes the hybrid
domain utilisation.

Cases:
  1. Arithmetic — SOR and SLR at average and event flow
  2. Reference train on DuPont's basis: tight at average, overloaded at 3× ADWF
  3. More clarifier area relieves the constraint
  4. Design peak flow governs even in a dry-weather scenario
  5. MLSS missing → SOR only; RAS missing → 100% assumed and said so
  6. Area from process_limits is used when clarifier_area_m2 is absent
  7. No area → original flag / heuristic behaviour unchanged
  8. Failure mode raised from the calculation without the manual flag
  13-19. With an SVI supplied: Daigger (1995) settling velocity; state point
        limiting flux with a 0.80 rating on settling velocity; average flow
        checked for thickening at the current RAS; a flow peak judged on the
        overflow criterion with the RAS rate needed reported; inDENSE as an
        SVI reduction to a 125 mL/g planning value (80 mL/g potential beside it)
        or a site value; the MLSS the clarifier can carry; the reference case
  9-12. inDENSE put forward when the clarifier is constraining, with the
        1.3× capacity factor tested against the calculated loading
"""
from __future__ import annotations
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from apps.wastewater_app.waterpoint_adapter import (  # noqa: E402
    WaterPointInput, WPLoad, WPProcessLimits,
)
from apps.wastewater_app.waterpoint_mabr import (  # noqa: E402
    calculate_mabr_stress, detect_mabr_failure_modes, generate_mabr_decisions,
    settling_velocity_m_h, limiting_solids_flux, required_ras_ratio,
    CLAR_BASIS_CALC, CLAR_BASIS_FLAG, SLR_BASIS_SVI, SLR_BASIS_FIXED,
)

# Reference train, DuPont OxyMem design summary rev 1 (18/12/26)
Q, AREA, MLSS = 22.0, 1589.0, 5000.0


def _wp(flow_mult=1.0, area=AREA, mlss=MLSS, ras=1.0, **kw) -> WaterPointInput:
    base = dict(
        average_flow_mld=Q, technology_code="mabr_oxyfas",
        current_load=WPLoad(nh4_kg_d=1126.4, bod_kg_d=7559.9),
        flow_adjusted_flow_mld=Q * flow_mult, flow_adjusted_bod_kg_d=7559.9,
        mabr_enabled=True, mabr_mode="oxyfas", mabr_module_count=80,
        mabr_membrane_area_m2=128000.0, mabr_design_nh4_fraction=0.239,
        mabr_mixing_mode="airlift", clarifier_area_m2=area, mlss_mgL=mlss, ras_ratio=ras,
        cod_to_n_ratio=10.2, internal_recycle_ratio=2.0,
    )
    base.update(kw)
    return WaterPointInput(**base)


def _close(a, b, tol=0.02):
    return abs(a - b) <= tol * max(1.0, abs(b))


def test_arithmetic():
    r = calculate_mabr_stress(_wp(flow_mult=3.0))
    q = Q * 1000 / 24
    assert r.clarifier_basis == CLAR_BASIS_CALC
    assert _close(r.clarifier_sor_avg_m_h, q / AREA)
    assert _close(r.clarifier_sor_event_m_h, 3 * q / AREA)
    assert _close(r.clarifier_slr_avg_kg_m2_h, (q + q) * 5.0 / AREA)
    assert _close(r.clarifier_slr_event_kg_m2_h, (3 * q + q) * 5.0 / AREA)
    assert _close(r.clarifier_event_flow_mld, 66.0)


def test_reference_train_average_is_tight_and_peak_is_overloaded():
    avg = calculate_mabr_stress(_wp())
    assert _close(avg.clarifier_slr_avg_kg_m2_h, 5.77)       # DuPont sheet: 135 kg/m²·d
    assert _close(avg.clarifier_util, 0.96), avg.clarifier_util
    assert "solids loading at average flow" in avg.clarifier_governing
    assert avg.hybrid_constrained and not avg.clarifier_overloaded
    assert avg.state == "Fragile", avg.state

    peak = calculate_mabr_stress(_wp(flow_mult=3.0))
    assert _close(peak.clarifier_slr_event_kg_m2_h, 11.54)
    assert _close(peak.clarifier_util, 1.44), peak.clarifier_util
    assert "solids loading at 3.0" in peak.clarifier_governing
    assert peak.clarifier_overloaded
    assert peak.primary_constraint.startswith("Hybrid AS integration")
    worse = calculate_mabr_stress(_wp(flow_mult=4.0))
    assert worse.clarifier_util > peak.clarifier_util


def test_more_area_relieves_the_constraint():
    one = calculate_mabr_stress(_wp())
    more = calculate_mabr_stress(_wp(area=AREA * 1.5))      # clarifiers 5 and 6 shared over 4 trains
    assert _close(more.clarifier_util, one.clarifier_util / 1.5)
    assert not more.hybrid_constrained
    assert more.state != "Fragile"


def test_design_peak_governs_in_dry_weather():
    r = calculate_mabr_stress(_wp(peak_flow_mld=Q * 3.0))
    assert _close(r.clarifier_event_flow_mld, 66.0)
    assert r.clarifier_overloaded


def test_missing_mlss_and_ras():
    sor_only = calculate_mabr_stress(_wp(flow_mult=3.0, mlss=None))
    assert sor_only.clarifier_slr_event_kg_m2_h == 0.0
    assert _close(sor_only.clarifier_util, (3 * Q * 1000 / 24 / AREA) / 1.5)
    assert "SOR only" in sor_only.domains[3][2]
    no_ras = calculate_mabr_stress(_wp(ras=None))
    assert _close(no_ras.clarifier_slr_avg_kg_m2_h, 5.77)
    assert "assumed" in no_ras.domains[3][2]


def test_area_from_process_limits():
    r = calculate_mabr_stress(_wp(clarifier_area_m2=None,
                                  process_limits=WPProcessLimits(clarifier_capacity_m2=AREA)))
    assert r.clarifier_basis == CLAR_BASIS_CALC
    assert _close(r.clarifier_util, 0.96)


def test_no_area_keeps_flag_behaviour():
    quiet = calculate_mabr_stress(_wp(clarifier_area_m2=None))
    assert quiet.clarifier_basis == CLAR_BASIS_FLAG and quiet.clarifier_util == 0.0
    assert not quiet.hybrid_constrained
    flagged = calculate_mabr_stress(_wp(clarifier_area_m2=None, clarifier_stress_flag=True))
    assert flagged.hybrid_constrained and flagged.state == "Fragile"
    # flow-ratio heuristic still applies without an area: 0.30 + (3.0 - 1.5) × 0.15
    wet = calculate_mabr_stress(_wp(clarifier_area_m2=None, flow_mult=3.0))
    assert _close(dict((d[0], d[1]) for d in wet.domains)["Hybrid AS integration"], 0.525)


def test_failure_mode_from_calculation():
    wp = _wp(flow_mult=3.0)
    m = calculate_mabr_stress(wp)
    modes = {x.title: x for x in detect_mabr_failure_modes(wp, m)}
    clar = modes["Clarifier limitation in hybrid mode"]
    assert clar.severity == "High"
    assert "144%" in clar.description
    wp2 = _wp(area=AREA * 3)
    assert "Clarifier limitation in hybrid mode" not in {
        x.title for x in detect_mabr_failure_modes(wp2, calculate_mabr_stress(wp2))}


def _medium(wp):
    m = calculate_mabr_stress(wp)
    return m, generate_mabr_decisions(wp, m, detect_mabr_failure_modes(wp, m))["medium_term"]


def test_indense_offered_and_sufficient_at_average_flow():
    m, medium = _medium(_wp())                       # 96% of limit
    assert m.indense_candidate and m.indense_sufficient
    assert _close(m.clarifier_util_with_indense, 0.96 / 1.3)
    assert medium[0].startswith("Evaluate inDENSE")
    assert "96%" in medium[0] and "74%" in medium[0] and "alone restores headroom" in medium[0]
    assert "settling tests" in medium[1]


def test_indense_not_sufficient_alone_at_storm_flow():
    m, medium = _medium(_wp(flow_mult=3.0))          # 144% of limit
    assert m.indense_candidate and not m.indense_sufficient
    assert _close(m.clarifier_util_with_indense, 1.44 / 1.3)
    assert "does not clear the overload" in medium[0]
    assert "additional clarifier area" in medium[0]
    # inDENSE plus clarifiers 5 and 6 (1.5 clarifiers per train) holds to 4× ADWF
    m4, _ = _medium(_wp(flow_mult=4.0, area=AREA * 1.5))
    assert m4.clarifier_overloaded and m4.indense_sufficient


def test_indense_not_offered_when_clarifier_has_headroom():
    m, medium = _medium(_wp(area=AREA * 1.5))        # 64% of limit
    assert not m.indense_candidate
    assert not any("inDENSE" in x for x in medium)


def test_indense_offered_on_flag_without_area():
    m, medium = _medium(_wp(clarifier_area_m2=None, clarifier_stress_flag=True))
    assert m.indense_candidate and m.clarifier_util_with_indense == 0.0
    assert "flagged but not quantified" in medium[0]


# ── SVI-based solids flux limit ───────────────────────────────────────────────
# Daigger (1995): Vs = exp(1.871 − (0.1646 + 0.001586·SVI)·X), m/h.

def test_settling_velocity_correlation():
    import math
    assert _close(settling_velocity_m_h(120.0, 5.0), math.exp(1.871 - (0.1646 + 0.001586 * 120) * 5), 1e-9)
    assert _close(settling_velocity_m_h(120.0, 5.0), 1.10)
    assert settling_velocity_m_h(80.0, 5.0) > settling_velocity_m_h(150.0, 5.0)
    assert settling_velocity_m_h(120.0, 3.0) > settling_velocity_m_h(120.0, 5.0)


def test_limiting_flux_state_point():
    u = (Q * 1000 / 24) / AREA                     # RAS 100% of ADWF over one clarifier
    g, x = limiting_solids_flux(120.0, 5.0, u)                  # unrated
    assert _close(g, 7.59) and _close(x, 9.07), (g, x)          # thickening minimum above feed MLSS
    def G(c): return c * settling_velocity_m_h(120.0, c) + u * c
    assert G(x - 0.5) > g and G(x + 0.5) > g                    # flat at the minimum
    assert limiting_solids_flux(150.0, 5.0, u)[0] < g < limiting_solids_flux(80.0, 5.0, u)[0]
    assert limiting_solids_flux(120.0, 5.0, 2 * u)[0] > g       # more RAS, more capacity
    # the rating derates settling velocity only
    g_r, x_r = limiting_solids_flux(120.0, 5.0, u, rating=0.80)
    assert _close(g_r, 7.04) and g_r > 0.80 * g
    # high RAS: no thickening minimum — the feed concentration (overflow criterion) governs
    g_hi, x_hi = limiting_solids_flux(120.0, 5.0, 3.0, rating=0.80)
    assert x_hi == 5.0 and _close(g_hi, 5.0 * (0.80 * settling_velocity_m_h(120.0, 5.0) + 3.0))


def test_required_ras_ratio():
    vs = settling_velocity_m_h(120.0, 3.0)
    # overflow below the rated settling velocity: some RAS rate works, and more overflow needs more
    low  = required_ras_ratio(120.0, 3.0, 0.8, 0.385, 0.80)
    high = required_ras_ratio(120.0, 3.0, 1.15, 0.385, 0.80)
    assert low is not None and high is not None and high > low
    # at that RAS the state point is just satisfied; just below it is not
    u = high * 0.385
    assert (1.15 + u) * 3.0 <= limiting_solids_flux(120.0, 3.0, u, 0.80)[0] + 1e-6
    u = (high - 0.05) * 0.385
    assert (1.15 + u) * 3.0 > limiting_solids_flux(120.0, 3.0, u, 0.80)[0]
    # overflow at or above the rated settling velocity: no RAS rate is enough
    assert required_ras_ratio(120.0, 3.0, 0.80 * vs, 0.385, 0.80) is None
    assert required_ras_ratio(120.0, 5.0, 1.15, 0.385, 0.80) is None


def test_svi_replaces_fixed_solids_limit():
    fixed = calculate_mabr_stress(_wp())
    assert fixed.clarifier_slr_basis == SLR_BASIS_FIXED and fixed.clarifier_flux_limit_kg_m2_h == 0.0
    r = calculate_mabr_stress(_wp(svi_mLg=120.0))
    assert r.clarifier_slr_basis == SLR_BASIS_SVI
    assert _close(r.clarifier_flux_limit_kg_m2_h, 7.04)          # rated limiting flux at RAS 100%
    assert _close(r.clarifier_util, 5.77 / 7.04)                 # 82%
    assert "solids flux at average flow" in r.clarifier_governing and "SVI 120" in r.clarifier_governing
    good = calculate_mabr_stress(_wp(svi_mLg=90.0))
    poor = calculate_mabr_stress(_wp(svi_mLg=150.0))
    bad  = calculate_mabr_stress(_wp(svi_mLg=200.0))
    assert good.clarifier_util < r.clarifier_util < poor.clarifier_util < bad.clarifier_util
    assert not good.hybrid_constrained and poor.hybrid_constrained and bad.clarifier_overloaded
    assert "outside correlation range" in calculate_mabr_stress(_wp(svi_mLg=450.0)).clarifier_governing


def test_indense_modelled_as_svi_reduction():
    # Planning value 125 mL/g drives the verdict; the 80 mL/g potential is reported beside it.
    m, medium = _medium(_wp(svi_mLg=150.0))                      # 93% of limit
    assert m.indense_candidate and m.indense_sufficient
    assert m.indense_target_svi_ml_g == 125.0 and m.indense_potential_svi_ml_g == 80.0
    assert m.clarifier_util_with_indense_potential < m.clarifier_util_with_indense < m.clarifier_util
    assert _close(m.clarifier_util_with_indense_potential, 0.67)
    assert "SVI reduced from 150 to 125 mL/g (planning value)" in medium[0]
    assert "potential of 80 mL/g" in medium[0]
    # sludge already at the planning value: no gain assumed, but the potential is still shown
    m125, medium125 = _medium(_wp(svi_mLg=120.0, flow_mult=3.0))
    assert m125.indense_candidate and not m125.indense_sufficient
    assert _close(m125.clarifier_util_with_indense, m125.clarifier_util, 0.002)
    assert "little further gain assumed" in medium125[0] and "potential of 80 mL/g" in medium125[0]
    # sludge already better than the potential: nothing more to report
    m75, medium75 = _medium(_wp(svi_mLg=75.0, flow_mult=3.0))
    assert _close(m75.clarifier_util_with_indense_potential, m75.clarifier_util, 0.002)
    assert "potential of" not in medium75[0]


def test_indense_site_target_svi():
    generic = calculate_mabr_stress(_wp(svi_mLg=200.0))
    site    = calculate_mabr_stress(_wp(svi_mLg=200.0, indense_target_svi_mLg=100.0))
    assert generic.indense_target_svi_ml_g == 125.0 and site.indense_target_svi_ml_g == 100.0
    assert site.clarifier_util_with_indense < generic.clarifier_util_with_indense
    as_is = calculate_mabr_stress(_wp(svi_mLg=100.0))
    assert _close(site.clarifier_util_with_indense, as_is.clarifier_util, 0.002)
    assert "to 100 mL/g" in site.indense_basis
    # a site value better than the published potential also caps the potential
    best = calculate_mabr_stress(_wp(svi_mLg=200.0, indense_target_svi_mLg=60.0))
    assert best.indense_potential_svi_ml_g == 60.0


def test_reference_train_planning_case_and_mlss_limits():
    # Reference plant: SVI 225 mL/g today, 125 for planning, 80 potential; MABR basis 5,000 mg/L; clarifiers 5 and 6.
    m, medium = _medium(_wp(svi_mLg=225.0, flow_mult=3.0, area=AREA * 1.5))
    assert _close(m.clarifier_util, 3.01) and _close(m.clarifier_util_with_indense, 1.36)
    assert _close(m.clarifier_util_with_indense_potential, 0.95)
    assert not m.indense_sufficient and m.indense_sufficient_at_potential
    # MLSS the clarifier can carry: average flow (thickening) and through the peak (overflow)
    assert _close(m.clarifier_max_mlss_avg_mgL, 4700) and _close(m.clarifier_max_mlss_avg_indense_mgL, 6750)
    assert _close(m.clarifier_max_mlss_event_mgL, 2890) and _close(m.clarifier_max_mlss_event_indense_mgL, 4150)
    # at today's SVI the clarifier cannot carry the hybrid's MLSS even at average flow: inDENSE is a precondition
    assert "precondition for this intensification" in medium[0] and "4,700 mg/L" in medium[0]
    assert "not to be relied on for planning" in medium[0]
    assert medium[1].startswith("MLSS is the storm lever") and "2,890 mg/L" in medium[1] and "4,150 mg/L" in medium[1]
    # a clarifier that can carry the MLSS at average flow keeps the ordinary wording
    _, ok = _medium(_wp(svi_mLg=150.0))
    assert ok[0].startswith("Evaluate inDENSE")


def test_flow_peak_judged_on_overflow_criterion():
    # Holding RAS at 100% of ADWF through a 3× peak fails thickening by construction,
    # so the peak is judged on overflow rate vs rated settling velocity instead.
    # (inDENSE site value 80 mL/g in this test.)
    # One clarifier, 3× ADWF: 1.73 m/h against 0.88 now and 1.21 with inDENSE.
    m, medium = _medium(_wp(svi_mLg=120.0, flow_mult=3.0, indense_target_svi_mLg=80.0))
    storm = next(x for x in medium if x.startswith("Storm RAS strategy"))
    assert "overflow rate vs settling velocity at 3.0" in m.clarifier_governing
    assert _close(m.clarifier_event_sor_limit_m_h, 0.88) and _close(m.clarifier_event_sor_limit_indense_m_h, 1.21)
    assert _close(m.clarifier_util, 1.73 / 0.88, 0.02)
    assert m.event_sor_exceeds_settling and m.event_sor_exceeds_settling_indense
    assert m.event_ras_required_ratio == 0.0
    assert m.clarifier_util_event_constant_ras > 1.0            # reported, not governing
    assert "no RAS rate makes this condition safe" in storm
    # 1.5 clarifiers, 3× ADWF: 1.15 m/h — over the limit now, within it with inDENSE
    m, medium = _medium(_wp(svi_mLg=120.0, flow_mult=3.0, area=AREA * 1.5, indense_target_svi_mLg=80.0))
    storm = next(x for x in medium if x.startswith("Storm RAS strategy"))
    assert m.event_sor_exceeds_settling and not m.event_sor_exceeds_settling_indense
    assert m.indense_sufficient and m.event_ras_required_ratio_indense > m.event_ras_current_ratio
    assert "with inDENSE the event needs RAS of about" in storm
    # lower MLSS to the clarifier restores capacity, and reports the RAS rate it needs
    lean = calculate_mabr_stress(_wp(svi_mLg=120.0, flow_mult=3.0, area=AREA * 1.5, mlss=3000.0))
    assert lean.clarifier_util < 1.0 and not lean.event_sor_exceeds_settling
    assert 0.0 < lean.event_ras_required_ratio <= 1.0
    assert lean.clarifier_max_mlss_event_mgL > 3000


def _run_all():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    passed = failed = 0
    print("\nMABR Clarifier Loading — Test Suite")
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
    print("  ✅ ALL MABR CLARIFIER TESTS PASSED" if failed == 0 else "  ❌ FAILURES DETECTED")
    return failed == 0


if __name__ == "__main__":
    sys.exit(0 if _run_all() else 1)
