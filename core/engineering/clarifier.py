"""
core/engineering/clarifier.py

Secondary clarifier capacity from sludge settleability (solids flux theory)
===========================================================================

    Settling velocity   Vs = V0 × exp(−(k1 + k2 × SVI) × X)      m/h, X in g/L, SVI in mL/g
                        Daigger (1995), Water Environment Research 67(1):
                        ln V0 = 1.871, k1 = 0.1646, k2 = 0.001586
    Limiting flux       minimum of X × r × Vs(X) + u × X for X >= feed MLSS, u = Q_RAS / A
    Rating              r = 0.80 on settling velocity (1-D theory over-predicts capacity;
                        after Ekama & Marais 2004 — value to be confirmed)

    Average flow is checked for thickening at the operating RAS rate.
    A flow peak is checked on the overflow criterion SOR <= r × Vs(feed MLSS), which no RAS
    rate can overcome; the RAS rate needed to thicken through the peak is reported.
    (Holding RAS at a fixed fraction of ADWF through a multiple-of-ADWF peak fails the
    thickening check at any plant size.)

Cross-check, December 2026: against a ten-layer settler in an ASM1 simulation (Breakpoint
Core, BSM1 settling parameters, equivalent to an SVI of roughly 105–120 mL/g) the steady
flow-peak check here is conservative — a 10-hour 3×ADWF peak was carried at about
3,900 mg/L where this check allows about 3,000–3,300 mg/L.

Pure functions — no I/O, no Streamlit.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

_DAIGGER_LN_V0   = 1.871
_DAIGGER_K1      = 0.1646
_DAIGGER_K2      = 0.001586
FLUX_RATING      = 0.80
SVI_VALID_RANGE  = (35.0, 400.0)     # mL/g — range of the correlation database
SOR_AVG_LIMIT_M_H  = 1.0             # fixed overflow-rate limits used across WaterPoint
SOR_PEAK_LIMIT_M_H = 1.5
RAS_RATIO_DEFAULT  = 1.0


def settling_velocity_m_h(svi_ml_g: float, x_g_l: float) -> float:
    """Zone settling velocity from SVI — Daigger (1995)."""
    import math
    return math.exp(_DAIGGER_LN_V0 - (_DAIGGER_K1 + _DAIGGER_K2 * svi_ml_g) * x_g_l)


def limiting_solids_flux(svi_ml_g: float, feed_x_g_l: float, underflow_m_h: float,
                         rating: float = 1.0) -> Tuple[float, float]:
    """
    State point analysis. Returns (limiting flux kg/m²·h, concentration g/L where it occurs).

    The total flux curve is G(X) = X·rating·Vs(X) + u·X. The clarifier is safe when
    the applied flux does not exceed the minimum of G for X >= feed concentration.
    A minimum at the feed concentration itself is the overflow criterion
    (Q/A <= rating·Vs at the feed MLSS); a minimum above it is the thickening criterion.

    The rating derates the settling velocity, not the bulk underflow transport, so
    the two criteria stay consistent: with enough RAS the limit tends to the
    overflow criterion and no further.
    """
    def g(c):
        return c * rating * settling_velocity_m_h(svi_ml_g, c) + underflow_m_h * c

    # coarse scan, then a fine scan around the coarse minimum (the curve has one interior minimum at most)
    best_g, best_x = g(feed_x_g_l), feed_x_g_l
    x = feed_x_g_l + 0.1
    while x <= 40.0:
        v = g(x)
        if v < best_g:
            best_g, best_x = v, x
        x += 0.1
    lo, hi = max(feed_x_g_l, best_x - 0.1), min(40.0, best_x + 0.1)
    x = lo
    while x <= hi + 1e-12:
        v = g(x)
        if v < best_g:
            best_g, best_x = v, x
        x += 0.01
    return best_g, best_x


def required_ras_ratio(svi_ml_g: float, feed_x_g_l: float, overflow_m_h: float,
                       avg_overflow_m_h: float, rating: float = 1.0) -> Optional[float]:
    """
    Smallest RAS flow, as a ratio of average flow, at which the clarifier carries
    the given overflow rate at the feed MLSS. None when the overflow criterion
    fails (no RAS rate is enough) or more than 5× average flow would be needed.
    """
    if overflow_m_h >= rating * settling_velocity_m_h(svi_ml_g, feed_x_g_l):
        return None
    k = 0.0
    while k <= 5.0001:
        u = k * avg_overflow_m_h
        if (overflow_m_h + u) * feed_x_g_l <= limiting_solids_flux(svi_ml_g, feed_x_g_l, u, rating)[0] + 1e-9:
            return round(k, 2)
        k += 0.05
    return None


def max_mlss_for_overflow(svi_ml_g: float, overflow_m_h: float, rating: float = 1.0) -> float:
    """Highest feed MLSS (g/L) at which overflow_m_h stays below rating × Vs — the overflow criterion inverted."""
    import math
    if overflow_m_h <= 0:
        return float("inf")
    return max(0.0, (_DAIGGER_LN_V0 + math.log(rating) - math.log(overflow_m_h)) / (_DAIGGER_K1 + _DAIGGER_K2 * svi_ml_g))


def max_mlss_for_thickening(svi_ml_g: float, overflow_m_h: float, underflow_m_h: float, rating: float = 1.0) -> float:
    """Highest feed MLSS (g/L, to 0.05) at which the applied flux stays within the limiting flux at this RAS."""
    def fits(c):
        return (overflow_m_h + underflow_m_h) * c <= limiting_solids_flux(svi_ml_g, c, underflow_m_h, rating)[0]

    if not fits(0.5):
        return 0.0
    lo, hi = 0.5, 12.0
    if fits(hi):
        return hi
    for _ in range(14):                       # bisection: the applied-to-limiting ratio rises with MLSS
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if fits(mid) else (lo, mid)
    import math
    return math.floor(lo / 0.05 + 1e-9) * 0.05



@dataclass
class ClarifierCheck:
    utilisation:        float      # worst ratio to its limit (1.0 = at the limit)
    governing:          str
    sor_avg_m_h:        float
    sor_event_m_h:      float
    slr_avg_kg_m2_h:    float
    flux_limit_kg_m2_h: float      # rated limiting flux at the operating RAS
    event_sor_limit_m_h: float     # rating × Vs at the feed MLSS
    max_mlss_avg_mg_l:   float
    max_mlss_event_mg_l: float     # 0 when there is no flow peak
    ras_required_ratio:  float     # RAS / average flow needed through the peak; 0 if none works or no peak
    ras_ratio:           float
    svi_ml_g:            float
    overloaded:          bool
    detail:              str


def assess_clarifier(
    average_flow_mld: float, area_m2: float, mlss_mg_l: float, svi_ml_g: float,
    event_flow_mld: Optional[float] = None, ras_ratio: Optional[float] = None,
    rating: float = FLUX_RATING,
) -> ClarifierCheck:
    """Clarifier loading against SVI-based limits, at average flow and through a flow peak."""
    ras   = ras_ratio if (ras_ratio is not None and ras_ratio >= 0) else RAS_RATIO_DEFAULT
    x     = mlss_mg_l / 1000.0
    q_avg = average_flow_mld * 1000.0 / 24.0
    q_evt = max(event_flow_mld or 0.0, average_flow_mld) * 1000.0 / 24.0
    sor_avg, sor_evt, u = q_avg / area_m2, q_evt / area_m2, q_avg * ras / area_m2
    is_event = q_evt > q_avg * 1.001
    flux_lim = limiting_solids_flux(svi_ml_g, x, u, rating)[0]
    sor_lim  = rating * settling_velocity_m_h(svi_ml_g, x)
    slr_avg  = (sor_avg + u) * x
    note = f" (SVI {svi_ml_g:.0f} mL/g" + ("" if SVI_VALID_RANGE[0] <= svi_ml_g <= SVI_VALID_RANGE[1]
                                           else ", outside correlation range") + ")"
    checks = [("SOR at average flow", sor_avg / SOR_AVG_LIMIT_M_H, f"{sor_avg:.2f} m/h vs {SOR_AVG_LIMIT_M_H:.1f}"),
              ("solids flux at average flow", slr_avg / flux_lim, f"{slr_avg:.1f} kg/m\u00b2\u00b7h vs {flux_lim:.1f}{note}")]
    req = 0.0
    if is_event:
        k = q_evt / q_avg
        checks.append((f"SOR at {k:.1f}\u00d7 ADWF", sor_evt / SOR_PEAK_LIMIT_M_H, f"{sor_evt:.2f} m/h vs {SOR_PEAK_LIMIT_M_H:.1f}"))
        checks.append((f"overflow rate vs settling velocity at {k:.1f}\u00d7 ADWF", sor_evt / sor_lim,
                       f"{sor_evt:.2f} m/h vs {sor_lim:.2f}{note}"))
        req = required_ras_ratio(svi_ml_g, x, sor_evt, sor_avg, rating) or 0.0
    name, util, val = max(checks, key=lambda c: c[1])
    return ClarifierCheck(
        utilisation=util, governing=f"{name}: {val} limit", sor_avg_m_h=sor_avg, sor_event_m_h=sor_evt,
        slr_avg_kg_m2_h=slr_avg, flux_limit_kg_m2_h=flux_lim, event_sor_limit_m_h=sor_lim,
        max_mlss_avg_mg_l=round(1000 * max_mlss_for_thickening(svi_ml_g, sor_avg, u, rating), -1),
        max_mlss_event_mg_l=round(1000 * max_mlss_for_overflow(svi_ml_g, sor_evt, rating), -1) if is_event else 0.0,
        ras_required_ratio=req, ras_ratio=ras, svi_ml_g=svi_ml_g, overloaded=util >= 1.0,
        detail=f"clarifier {area_m2:.0f} m\u00b2 at {util:.0%} of limit \u2014 {name} {val}",
    )
