"""
core/engineering/capacity_link.py

Clarifier-limited sludge age and train capacity
===============================================

Nitrification needs sludge age; sludge age needs mixed liquor inventory; the clarifier
limits how much mixed liquor it can carry. Checked separately, a plant can be given a
sludge age its clarifier cannot hold. This links the two.

    clarifier limit      MLSS_max   (thickening at average flow, core.engineering.clarifier)
    sludge age it holds  SRT_max = V × MLSS_max / solids leaving, aerobic share × that
    capacity             the largest flow at which the MLSS needed for the required
                         aerobic sludge age still fits under MLSS_max — solids leaving,
                         overflow rate and RAS all scaled with flow

Cross-check, December 2026: an ASM1 / layered-settler simulation of a 6,052 m³ train on
one 1,589 m² clarifier stalled at about 10 days and 5,150 mg/L; this module gives
10.5 days and 5,950 mg/L at SVI 125 mL/g and 9.4 days at SVI 150.

Pure functions — no I/O, no Streamlit.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from core.engineering.clarifier import max_mlss_for_thickening, FLUX_RATING, RAS_RATIO_DEFAULT
from core.engineering.nitrification import min_aerobic_srt_days, DESIGN_SAFETY_FACTOR


@dataclass
class ClarifierLimitedCapacity:
    max_mlss_mg_l:            float   # clarifier limit at the current flow
    max_total_srt_days:       float   # sludge age that MLSS holds
    max_aerobic_srt_days:     float
    safety_factor_at_limit:   float   # nitrification safety factor at the clarifier-limited sludge age
    min_aerobic_srt_days:     float
    capacity_mld_design:      float   # largest flow holding the design safety factor (0 if none)
    capacity_mld_no_margin:   float   # largest flow holding a safety factor of 1.0 (0 if none)
    binding:                  str     # "clarifier" when the clarifier, not the tank, sets the sludge age
    message:                  str


def clarifier_limited_capacity(
    flow_mld: float, reactor_volume_m3: float, aerobic_volume_m3: float,
    solids_leaving_kg_d: float, clarifier_area_m2: float, svi_ml_g: float,
    temperature_c: float, effluent_nh4_mg_l: float, do_mg_l: float = 2.0,
    ras_ratio: Optional[float] = None, operating_mlss_mg_l: Optional[float] = None,
    design_safety_factor: float = DESIGN_SAFETY_FACTOR, rating: float = FLUX_RATING,
) -> Optional[ClarifierLimitedCapacity]:
    """Sludge age and flow the clarifier can support for nitrification. None if inputs are incomplete."""
    if not all((flow_mld, reactor_volume_m3, aerobic_volume_m3, solids_leaving_kg_d, clarifier_area_m2, svi_ml_g)):
        return None
    ras = ras_ratio if (ras_ratio is not None and ras_ratio >= 0) else RAS_RATIO_DEFAULT
    aer = max(0.0, min(1.0, aerobic_volume_m3 / reactor_volume_m3))
    srt_min = min_aerobic_srt_days(temperature_c, effluent_nh4_mg_l, do_mg_l)
    per_ml = solids_leaving_kg_d / flow_mld                      # kg/d of solids per ML/d treated

    def x_max(q_mld):                                            # g/L the clarifier carries at this flow
        sor = q_mld * 1000.0 / 24.0 / clarifier_area_m2
        return max_mlss_for_thickening(svi_ml_g, sor, sor * ras, rating)

    def capacity(sf):                                            # largest flow with x_needed <= x_max
        if srt_min == float("inf"):
            return 0.0
        total_srt = srt_min * sf / aer if aer > 0 else float("inf")
        q, best = flow_mld * 0.05, 0.0
        while q <= flow_mld * 4.0:
            if total_srt * per_ml * q / reactor_volume_m3 <= x_max(q):
                best = q
            else:
                break
            q += flow_mld * 0.01
        return best

    xm = x_max(flow_mld)
    srt_tot = reactor_volume_m3 * xm / solids_leaving_kg_d
    srt_aer = srt_tot * aer
    sf = srt_aer / srt_min if srt_min not in (0.0, float("inf")) else 0.0
    cap_d, cap_0 = capacity(design_safety_factor), capacity(1.0)
    need_mlss = (srt_min * design_safety_factor / aer) * solids_leaving_kg_d / reactor_volume_m3 * 1000.0 if aer > 0 and srt_min != float("inf") else float("inf")
    binding = "clarifier" if need_mlss > xm * 1000.0 else "tank"
    msg = (
        f"At SVI {svi_ml_g:.0f} mL/g the clarifier carries about {xm * 1000:,.0f} mg/L at average flow, which holds "
        f"a sludge age of {srt_tot:.1f} d ({srt_aer:.1f} d aerobic) \u2014 a nitrification safety factor of {sf:.2f}. "
        + (f"The {design_safety_factor:g} design margin would need about {need_mlss:,.0f} mg/L, more than the clarifier "
           f"can carry, so the clarifier sets the nitrifying capacity: about {cap_d:.1f} ML/d with the design margin "
           f"and {cap_0:.1f} ML/d with none (current {flow_mld:.1f} ML/d)."
           if binding == "clarifier" and need_mlss != float("inf") else
           f"The {design_safety_factor:g} design margin needs about {need_mlss:,.0f} mg/L, which the clarifier can carry; "
           f"capacity on this basis is about {cap_d:.1f} ML/d (current {flow_mld:.1f} ML/d).")
    )
    if operating_mlss_mg_l and operating_mlss_mg_l > xm * 1000.0:
        msg += f" The operating MLSS of {operating_mlss_mg_l:,.0f} mg/L is above what the clarifier can carry."
    return ClarifierLimitedCapacity(
        max_mlss_mg_l=round(xm * 1000.0, -1), max_total_srt_days=srt_tot, max_aerobic_srt_days=srt_aer,
        safety_factor_at_limit=sf, min_aerobic_srt_days=srt_min, capacity_mld_design=cap_d,
        capacity_mld_no_margin=cap_0, binding=binding, message=msg,
    )
