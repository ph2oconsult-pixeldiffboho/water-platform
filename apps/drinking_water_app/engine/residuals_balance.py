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
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

KL_PER_D_PER_L_S = 86.4          # 1 L/s for a day, in kL
KL_PER_H_PER_L_S = 3.6           # 1 L/s for an hour, in kL


@dataclass
class ResidualsBasis:
    thickener_capture: float = 0.95            # share of feed solids leaving in the thickened sludge
    thickened_solids_pct: float = 2.0          # thickened sludge, % dry solids
    clarifier_sludge_pct: float = 0.5          # clarifier sludge as drawn off where the clarifier is not listed below, % dry solids
    # sludge as drawn off, % dry solids, by clarifier. Sludge at or above the thickened concentration does not go to the thickeners.
    clarifier_sludge_pct_by_type: Dict[str, float] = field(default_factory=lambda: {
        "sedimentation": 0.5,      # hopper or scraper draw-off
        "daf": 2.0,                # float removed by mechanical scraper; flooded (hydraulic) removal gives about 0.5
        "daff": 0.5,               # float flooded off over the filter
        "densadeg": 3.0,           # thickened in the unit
        "actiflo": 0.1,            # hydrocyclone overflow
        "actiflo_carb": 0.1})
    lamella_sludge_share: float = 0.05         # share of the wash water leaving a wash water lamella as sludge
    lamella_capture: float = 0.90              # share of the wash water solids leaving in that sludge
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
    clarifier: Optional[str] = None            # sets the clarifier sludge concentration from the register
    clarifier_sludge_pct: Optional[float] = None   # overrides it
    wash_water_lamella: bool = False           # wash water settled in its own lamella: overflow returned, sludge to the thickeners
    lagoon_volume_kl: float = 0.0
    lagoon_decant_share: float = 0.0           # share of the sludge volume leaving the lagoons as decant and evaporation


def _washes_in_hour(h: int, n: int) -> int:
    """Spread n washes over the day's 24 hours, whole washes only."""
    a = math.ceil(round((h + 1) * n / 24.0, 6)); b = math.ceil(round(h * n / 24.0, 6))
    return a - b


def clarifier_sludge(case: ResidualsCase, b: ResidualsBasis) -> Dict[str, Any]:
    """Concentration of the clarifier sludge, and whether it is thick enough to miss the thickeners."""
    pct = case.clarifier_sludge_pct if case.clarifier_sludge_pct else b.clarifier_sludge_pct_by_type.get(
        case.clarifier or "", b.clarifier_sludge_pct)
    return {"pct": pct, "bypasses_thickener": pct >= b.thickened_solids_pct - 1e-9}


def steady_requirement(case: ResidualsCase, basis: Optional[ResidualsBasis] = None, event: bool = False) -> Dict[str, Any]:
    """Daily balance with nothing held back: what has to be returned and thickened for no discharge."""
    b = basis or ResidualsBasis()
    flow = case.event_flow_ml_d if event and case.event_flow_ml_d is not None else case.flow_ml_d
    kgml = case.event_solids_kg_ml if event and case.event_solids_kg_ml is not None else case.solids_kg_ml
    n = case.event_washes_per_day if event and case.event_washes_per_day is not None else case.washes_per_day
    ds = flow * kgml
    wash = n * case.wash_volume_kl
    wash_ds = ds * case.share_to_filters
    cs = clarifier_sludge(case, b)
    clar_ds = ds * (1.0 - case.share_to_filters)
    clar_vol = clar_ds / (cs["pct"] * 10.0)
    direct_vol, direct_ds = (clar_vol, clar_ds) if cs["bypasses_thickener"] else (0.0, 0.0)
    if case.wash_water_lamella:
        lam_ret, lam_ret_ds = wash * (1 - b.lamella_sludge_share), wash_ds * (1 - b.lamella_capture)
        feed, feed_ds = wash * b.lamella_sludge_share, wash_ds * b.lamella_capture
    else:
        lam_ret = lam_ret_ds = 0.0
        feed, feed_ds = wash, wash_ds
    feed += clar_vol - direct_vol; feed_ds += clar_ds - direct_ds
    feed_conc = feed_ds / feed if feed > 0 else 0.0                       # kg/kL
    thick_share = min(1.0, b.thickener_capture * feed_conc / (b.thickened_solids_pct * 10.0))
    thickened = feed * thick_share
    ret = lam_ret + feed - thickened
    inflow = wash + clar_vol
    return {
        "dry_solids_kg_d": ds, "wash_water_kl_d": wash, "clarifier_sludge_kl_d": clar_vol, "inflow_kl_d": inflow,
        "clarifier_sludge_pct": cs["pct"], "clarifier_sludge_bypasses_thickener": cs["bypasses_thickener"] and clar_vol > 0,
        "sludge_direct_kl_d": direct_vol, "lamella_feed_kl_d": wash if case.wash_water_lamella else 0.0,
        "lamella_return_kl_d": lam_ret, "thickener_feed_kl_d": feed,
        "thickened_sludge_kl_d": thickened, "sludge_out_kl_d": thickened + direct_vol,
        "return_kl_d": ret, "return_l_s": ret / KL_PER_D_PER_L_S,
        "return_share_of_flow": ret / (flow * 1000.0) if flow > 0 else None,
        "thickener_area_m2": feed / 24.0 / b.thickener_rise_m_h,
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
                         share_to_filters=float(cap.get("share_to_filters") or 1.0), clarifier=cap.get("clarifier"))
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
    if need["clarifier_sludge_bypasses_thickener"]:
        summary += (f" The {str(c.clarifier or 'clarifier').replace('_', ' ')} sludge is drawn off at {need['clarifier_sludge_pct']:g}% solids "
                    f"and does not need thickening: {need['sludge_direct_kl_d']:,.0f} kL/d goes straight to sludge handling, "
                    "so the thickener is for the wash water only.")
    if high:
        summary += f" The return is above {b.return_high_share:.0%} of raw water."
    return {"case": {k: getattr(c, k) for k in ("flow_ml_d", "solids_kg_ml", "washes_per_day", "wash_volume_kl", "share_to_filters", "clarifier")},
            "source": link["source"], "notes": link["notes"], "requirement": need, "return_high": high, "summary": summary}


def simulate_residuals(case: ResidualsCase, basis: Optional[ResidualsBasis] = None) -> Dict[str, Any]:
    """Hourly water and dry solids balance over the run."""
    b = basis or ResidualsBasis()
    if case.days < 2: raise ValueError("the run must be at least 2 days")
    if not (0.0 <= case.share_to_filters <= 1.0): raise ValueError("share of solids to the filters must be between 0 and 1")
    if case.wash_volume_kl < 0 or case.washes_per_day < 0: raise ValueError("washes and wash volume cannot be negative")
    N = 24 * case.days
    cs = clarifier_sludge(case, b)
    lam = case.wash_water_lamella
    uf, lc = b.lamella_sludge_share, b.lamella_capture
    W = WM = S = SM = FM = 0.0                               # wash water store (lamella feed), sludge store (thickener feed), filters
    hist: List[float] = []; ret_h: List[float] = []; feed_h: List[float] = []; over_h: List[float] = []
    tot = dict(inflow=0.0, ret=0.0, sludge=0.0, direct=0.0, over=0.0, ds=0.0, sludge_ds=0.0, ret_ds=0.0, over_ds=0.0)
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
        clar_v = clar_m / (cs["pct"] * 10.0)
        direct_v = direct_m = 0.0
        if cs["bypasses_thickener"]:                         # thick enough as drawn: straight to sludge handling
            direct_v, direct_m = clar_v, clar_m
        else:
            S += clar_v; SM += clar_m
        if lam: W += wash; WM += wash_m
        else: S += wash; SM += wash_m
        allow = 0.0 if out else (case.return_limit_l_s * KL_PER_H_PER_L_S if case.return_limit_l_s is not None else None)
        # wash water lamella: overflow returned, sludge to the thickener feed
        la = 0.0
        if lam and W > 0:
            la = W if allow is None else min(W, allow / (1.0 - uf))
            cw = WM / W
            W -= la; WM -= la * cw
            S += uf * la; SM += lc * la * cw
            lam_ret, lam_ret_m = (1 - uf) * la, (1 - lc) * la * cw
        else:
            lam_ret = lam_ret_m = 0.0
        conc = SM / S if S > 0 else 0.0
        fth = min(1.0, b.thickener_capture * conc / (b.thickened_solids_pct * 10.0))
        lims = [S]
        if thick_cap is not None: lims.append(thick_cap)
        if out: lims.append(0.0)
        elif allow is not None and fth < 1.0:
            lims.append(max(0.0, allow - lam_ret) / (1.0 - fth))
        feed = max(0.0, min(lims))
        cap = 1.0 if fth >= 1.0 else b.thickener_capture
        feed_m = feed * conc
        sludge = feed * fth; sup = feed - sludge
        S -= feed; SM -= feed_m
        over = over_m = 0.0
        if case.storage_kl is not None and W + S > case.storage_kl:
            over = W + S - case.storage_kl; f = over / (W + S)
            over_m = f * (WM + SM); W *= 1 - f; WM *= 1 - f; S *= 1 - f; SM *= 1 - f
        hist.append(W + S); ret_h.append(sup + lam_ret); feed_h.append(feed); over_h.append(over)
        tot["inflow"] += wash + clar_v; tot["ret"] += sup + lam_ret; tot["sludge"] += sludge; tot["direct"] += direct_v
        tot["over"] += over; tot["ds"] += ds; tot["sludge_ds"] += cap * feed_m + direct_m
        tot["ret_ds"] += (1 - cap) * feed_m + lam_ret_m; tot["over_ds"] += over_m
    d = float(case.days)
    growth = hist[-1] - hist[-25]
    daily_in = tot["inflow"] / d
    first_over = next((i for i, v in enumerate(over_h) if v > 1e-6), None)
    res: Dict[str, Any] = {
        "hours": N, "stored_kl": hist, "return_kl_h": ret_h, "thickener_feed_kl_h": feed_h, "overflow_kl_h": over_h,
        "inflow_kl_d": daily_in, "return_l_s_avg": tot["ret"] / d / KL_PER_D_PER_L_S,
        "return_l_s_peak": max(ret_h) / KL_PER_H_PER_L_S, "thickened_sludge_kl_d": tot["sludge"] / d,
        "sludge_direct_kl_d": tot["direct"] / d, "sludge_out_kl_d": (tot["sludge"] + tot["direct"]) / d,
        "sludge_dry_solids_kg_d": tot["sludge_ds"] / d, "dry_solids_kg_d": tot["ds"] / d,
        "overflow_kl": tot["over"], "first_overflow_h": first_over, "peak_stored_kl": max(hist),
        "growth_kl_d": growth, "contained": growth <= b.contained_tolerance * daily_in + 0.5,
        "thickener_rise_m_h_peak": (max(feed_h) / case.thickener_area_m2) if case.thickener_area_m2 else None,
        "water_balance_kl": tot["inflow"] - tot["ret"] - tot["sludge"] - tot["direct"] - tot["over"] - W - S,
        "solids_balance_kg": tot["ds"] - tot["sludge_ds"] - tot["ret_ds"] - tot["over_ds"] - WM - SM - FM,
    }
    if case.lagoon_volume_kl > 0:
        kept = res["sludge_out_kl_d"] * (1.0 - case.lagoon_decant_share)
        res["lagoon"] = {"in_kl_d": res["sludge_out_kl_d"], "kept_kl_d": kept,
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
