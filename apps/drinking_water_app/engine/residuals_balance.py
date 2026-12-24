"""
AquaPoint residuals balance: wash water and sludge, hour by hour.

Filter wash water and clarifier sludge go to a balancing volume, are fed to gravity thickeners,
the supernatant is returned to the head of the plant (or to the raw water storage) and the
thickened sludge leaves to lagoons or dewatering. The model carries water and dry solids.

Two uses:

  1. Check an existing system: with the storage entered, does anything overflow.
  2. Size a system with no discharge: storage is left unlimited and the largest volume held is
     the storage needed. A case whose stored volume keeps rising cannot be contained at any
     tank size; the return flow or the thickeners are too small for the wash water.

The planning values are in ResidualsBasis and are listed in the values register.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

KL_PER_D_PER_L_S = 86.4          # 1 L/s for a day, in kL
KL_PER_H_PER_L_S = 3.6           # 1 L/s for an hour, in kL


@dataclass
class ResidualsBasis:
    thickener_capture: float = 0.95            # share of feed solids leaving in the thickened sludge
    thickened_solids_pct: float = 2.0          # thickened sludge, % dry solids
    clarifier_sludge_pct: float = 0.5          # clarifier or flotation sludge as drawn off, % dry solids
    thickener_rise_m_h: float = 1.0            # upflow rate the thickener area is checked and sized at
    contained_tolerance: float = 0.005         # stored volume may rise by this share of a day's inflow and still count as steady
    return_high_share: float = 0.10            # a return above this share of the raw water is flagged
    longest_filter_run_h: float = 72.0         # a filter is washed at least this often, however little it has collected


@dataclass
class ResidualsCase:
    flow_ml_d: float                           # raw water treated
    solids_kg_ml: float                        # dry solids produced per ML treated
    washes_per_day: int
    wash_volume_kl: float                      # one wash, with any drain down or filter to waste
    share_to_filters: float = 1.0              # share of the solids reaching the filters (1 with no clarifier)
    return_limit_l_s: Optional[float] = None   # None: no limit
    thickener_area_m2: Optional[float] = None  # None: thickeners do not limit
    storage_kl: Optional[float] = None         # None: unlimited (sizing)
    days: int = 28
    event_start_h: int = 72
    event_hours: int = 0
    event_flow_ml_d: Optional[float] = None
    event_solids_kg_ml: Optional[float] = None
    event_washes_per_day: Optional[int] = None
    outage_start_h: int = 240                  # hours in which nothing can be returned
    outage_hours: int = 0
    lagoon_volume_kl: float = 0.0
    lagoon_decant_share: float = 0.0           # share of the sludge volume leaving the lagoons as decant and evaporation


def _washes_in_hour(h: int, n: int) -> int:
    """Spread n washes over the day's 24 hours, whole washes only."""
    a = math.ceil(round((h + 1) * n / 24.0, 6)); b = math.ceil(round(h * n / 24.0, 6))
    return a - b


def steady_requirement(case: ResidualsCase, basis: Optional[ResidualsBasis] = None, event: bool = False) -> Dict[str, Any]:
    """Daily balance with nothing held back: what has to be returned and thickened for no discharge."""
    b = basis or ResidualsBasis()
    flow = case.event_flow_ml_d if event and case.event_flow_ml_d is not None else case.flow_ml_d
    kgml = case.event_solids_kg_ml if event and case.event_solids_kg_ml is not None else case.solids_kg_ml
    n = case.event_washes_per_day if event and case.event_washes_per_day is not None else case.washes_per_day
    ds = flow * kgml
    wash = n * case.wash_volume_kl
    clar_ds = ds * (1.0 - case.share_to_filters)
    clar_vol = clar_ds / (b.clarifier_sludge_pct * 10.0)
    inflow = wash + clar_vol
    feed_conc = ds / inflow if inflow > 0 else 0.0                       # kg/kL
    thick_share = min(1.0, b.thickener_capture * feed_conc / (b.thickened_solids_pct * 10.0))
    sludge = inflow * thick_share
    ret = inflow - sludge
    return {
        "dry_solids_kg_d": ds, "wash_water_kl_d": wash, "clarifier_sludge_kl_d": clar_vol, "inflow_kl_d": inflow,
        "thickened_sludge_kl_d": sludge, "return_kl_d": ret, "return_l_s": ret / KL_PER_D_PER_L_S,
        "return_share_of_flow": ret / (flow * 1000.0) if flow > 0 else None,
        "thickener_area_m2": inflow / 24.0 / b.thickener_rise_m_h,
        "feed_solids_pct": feed_conc / 10.0,
    }


def case_from_analysis(inputs: Dict[str, Any], results: Dict[str, Any],
                       basis: Optional[ResidualsBasis] = None) -> Optional[Dict[str, Any]]:
    """The residuals case the train analysis and its filter capacity check imply. None where there are no filters to wash."""
    cap = (results or {}).get("filter_capacity")
    if not cap or cap.get("status") in (None, "not assessed"):
        return None
    flow = float(cap.get("demand_ML_d") or 0.0)
    if flow <= 0:
        return None
    needed = cap.get("backwashes_needed_per_day")
    capacity = float(cap.get("backwash_capacity_per_day") or 0.0)
    n_filters = int((cap.get("filters") or {}).get("number") or 0)
    notes: List[str] = []
    b = basis or ResidualsBasis()
    floor = int(math.ceil(n_filters * 24.0 / b.longest_filter_run_h))
    if needed is None or float(needed) < floor:                  # runs end on time, not on solids
        washes = floor
        notes.append(f"Runs are ended at {b.longest_filter_run_h:g} hours, so {floor} washes a day are taken "
                     f"for the {n_filters} filters.")
    else:
        washes = int(math.ceil(min(float(needed), capacity) if capacity > 0 else float(needed)))
        if capacity > 0 and float(needed) > capacity + 1e-6:
            notes.append(f"The filters need {float(needed):,.0f} washes a day but the wash system can do {capacity:,.0f}: "
                         "the balance is at the wash system's capacity, and the plant cannot hold its output.")
    wash_kl = float(cap.get("backwash_volume_m3") or 0.0)
    if wash_kl <= 0:
        notes.append("No wash volume is given for the filters: enter it.")
    case = ResidualsCase(flow_ml_d=flow, solids_kg_ml=float(cap.get("solids_total_mg_l") or 0.0),      # mg/L is kg/ML
                         washes_per_day=washes, wash_volume_kl=wash_kl,
                         share_to_filters=float(cap.get("share_to_filters") or 1.0))
    src = (f"{flow:,.1f} ML/d required; {case.solids_kg_ml:.1f} mg/L of solids produced, "
           f"{case.share_to_filters:.0%} reaching the filters"
           + (f" after {str(cap['clarifier']).replace('_', ' ')}" if cap.get("clarifier") else " (direct filtration)")
           + f"; {washes} wash{'' if washes == 1 else 'es'} a day of {wash_kl:,.0f} kL; filters {(cap.get('filters') or {}).get('source', '')}.")
    return {"case": case, "source": src, "notes": notes}


def residuals_from_analysis(inputs: Dict[str, Any], results: Dict[str, Any],
                            basis: Optional[ResidualsBasis] = None) -> Optional[Dict[str, Any]]:
    """Daily residuals requirement for the train analysed: what has to be returned and thickened for no discharge."""
    b = basis or ResidualsBasis()
    link = case_from_analysis(inputs, results, b)
    if link is None:
        return None
    c = link["case"]
    need = steady_requirement(c, b)
    share = need["return_share_of_flow"] or 0.0
    high = share > b.return_high_share + 1e-9
    summary = (f"Residuals: {need['inflow_kl_d'] / 1000.0:,.2f} ML/d of wash water and sludge. For no discharge "
               f"{need['return_l_s']:,.0f} L/s has to be returned ({share:.1%} of raw water), on "
               f"{need['thickener_area_m2']:,.0f} m² of thickener at {b.thickener_rise_m_h:g} m/h, leaving "
               f"{need['thickened_sludge_kl_d']:,.0f} kL/d of sludge at {b.thickened_solids_pct:g}% solids.")
    if high:
        summary += f" The return is above {b.return_high_share:.0%} of raw water."
    return {"case": {k: getattr(c, k) for k in ("flow_ml_d", "solids_kg_ml", "washes_per_day", "wash_volume_kl", "share_to_filters")},
            "source": link["source"], "notes": link["notes"], "requirement": need, "return_high": high, "summary": summary}


def simulate_residuals(case: ResidualsCase, basis: Optional[ResidualsBasis] = None) -> Dict[str, Any]:
    """Hourly water and dry solids balance over the run."""
    b = basis or ResidualsBasis()
    if case.days < 2: raise ValueError("the run must be at least 2 days")
    if not (0.0 <= case.share_to_filters <= 1.0): raise ValueError("share of solids to the filters must be between 0 and 1")
    if case.wash_volume_kl < 0 or case.washes_per_day < 0: raise ValueError("washes and wash volume cannot be negative")
    N = 24 * case.days
    S = SM = FM = 0.0
    hist: List[float] = []; ret_h: List[float] = []; feed_h: List[float] = []; over_h: List[float] = []
    tot = dict(inflow=0.0, ret=0.0, sludge=0.0, over=0.0, ds=0.0, sludge_ds=0.0, ret_ds=0.0, over_ds=0.0)
    thick_cap = (case.thickener_area_m2 * b.thickener_rise_m_h) if case.thickener_area_m2 else None
    for t in range(N):
        h = t % 24
        ev = case.event_hours > 0 and case.event_start_h <= t < case.event_start_h + case.event_hours
        out = case.outage_hours > 0 and case.outage_start_h <= t < case.outage_start_h + case.outage_hours
        flow = case.event_flow_ml_d if ev and case.event_flow_ml_d is not None else case.flow_ml_d
        kgml = case.event_solids_kg_ml if ev and case.event_solids_kg_ml is not None else case.solids_kg_ml
        n = case.event_washes_per_day if ev and case.event_washes_per_day is not None else case.washes_per_day
        ds = flow * kgml / 24.0
        nw = _washes_in_hour(h, int(n))
        FM += ds * case.share_to_filters                     # solids held in the filters until they wash
        wash = nw * case.wash_volume_kl
        wash_m = FM if nw > 0 else 0.0
        FM -= wash_m
        clar_m = ds * (1.0 - case.share_to_filters)
        clar_v = clar_m / (b.clarifier_sludge_pct * 10.0)
        S += wash + clar_v; SM += wash_m + clar_m
        conc = SM / S if S > 0 else 0.0
        fth = min(1.0, b.thickener_capture * conc / (b.thickened_solids_pct * 10.0))
        lims = [S]
        if thick_cap is not None: lims.append(thick_cap)
        if out: lims.append(0.0)
        elif case.return_limit_l_s is not None and fth < 1.0:
            lims.append(case.return_limit_l_s * KL_PER_H_PER_L_S / (1.0 - fth))
        feed = max(0.0, min(lims))
        cap = 1.0 if fth >= 1.0 else b.thickener_capture
        feed_m = feed * conc
        sludge = feed * fth; sup = feed - sludge
        S -= feed; SM -= feed_m
        over = over_m = 0.0
        if case.storage_kl is not None and S > case.storage_kl:
            over = S - case.storage_kl; over_m = over * (SM / S); S -= over; SM -= over_m
        hist.append(S); ret_h.append(sup); feed_h.append(feed); over_h.append(over)
        tot["inflow"] += wash + clar_v; tot["ret"] += sup; tot["sludge"] += sludge; tot["over"] += over
        tot["ds"] += ds; tot["sludge_ds"] += cap * feed_m; tot["ret_ds"] += (1 - cap) * feed_m; tot["over_ds"] += over_m
    d = float(case.days)
    growth = hist[-1] - hist[-25]
    daily_in = tot["inflow"] / d
    first_over = next((i for i, v in enumerate(over_h) if v > 1e-6), None)
    res: Dict[str, Any] = {
        "hours": N, "stored_kl": hist, "return_kl_h": ret_h, "thickener_feed_kl_h": feed_h, "overflow_kl_h": over_h,
        "inflow_kl_d": daily_in, "return_l_s_avg": tot["ret"] / d / KL_PER_D_PER_L_S,
        "return_l_s_peak": max(ret_h) / KL_PER_H_PER_L_S, "thickened_sludge_kl_d": tot["sludge"] / d,
        "sludge_dry_solids_kg_d": tot["sludge_ds"] / d, "dry_solids_kg_d": tot["ds"] / d,
        "overflow_kl": tot["over"], "first_overflow_h": first_over, "peak_stored_kl": max(hist),
        "growth_kl_d": growth, "contained": growth <= b.contained_tolerance * daily_in + 0.5,
        "thickener_rise_m_h_peak": (max(feed_h) / case.thickener_area_m2) if case.thickener_area_m2 else None,
        "water_balance_kl": tot["inflow"] - tot["ret"] - tot["sludge"] - tot["over"] - S,
        "solids_balance_kg": tot["ds"] - tot["sludge_ds"] - tot["ret_ds"] - tot["over_ds"] - SM - FM,
    }
    if case.lagoon_volume_kl > 0:
        kept = res["thickened_sludge_kl_d"] * (1.0 - case.lagoon_decant_share)
        res["lagoon"] = {"in_kl_d": res["thickened_sludge_kl_d"], "kept_kl_d": kept,
                         "days_to_fill": case.lagoon_volume_kl / kept if kept > 1e-9 else None}
    return res


def size_for_zero_discharge(case: ResidualsCase, basis: Optional[ResidualsBasis] = None) -> Dict[str, Any]:
    """Storage, return flow and thickener area for no overflow. Storage is left unlimited for the run."""
    from dataclasses import replace
    b = basis or ResidualsBasis()
    run = simulate_residuals(replace(case, storage_kl=None), b)
    need_n = steady_requirement(case, b)
    need_e = steady_requirement(case, b, event=True) if case.event_hours > 0 else None
    notes: List[str] = []
    if case.return_limit_l_s is not None and need_n["return_l_s"] > case.return_limit_l_s + 1e-9:
        notes.append("The return limit is below what normal conditions need, so the stored volume rises every day.")
    if case.thickener_area_m2 and need_n["thickener_area_m2"] > case.thickener_area_m2 + 1e-9:
        notes.append("The thickener area is below what normal conditions need at the rise rate adopted.")
    if not run["contained"]:
        notes.append("Not contained: no tank size holds this. Raise the return flow or thickener area, or reduce the wash water.")
    return {"contained": run["contained"], "storage_needed_kl": run["peak_stored_kl"] if run["contained"] else None,
            "growth_kl_d": run["growth_kl_d"], "normal": need_n, "event": need_e, "run": run, "notes": notes}
