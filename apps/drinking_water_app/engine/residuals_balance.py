"""
AquaPoint residuals balance: wash water and sludge, hour by hour.

The residuals system is selected to match the main process (select_residuals_system):

  - Filter wash water and clarifier sludge are kept apart. Wash water goes to a recovery tank and
    its own lamella; the lamella overflow is returned and the lamella sludge goes to the thickeners.
  - Clarifier or flotation sludge drawn off above the direct dewatering concentration goes
    straight to the sludge tank. Thinner sludge goes to the gravity thickeners first.
  - The sludge tank feeds the dewatering plant, centrifuges unless another route is chosen.
    Centrate goes back to the wash water tank and through the lamella again.
  - Lamella overflow and thickener supernatant meet in one supernatant return tank and leave as
    one return stream, capped at a share of the raw water flow.

The model carries water and dry solids. Two uses:

  1. Check an existing system: with the storage entered, does anything overflow.
  2. Size a system with no discharge: storage is left unlimited and the largest volume held in
     each tank is the storage needed. A case whose stored volume keeps rising cannot be contained
     at any tank size: the return cap, the thickeners or the dewatering plant are too small.

The planning values are in ResidualsBasis and are listed in the values register.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional

KL_PER_D_PER_L_S = 86.4          # 1 L/s for a day, in kL
KL_PER_H_PER_L_S = 3.6           # 1 L/s for an hour, in kL
DEWATERING = ("centrifuge", "none")


@dataclass
class ResidualsBasis:
    return_cap_share: float = 0.10             # the one return stream is capped at this share of the raw water flow
    direct_dewatering_min_pct: float = 2.0     # sludge drawn off above this can go straight to the sludge tank
    direct_to_sludge_tank: tuple = ("daf", "densadeg")   # the only clarifiers whose sludge does; all others are thickened
    # sludge as drawn off, % dry solids, by clarifier
    clarifier_sludge_pct_by_type: Dict[str, float] = field(default_factory=lambda: {
        "sedimentation": 0.5,      # hopper or scraper draw-off
        "daf": 3.0,                # float removed by mechanical scraper (2 to 5); flooded removal gives about 0.5
        "daff": 0.5,               # float flooded off over the filter
        "densadeg": 3.0,           # thickened in the unit
        "actiflo": 0.1,            # hydrocyclone overflow
        "actiflo_carb": 0.1})
    clarifier_sludge_pct: float = 0.5          # where the clarifier is not listed above
    lamella_sludge_share: float = 0.05         # share of the wash water leaving the wash water lamella as sludge
    lamella_capture: float = 0.90              # share of the wash water solids leaving in that sludge
    thickener_capture: float = 0.95            # share of feed solids leaving in the thickened sludge
    thickened_solids_pct: float = 2.0          # thickened sludge, % dry solids
    thickener_rise_m_h: float = 1.0            # upflow rate the thickener area is checked and sized at
    centrifuge_capture: float = 0.95           # share of feed solids leaving in the cake
    cake_solids_pct: float = 20.0              # centrifuge cake, % dry solids
    contained_tolerance: float = 0.005         # stored volume may rise by this share of a day's inflow and still count as steady
    longest_filter_run_h: float = 72.0         # a filter is washed at least this often, however little it has collected


@dataclass
class ResidualsCase:
    flow_ml_d: float                           # raw water treated
    solids_kg_ml: float                        # dry solids produced per ML treated
    washes_per_day: int
    wash_volume_kl: float                      # one wash, with any drain down or filter to waste
    share_to_filters: float = 1.0              # share of the solids reaching the filters (1 with no clarifier)
    clarifier: Optional[str] = None            # sets the clarifier sludge concentration from the register
    clarifier_sludge_pct: Optional[float] = None   # overrides it
    wash_water_lamella: bool = True            # wash water settled in its own lamella, apart from the clarifier sludge
    dewatering: str = "centrifuge"             # or "none": liquid sludge leaves the sludge tank (lagoons, tanker)
    return_cap_share: Optional[float] = -1.0   # -1: the register value; None: no cap; else a share of raw water
    return_limit_l_s: Optional[float] = None   # a fixed limit as well, where the return pumps or main set one
    thickener_area_m2: Optional[float] = None  # None: thickeners do not limit
    centrifuge_kl_h: Optional[float] = None    # None: dewatering does not limit
    storage_kl: Optional[float] = None         # total of the three tanks; None: unlimited (sizing)
    days: int = 28
    event_start_h: int = 72
    event_hours: int = 0
    event_flow_ml_d: Optional[float] = None
    event_solids_kg_ml: Optional[float] = None
    event_washes_per_day: Optional[int] = None
    outage_start_h: int = 240                  # hours in which nothing can be returned
    outage_hours: int = 0
    reservoir_return: bool = False             # where available: supernatant the inlet cannot take, or that is off
                                               # specification, is pumped back to the raw water reservoir
    reservoir_limit_l_s: Optional[float] = None    # the reservoir return pumps or main; None: does not limit (sizing)
    lagoon_volume_kl: float = 0.0              # with dewatering "none"
    lagoon_decant_share: float = 0.0           # share of the sludge volume leaving the lagoons as decant and evaporation


def _washes_in_hour(h: int, n: int) -> int:
    """Spread n washes over the day's 24 hours, whole washes only."""
    a = math.ceil(round((h + 1) * n / 24.0, 6)); b = math.ceil(round(h * n / 24.0, 6))
    return a - b


def _cap_share(case: ResidualsCase, b: ResidualsBasis) -> Optional[float]:
    return b.return_cap_share if case.return_cap_share == -1.0 else case.return_cap_share


def _allowance_kl_h(case: ResidualsCase, b: ResidualsBasis, flow_ml_d: float) -> Optional[float]:
    """The return allowed in an hour: the cap on the share of raw water, and any fixed limit."""
    lims = []
    share = _cap_share(case, b)
    if share is not None: lims.append(share * flow_ml_d * 1000.0 / 24.0)
    if case.return_limit_l_s is not None: lims.append(case.return_limit_l_s * KL_PER_H_PER_L_S)
    return min(lims) if lims else None


def _reservoir_kl_h(case: ResidualsCase) -> Optional[float]:
    """What the reservoir route can take in an hour: 0 without one, None where it does not limit."""
    if not case.reservoir_return: return 0.0
    return None if case.reservoir_limit_l_s is None else case.reservoir_limit_l_s * KL_PER_H_PER_L_S


def clarifier_sludge(case: ResidualsCase, b: ResidualsBasis) -> Dict[str, Any]:
    """Concentration of the clarifier sludge, and whether it is thick enough to go straight to the sludge tank."""
    pct = case.clarifier_sludge_pct if case.clarifier_sludge_pct else b.clarifier_sludge_pct_by_type.get(
        case.clarifier or "", b.clarifier_sludge_pct)
    return {"pct": pct, "direct": case.clarifier in b.direct_to_sludge_tank and pct > b.direct_dewatering_min_pct + 1e-9}


def select_residuals_system(case: ResidualsCase, basis: Optional[ResidualsBasis] = None) -> Dict[str, Any]:
    """The residuals system that matches the main process."""
    b = basis or ResidualsBasis()
    cs = clarifier_sludge(case, b)
    has_clar = case.share_to_filters < 1.0 - 1e-9
    name = str(case.clarifier or "clarifier").replace("_", " ")
    wash = (["wash water recovery tank", "wash water lamella"] if case.wash_water_lamella else ["wash water recovery tank"])
    if not has_clar:
        sludge, why = [], "Direct filtration: there is no clarifier sludge, and all the solids leave in the wash water."
    elif cs["direct"]:
        sludge = ["sludge tank"]
        why = (f"The {name} sludge is drawn off at {cs['pct']:g}% solids, above {b.direct_dewatering_min_pct:g}%, "
               "so it goes straight to the sludge tank without thickening.")
    else:
        sludge = ["gravity thickener", "sludge tank"]
        why = (f"The {name} sludge is drawn off at {cs['pct']:g}% solids and is thickened before the sludge tank: only "
               + " and ".join(k.replace("daf", "DAF").replace("densadeg", "Densadeg") for k in b.direct_to_sludge_tank)
               + f" sludge above {b.direct_dewatering_min_pct:g}% goes straight to it.")
    thick = "gravity thickener" if (case.wash_water_lamella or not has_clar or not cs["direct"]) else None
    dew = ["sludge tank", "centrifuges"] if case.dewatering == "centrifuge" else ["sludge tank", "liquid sludge off site or to lagoons"]
    returns = (["wash water lamella overflow"] if case.wash_water_lamella else []) + (["thickener supernatant"] if thick else [])
    centrate_to = None if case.dewatering != "centrifuge" else ("wash water recovery tank" if case.wash_water_lamella else "gravity thickener")
    share = _cap_share(case, b)
    text = ("Wash water: " + " to ".join(wash) + (", lamella sludge to the gravity thickener. " if case.wash_water_lamella
                                                   else " to the gravity thickener. ")
            + why + " Dewatering: " + " to ".join(dew) + (f", centrate to the {centrate_to}" if centrate_to else "")
            + ". One supernatant return tank and one return stream (" + " and ".join(returns) + ")" + (f", capped at {share:.0%} of raw water." if share is not None else ", not capped.")
            + (" Supernatant above the cap, or off specification, is pumped back to the raw water reservoir: nothing leaves the site as liquid."
               if case.reservoir_return else ""))
    return {"wash_water_train": wash, "clarifier_sludge_train": sludge, "thickener": bool(thick), "dewatering_train": dew,
            "return_streams": returns, "centrate_to": centrate_to, "return_cap_share": share, "clarifier_sludge_pct": cs["pct"] if has_clar else None,
            "clarifier_sludge_direct": bool(has_clar and cs["direct"]), "reservoir_return": bool(case.reservoir_return), "description": text}


def steady_requirement(case: ResidualsCase, basis: Optional[ResidualsBasis] = None, event: bool = False) -> Dict[str, Any]:
    """Daily balance with nothing held back: what each unit takes and what has to be returned."""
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
    direct_vol, direct_ds = (clar_vol, clar_ds) if cs["direct"] else (0.0, 0.0)
    centrate = centrate_ds = 0.0
    for _ in range(200):                                     # centrate goes round again: solve the recycle
        w_in, w_ds = wash + centrate, wash_ds + centrate_ds
        if case.wash_water_lamella:
            lam_ret = w_in * (1 - b.lamella_sludge_share)
            feed, feed_ds = w_in * b.lamella_sludge_share, w_ds * b.lamella_capture
        else:
            lam_ret = 0.0
            feed, feed_ds = w_in, w_ds
        feed += clar_vol - direct_vol; feed_ds += clar_ds - direct_ds
        feed_conc = feed_ds / feed if feed > 0 else 0.0                   # kg/kL
        thick_share = min(1.0, b.thickener_capture * feed_conc / (b.thickened_solids_pct * 10.0))
        thickened = feed * thick_share
        thickened_ds = feed_ds * (1.0 if thick_share >= 1.0 else b.thickener_capture)
        tank_in, tank_ds = thickened + direct_vol, thickened_ds + direct_ds
        if case.dewatering == "centrifuge":
            cake_ds = b.centrifuge_capture * tank_ds
            cake_vol = min(tank_in, cake_ds / (b.cake_solids_pct * 10.0))
            new_c, new_cds = tank_in - cake_vol, tank_ds - cake_ds
        else:
            cake_ds, cake_vol, new_c, new_cds = tank_ds, tank_in, 0.0, 0.0
        done = abs(new_c - centrate) + abs(new_cds - centrate_ds) < 1e-9 * (1.0 + wash + clar_vol)
        centrate, centrate_ds = new_c, new_cds
        if done: break
    ret = lam_ret + (feed - thickened)
    inflow = wash + clar_vol
    share = _cap_share(case, b)
    cap_kl_d = share * flow * 1000.0 if share is not None else None
    ret_share = ret / (flow * 1000.0) if flow > 0 else None
    allow_h = _allowance_kl_h(case, b, flow)
    to_inlet = ret if allow_h is None else min(ret, allow_h * 24.0)
    res_h = _reservoir_kl_h(case)
    to_res = (ret - to_inlet) if res_h is None else min(ret - to_inlet, res_h * 24.0)
    return {
        "return_to_inlet_kl_d": to_inlet, "return_to_inlet_l_s": to_inlet / KL_PER_D_PER_L_S,
        "return_to_reservoir_kl_d": to_res, "return_to_reservoir_l_s": to_res / KL_PER_D_PER_L_S,
        "return_not_placed_kl_d": max(0.0, ret - to_inlet - to_res),
        "dry_solids_kg_d": ds, "wash_water_kl_d": wash, "clarifier_sludge_kl_d": clar_vol, "inflow_kl_d": inflow,
        "clarifier_sludge_pct": cs["pct"], "clarifier_sludge_direct": cs["direct"] and clar_vol > 0,
        "sludge_direct_kl_d": direct_vol, "lamella_feed_kl_d": wash if case.wash_water_lamella else 0.0,
        "lamella_feed_with_centrate_kl_d": w_in if case.wash_water_lamella else 0.0, "lamella_return_kl_d": lam_ret, "thickener_feed_kl_d": feed, "thickener_feed_dry_solids_kg_d": feed_ds, "thickener_supernatant_kl_d": feed - thickened,
        "thickened_sludge_kl_d": thickened, "sludge_tank_feed_kl_d": tank_in,
        "sludge_tank_feed_pct": (tank_ds / tank_in / 10.0) if tank_in > 0 else None,
        "centrate_kl_d": centrate, "cake_dry_solids_kg_d": cake_ds if case.dewatering == "centrifuge" else None,
        "cake_wet_t_d": cake_ds / (b.cake_solids_pct * 10.0) if case.dewatering == "centrifuge" else None,
        "sludge_out_kl_d": cake_vol,
        "return_kl_d": ret, "return_l_s": ret / KL_PER_D_PER_L_S, "return_share_of_flow": ret_share,
        "return_cap_kl_d": cap_kl_d, "return_cap_l_s": cap_kl_d / KL_PER_D_PER_L_S if cap_kl_d is not None else None,
        "return_over_cap": bool(cap_kl_d is not None and ret > cap_kl_d + 1e-6),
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
    taken = cap.get("backwashes_taken_per_day")
    if taken is not None:                                        # one schedule: the washes the filter check takes
        washes = int(round(float(taken)))
        if cap.get("scheduled_run_h") is not None and (cap.get("run_h") is None or cap["scheduled_run_h"] < cap["run_h"]):
            notes.append(f"Runs are ended at {cap['scheduled_run_h']:g} hours, so {washes} washes a day are taken "
                         f"for the {n_filters} filters: the same schedule as the filter check.")
        if needed is not None and float(needed) > float(taken) + 1e-6:
            notes.append(f"The filters need {float(needed):,.0f} washes a day but the wash system can do {float(taken):,.0f}: "
                         "the balance is at the wash system's capacity, and the plant cannot hold its output.")
    else:                                                        # a capacity result without a schedule
        floor = int(math.ceil(n_filters * 24.0 / b.longest_filter_run_h))
        washes = max(floor, int(math.ceil(min(float(needed or 0), capacity) if capacity > 0 else float(needed or 0))))
        if needed is not None and capacity > 0 and float(needed) > capacity + 1e-6:
            notes.append(f"The filters need {float(needed):,.0f} washes a day but the wash system can do {capacity:,.0f}: "
                         "the balance is at the wash system's capacity, and the plant cannot hold its output.")
    short = float(cap.get("wash_shortfall_ML_d") or 0.0)
    gross = cap.get("gross_filtered_ML_d")
    notes.append(f"Solids, sludge, cake and return are design loads at the {flow:,.1f} ML/d required"
                 + (f"; the filters pass {float(gross):,.2f} ML/d on the day's schedule." if gross is not None and float(gross) < flow - 0.005 else "."))
    if short > 0:
        notes.append(f"This duty is not feasible: washing needs {short:,.2f} ML/d more than the filters pass. "
                     "The return and cake shown are what the requested duty would produce, not what the plant can achieve.")
    wash_kl = float(cap.get("backwash_volume_m3") or 0.0)
    if wash_kl <= 0:
        notes.append("No wash volume is given for the filters: enter it.")
    case = ResidualsCase(flow_ml_d=flow, solids_kg_ml=float(cap.get("solids_total_mg_l") or 0.0),      # mg/L is kg/ML
                         washes_per_day=washes, wash_volume_kl=wash_kl,
                         reservoir_return=bool((inputs or {}).get("residuals_reservoir_return", False)),
                         share_to_filters=float(cap.get("share_to_filters") or 1.0), clarifier=cap.get("clarifier"))
    src = (f"{flow:,.1f} ML/d required; {case.solids_kg_ml:.1f} mg/L of solids produced, "
           f"{case.share_to_filters:.0%} reaching the filters"
           + (f" after {str(cap['clarifier']).replace('_', ' ')}" if cap.get("clarifier") else " (direct filtration)")
           + f"; {washes} wash{'' if washes == 1 else 'es'} a day of {wash_kl:,.0f} kL; filters {(cap.get('filters') or {}).get('source', '')}.")
    return {"case": case, "source": src, "notes": notes, "duty_feasible": short <= 0}


def residuals_from_analysis(inputs: Dict[str, Any], results: Dict[str, Any],
                            basis: Optional[ResidualsBasis] = None) -> Optional[Dict[str, Any]]:
    """The residuals system for the train analysed, and its daily balance."""
    b = basis or ResidualsBasis()
    link = case_from_analysis(inputs, results, b)
    if link is None:
        return None
    c = link["case"]
    need = steady_requirement(c, b)
    system = select_residuals_system(c, b)
    share = need["return_share_of_flow"] or 0.0
    over = need["return_over_cap"]
    cap_share = _cap_share(c, b)
    summary = (f"Residuals: {system['description']} Daily balance: {need['wash_water_kl_d'] / 1000.0:,.2f} ML/d of wash water"
               + (f" and {need['clarifier_sludge_kl_d']:,.0f} kL/d of clarifier sludge" if need["clarifier_sludge_kl_d"] > 0 else "")
               + f"; {need['thickener_area_m2']:,.0f} m² of thickener at {b.thickener_rise_m_h:g} m/h; "
               f"{need['sludge_tank_feed_kl_d']:,.0f} kL/d to the sludge tank; "
               + (f"{need['cake_wet_t_d']:,.1f} t/d of cake at {b.cake_solids_pct:g}% solids; " if need["cake_wet_t_d"] is not None else "")
               + f"return {need['return_l_s']:,.0f} L/s, "
               + (f"{share:.2%}" if cap_share is not None and abs(share - cap_share) < 0.005 else f"{share:.1%}") + " of raw water.")
    if over and c.reservoir_return:
        summary += (f" The return is above the {b.return_cap_share:.0%} cap: {need['return_to_reservoir_l_s']:,.0f} L/s "
                    "goes back to the raw water reservoir.")
    elif over:
        summary += (f" The return is above the {b.return_cap_share:.0%} cap: the wash water has to come down, "
                    "or the plant cannot return all of it.")
    elif c.reservoir_return:
        summary += " Off-specification supernatant goes back to the raw water reservoir."
    return {"case": {k: getattr(c, k) for k in ("flow_ml_d", "solids_kg_ml", "washes_per_day", "wash_volume_kl", "share_to_filters", "clarifier")},
            "source": link["source"], "notes": link["notes"], "requirement": need, "system": system,
            "return_high": over and not c.reservoir_return,
            "loads_basis": "design loads at the flow required", "duty_feasible": link.get("duty_feasible", True), "summary": summary}


def simulate_residuals(case: ResidualsCase, basis: Optional[ResidualsBasis] = None) -> Dict[str, Any]:
    """Hourly water and dry solids balance over the run."""
    b = basis or ResidualsBasis()
    if case.days < 2: raise ValueError("the run must be at least 2 days")
    if not (0.0 <= case.share_to_filters <= 1.0): raise ValueError("share of solids to the filters must be between 0 and 1")
    if case.wash_volume_kl < 0 or case.washes_per_day < 0: raise ValueError("washes and wash volume cannot be negative")
    if case.dewatering not in DEWATERING: raise ValueError("dewatering must be one of " + ", ".join(DEWATERING))
    N = 24 * case.days
    cs = clarifier_sludge(case, b)
    lam, cent = case.wash_water_lamella, case.dewatering == "centrifuge"
    uf, lc = b.lamella_sludge_share, b.lamella_capture
    # wash water tank (lamella feed), thickener feed, sludge tank, solids held in the filters
    W = WM = S = SM = T = TM = FM = 0.0
    hist: List[float] = []; ret_h: List[float] = []; feed_h: List[float] = []; over_h: List[float] = []
    pk = dict(wash=0.0, thick=0.0, tank=0.0)
    tot = dict(inflow=0.0, ret=0.0, out=0.0, over=0.0, ds=0.0, out_ds=0.0, ret_ds=0.0, over_ds=0.0, raw=0.0)
    thick_cap = (case.thickener_area_m2 * b.thickener_rise_m_h) if case.thickener_area_m2 else None
    over_cap_h = 0
    res_h: List[float] = []; tot["res"] = 0.0; res_hours = 0
    steady = {False: steady_requirement(case, b), True: steady_requirement(case, b, event=True)}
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
        inlet = 0.0 if out else _allowance_kl_h(case, b, flow)    # None: no limit
        # The reservoir pumps run at a steady rate and the tanks even out the washes: the day's return when the inlet
        # route is out or off specification, otherwise only what the inlet cannot take over the day.
        sd = steady[ev]
        res_cap = (sd["return_kl_d"] if out else max(0.0, sd["return_kl_d"] - sd["return_to_inlet_kl_d"])) / 24.0 if case.reservoir_return else 0.0
        if case.reservoir_limit_l_s is not None: res_cap = min(res_cap, case.reservoir_limit_l_s * KL_PER_H_PER_L_S)
        allow = None if inlet is None else inlet + res_cap
        left = allow
        take = lambda want, share_returned: want if left is None or share_returned <= 0 else min(want, left / share_returned)
        # 1. dewatering first, so the sludge tank is drawn down before more is made
        cf = centrate = cake_v = cake_m = cen_m = 0.0
        if T > 0:
            conc_t = TM / T
            if cent:
                cake_frac = min(1.0, b.centrifuge_capture * conc_t / (b.cake_solids_pct * 10.0))
                cf = min(T, case.centrifuge_kl_h) if case.centrifuge_kl_h is not None else T
                cake_v = cf * cake_frac; centrate = cf - cake_v
                cake_m = (1.0 if cake_frac >= 1.0 else b.centrifuge_capture) * cf * conc_t; cen_m = cf * conc_t - cake_m
            else:
                cf = T; cake_v, cake_m = cf, cf * conc_t
            T -= cf; TM -= cf * conc_t
            if lam: W += centrate; WM += cen_m               # centrate back to the wash water tank, through the lamella again
            else: S += centrate; SM += cen_m
        # 2. the two streams arrive, each in its own tank
        if cs["direct"]: T += clar_v; TM += clar_m           # thick enough as drawn: straight to the sludge tank
        else: S += clar_v; SM += clar_m
        if lam: W += wash; WM += wash_m
        else: S += wash; SM += wash_m
        # 3. wash water lamella: overflow returned, sludge to the thickener feed
        lam_ret = lam_ret_m = 0.0
        if lam and W > 0:
            la = max(0.0, take(W, 1.0 - uf)); cw = WM / W
            W -= la; WM -= la * cw
            S += uf * la; SM += lc * la * cw
            lam_ret, lam_ret_m = (1 - uf) * la, (1 - lc) * la * cw
            if left is not None: left = max(0.0, left - lam_ret)
        # 4. thickeners
        conc = SM / S if S > 0 else 0.0
        fth = min(1.0, b.thickener_capture * conc / (b.thickened_solids_pct * 10.0))
        feed = S if thick_cap is None else min(S, thick_cap)
        feed = max(0.0, take(feed, 1.0 - fth))
        capt = 1.0 if fth >= 1.0 else b.thickener_capture
        feed_m = feed * conc
        thickened = feed * fth; sup = feed - thickened; sup_m = (1 - capt) * feed_m
        S -= feed; SM -= feed_m
        T += thickened; TM += capt * feed_m
        over = over_m = 0.0
        held = W + S + T
        if case.storage_kl is not None and held > case.storage_kl:
            over = held - case.storage_kl; f = over / held
            over_m = f * (WM + SM + TM); W *= 1 - f; WM *= 1 - f; S *= 1 - f; SM *= 1 - f; T *= 1 - f; TM *= 1 - f
        ret = lam_ret + sup
        if allow is not None and ret > allow + 1e-6: over_cap_h += 1
        to_res = 0.0 if inlet is None else max(0.0, ret - inlet)
        res_h.append(to_res); tot["res"] += to_res; res_hours += 1 if to_res > 1e-6 else 0
        pk["wash"] = max(pk["wash"], W); pk["thick"] = max(pk["thick"], S); pk["tank"] = max(pk["tank"], T)
        hist.append(W + S + T); ret_h.append(ret); feed_h.append(feed); over_h.append(over)
        tot["inflow"] += wash + clar_v; tot["ret"] += ret; tot["out"] += cake_v; tot["over"] += over
        tot["ds"] += ds; tot["out_ds"] += cake_m; tot["ret_ds"] += lam_ret_m + sup_m; tot["over_ds"] += over_m
        tot["raw"] += flow * 1000.0 / 24.0
    d = float(case.days)
    growth = hist[-1] - hist[-25]
    daily_in = tot["inflow"] / d
    first_over = next((i for i, v in enumerate(over_h) if v > 1e-6), None)
    res: Dict[str, Any] = {
        "hours": N, "stored_kl": hist, "return_kl_h": ret_h, "thickener_feed_kl_h": feed_h, "overflow_kl_h": over_h,
        "inflow_kl_d": daily_in, "return_l_s_avg": tot["ret"] / d / KL_PER_D_PER_L_S,
        "return_l_s_peak": max(ret_h) / KL_PER_H_PER_L_S, "return_share_avg": tot["ret"] / tot["raw"] if tot["raw"] > 0 else None,
        "hours_over_return_cap": over_cap_h,
        "reservoir_kl_h": res_h, "reservoir_kl": tot["res"], "reservoir_l_s_avg": tot["res"] / d / KL_PER_D_PER_L_S,
        "reservoir_l_s_peak": max(res_h) / KL_PER_H_PER_L_S, "reservoir_hours": res_hours,
        "reservoir_share_of_return": tot["res"] / tot["ret"] if tot["ret"] > 0 else 0.0,
        "sludge_out_kl_d": tot["out"] / d, "sludge_dry_solids_kg_d": tot["out_ds"] / d,
        "cake_wet_t_d": (tot["out_ds"] / d) / (b.cake_solids_pct * 10.0) if cent else None,
        "dry_solids_kg_d": tot["ds"] / d,
        "overflow_kl": tot["over"], "first_overflow_h": first_over, "peak_stored_kl": max(hist),
        "peak_wash_water_tank_kl": pk["wash"], "peak_thickener_feed_kl": pk["thick"], "peak_sludge_tank_kl": pk["tank"],
        "growth_kl_d": growth, "contained": growth <= b.contained_tolerance * daily_in + 0.5,
        "thickener_rise_m_h_peak": (max(feed_h) / case.thickener_area_m2) if case.thickener_area_m2 else None,
        "water_balance_kl": tot["inflow"] - tot["ret"] - tot["out"] - tot["over"] - W - S - T,
        "solids_balance_kg": tot["ds"] - tot["out_ds"] - tot["ret_ds"] - tot["over_ds"] - WM - SM - TM - FM,
    }
    if case.lagoon_volume_kl > 0 and not cent:
        kept = res["sludge_out_kl_d"] * (1.0 - case.lagoon_decant_share)
        res["lagoon"] = {"in_kl_d": res["sludge_out_kl_d"], "kept_kl_d": kept,
                         "days_to_fill": case.lagoon_volume_kl / kept if kept > 1e-9 else None}
    return res


def size_for_zero_discharge(case: ResidualsCase, basis: Optional[ResidualsBasis] = None) -> Dict[str, Any]:
    """Storage, return flow and thickener area for no overflow. Storage is left unlimited for the run."""
    b = basis or ResidualsBasis()
    run = simulate_residuals(replace(case, storage_kl=None), b)
    need_n = steady_requirement(case, b)
    need_e = steady_requirement(case, b, event=True) if case.event_hours > 0 else None
    notes: List[str] = []
    allow = _allowance_kl_h(case, b, case.flow_ml_d)
    if need_n["return_not_placed_kl_d"] > 1e-6:
        notes.append("The return allowed is below what normal conditions need, so the stored volume rises every day.")
    elif need_n["return_to_reservoir_kl_d"] > 1e-6:
        notes.append(f"The inlet cannot take all the return in normal conditions: {need_n['return_to_reservoir_l_s']:,.1f} L/s "
                     "goes to the reservoir every day. The reservoir return is then a duty route, not a standby one.")
    if case.reservoir_return and run["reservoir_kl"] > 1e-6:
        notes.append(f"Reservoir return in this run: {run['reservoir_kl']:,.0f} kL over {run['reservoir_hours']} hours, "
                     f"peak {run['reservoir_l_s_peak']:,.1f} L/s. Size the pumps and main for the peak.")
    if case.thickener_area_m2 and need_n["thickener_area_m2"] > case.thickener_area_m2 + 1e-9:
        notes.append("The thickener area is below what normal conditions need at the rise rate adopted.")
    if not run["contained"]:
        notes.append("Not contained: no tank size holds this. Reduce the wash water, or raise whichever of the return cap, "
                     "thickener area or dewatering rate is short.")
    ok = run["contained"]
    return {"contained": ok, "storage_needed_kl": run["peak_stored_kl"] if ok else None,
            "wash_water_tank_kl": run["peak_wash_water_tank_kl"] if ok else None,
            "thickener_feed_tank_kl": run["peak_thickener_feed_kl"] if ok else None,
            "sludge_tank_kl": run["peak_sludge_tank_kl"] if ok else None,
            "growth_kl_d": run["growth_kl_d"], "normal": need_n, "event": need_e, "run": run, "notes": notes,
            "system": select_residuals_system(case, b)}
