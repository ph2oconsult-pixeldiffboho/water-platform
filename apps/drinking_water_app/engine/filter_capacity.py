"""
Filter capacity check: can the filters deliver the flow on this raw water?

The treatment train analysis judges water quality. It does not ask whether the
filters can carry the solids. This module does: it takes the solids that reach
the filters, runs the Filter Comparator's forward run-length model on the filter
bed, and compares the backwashes needed with the backwashes the plant can do.
Where the wash system cannot keep up, plant output is limited by it.

    solids to filters = coagulation solids x share that passes the clarifier
                        (all of it for direct filtration)
    run length        = forward solids model (breakthrough or terminal headloss)
    washes needed     = filters x 24 / (run length + wash time)
    output            = min(washes needed, wash capacity) x volume per run, less washwater

The filters assessed are those the bill of quantities sizes, unless the existing
filters are described (inputs["existing_filters"]).

STATUS. For direct filtration the forward model runs on its pilot-fitted planning set
(deposit density, surface deposit and pore fill fitted to pilot headloss curves and
breakthrough on low-turbidity upland water, colour about 7 to 30 Hazen), with the solids
counted on the loading basis that set was fitted with. After a clarifier the deposit
parameters are illustrative. Neither is a calibration to this plant: use the result to
rank raw water conditions and to see when output becomes limited, and calibrate against
plant run lengths before design.
"""
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .solids import SolidsBasis, coagulation_solids_mg_l

CLARIFIERS = ("sedimentation", "daf", "densadeg", "actiflo", "actiflo_carb", "chemical_softening")
FILTER_KEY = "rapid_gravity_filtration"
DAFF_KEY = "daff"            # flotation over the filter bed: the cell is clarifier and filter


@dataclass
class CapacityBasis:
    # share of the coagulation solids that passes each clarifier to the filters
    clarifier_carryover: Dict[str, float] = field(default_factory=lambda: {
        "sedimentation": 0.10, "daf": 0.08, "daff": 0.08, "densadeg": 0.08, "actiflo": 0.08, "actiflo_carb": 0.05,
        "chemical_softening": 0.10})
    wash_minutes_offline: float = 30.0         # a filter is out of service this long per wash
    filters_per_wash_system: int = 12          # one wash at a time for each 12 filters
    available_head_m: float = 2.0              # head for clogging, where the filters are not described
    anthracite_mm: float = 1.1
    sand_mm: float = 0.55
    temp_c: float = 15.0
    washwater_high_pct: float = 10.0           # washwater above this share of the flow filtered is flagged
    longest_run_h: float = 72.0                # a filter is washed at least this often, however little it has collected
    operating_mode: str = "fixed_rate"         # fixed_rate (the baseline), redistribution, or n_minus_1
    max_continuous_rate_m_h: float = 8.0       # redistribution: highest rate a filter may run at all day (sensitivity value, to be validated)
    max_temporary_rate_m_h: float = 10.0       # redistribution: highest rate while another filter is being washed (sensitivity value, to be validated)

    def notes(self) -> List[str]:
        return [
            "Solids to the filters: all coagulation solids for direct filtration; with a clarifier, "
            + ", ".join(f"{v:.0%} after {k.replace('_', ' ')}" for k, v in self.clarifier_carryover.items()) + ".",
            f"A filter is offline {self.wash_minutes_offline:g} minutes per wash, one wash at a time for each "
            f"{self.filters_per_wash_system} filters.",
            "Run length from the Filter Comparator forward solids model. Direct filtration uses its pilot-fitted "
            "planning set; after a clarifier the deposit parameters are illustrative. Not calibrated to this plant.",
        ]

    # Metal content of the coagulant as dosed, for the loading basis of the direct filtration set.
    metal_fraction: Dict[str, float] = field(default_factory=lambda: {
        "alum": 0.0909,                # Al in Al2(SO4)3.14H2O
        "ferric_chloride": 0.344,      # Fe in FeCl3
        "pacl": 0.529,                 # Al in PACl expressed as Al2O3
    })
    direct_filtration_colour_range_hu: tuple = (7.0, 30.0)   # raw colour the direct filtration set was fitted across


def _filters_from_basis(flow_ml_d: float, peak_factor: float, dw_basis: Any, cb: CapacityBasis,
                        daff: bool = False) -> Dict[str, Any]:
    """The filters the bill of quantities would build for this flow."""
    from .boq import _n_with_one_out
    qh = flow_ml_d * peak_factor * 1000.0 / 24.0
    area_req = (qh * (1.0 + dw_basis.daf_recycle_fraction) / dw_basis.daff_rate_m_h if daff
                else qh / dw_basis.rgf_rate_m_h)
    n = _n_with_one_out(area_req, dw_basis.rgf_max_cell_m2, dw_basis.rgf_min_filters)
    cell = area_req / (n - 1)
    return {
        "source": "sized by the bill of quantities",
        "number": n, "area_m2": cell,
        "media": [{"media": "anthracite", "depth_m": dw_basis.rgf_anthracite_m, "d_mm": cb.anthracite_mm},
                  {"media": "sand", "depth_m": dw_basis.rgf_sand_m, "d_mm": cb.sand_mm}],
        "backwash_volume_m3": cell * dw_basis.rgf_backwash_rate_m_h * dw_basis.rgf_backwash_minutes / 60.0,
        "backwashes_per_day": None, "available_head_m": cb.available_head_m,
    }


def _comparator_filter(f: Dict[str, Any], cb: CapacityBasis) -> Dict[str, Any]:
    porosity = {"anthracite": 0.49, "sand": 0.40, "garnet": 0.45, "gac": 0.50}
    return {
        "numFilters": int(f["number"]), "areaPerFilter_m2": float(f["area_m2"]), "mediaConfig": "custom",
        "mediaLayers": [{"media": m["media"], "depth": float(m["depth_m"]), "d_mm": float(m["d_mm"]),
                         "uc": float(m.get("uc", 1.4)), "porosity": float(m.get("porosity", porosity.get(m["media"], 0.42)))}
                        for m in f["media"]],
        "underdrain": "block", "cleanBedEquation": "kozeny-carman", "applyUCCorrection": False,
        "temp_C": cb.temp_c, "drivingHead_m": float(f.get("available_head_m") or cb.available_head_m) + 0.5,
        "appurtenanceLoss_m": 0.15,
    }


def assess_filter_capacity(inputs: Dict[str, Any], results: Dict[str, Any], dw_basis: Any = None,
                           basis: Optional[CapacityBasis] = None) -> Optional[Dict[str, Any]]:
    """None where the train has no granular filters. Otherwise the capacity result as a dict."""
    techs = list(inputs.get("selected_technologies") or [])
    # A DAFF cell is assessed as the filter where the train has no separate filters after it.
    daff = DAFF_KEY in techs and FILTER_KEY not in techs
    if FILTER_KEY not in techs and not daff:
        return None
    try:
        from ..filter_comparator.engine import solids_forward as S
    except Exception:                                           # run as a top-level package
        from filter_comparator.engine import solids_forward as S
    if dw_basis is None:
        from .boq import DWBasis
        dw_basis = DWBasis()
    cb = basis or CapacityBasis()

    flow = float(inputs.get("flow_ML_d") or 0.0)
    peak = float(inputs.get("peak_factor") or 1.0)
    demand = flow * peak
    chems = (results.get("chemical_use") or {}).get("chemicals", {})
    total, parts = coagulation_solids_mg_l(inputs.get("source_water") or {}, chems, SolidsBasis.from_dw_basis(dw_basis))

    if daff:
        clarifier = DAFF_KEY                                      # the flotation zone above the bed
    else:
        before = techs[:techs.index(FILTER_KEY)]
        clarifier = next((t for t in reversed(before) if t in CLARIFIERS + (DAFF_KEY,)), None)
    share = cb.clarifier_carryover.get(clarifier, 1.0) if clarifier else 1.0
    to_filters = total * share
    # In a DAFF cell the recycle passes through the bed as well: more flow, the same solids.
    through = 1.0 + (dw_basis.daf_recycle_fraction if daff else 0.0)

    # Direct filtration: the pilot-fitted set, with the solids counted on the loading basis it was fitted with
    # (turbidity, colour and coagulant hydroxide from the metal dose). The mass basis above still sizes residuals.
    model_conc, model_params, model_basis = to_filters, None, "illustrative deposit parameters (not fitted)"
    df_note = None
    if not clarifier and not daff:
        sw = inputs.get("source_water") or {}
        dosed = {k: float((chems.get(k) or {}).get("dose_mg_L") or 0.0) for k in ("alum", "ferric_chloride", "pacl")}
        key = max(dosed, key=lambda k: dosed[k])
        if dosed[key] > 0:
            coag = {"alum": "alum", "ferric_chloride": "ferric", "pacl": "pacl"}[key]
            metal = dosed[key] * cb.metal_fraction[key]
            turb, col = float(sw.get("turbidity_ntu") or 0.0), float(sw.get("colour_hu") or 0.0)
            polymer = sum(float((chems.get(k) or {}).get("dose_mg_L") or 0.0) for k in ("polymer", "polydadmac"))
            loading = S.applied_solids_mgL(turb, col, metal, coag, polymer)
            other = sum(v for k, v in parts.items() if k in ("Iron", "Manganese", "Algae"))   # not in the loading basis: added as mass
            model_conc = loading + other
            hyd = S.SOLIDS_PER_MG_METAL[coag] * metal / model_conc if model_conc > 0 else 0.0
            top = None
            model_basis = "pilot-fitted direct filtration planning set, solids on its loading basis"
            lo, hi = cb.direct_filtration_colour_range_hu
            if not lo <= col <= hi:
                df_note = (f"Raw colour of {col:g} HU is outside the {lo:g} to {hi:g} HU the direct filtration set was fitted across.")
            model_params = ("pending", coag, hyd, col)

    described = inputs.get("existing_filters")
    f = (dict(described, source="existing filters as described") if described and not daff
         else _filters_from_basis(flow, peak, dw_basis, cb, daff=daff))
    if daff:
        f["source"] = "DAFF cells sized by the bill of quantities"
    wash_h = cb.wash_minutes_offline / 60.0
    default_capacity = (24.0 / wash_h) * max(1, math.ceil(int(f.get("number") or 0) / cb.filters_per_wash_system))

    def given(key, default):                                   # an explicit zero is a value, not a missing entry
        v = f.get(key)
        return default if v is None else float(v)

    n, area = int(given("number", 0)), given("area_m2", 0.0)
    head = given("available_head_m", cb.available_head_m)
    wash_capacity = given("backwashes_per_day", default_capacity)
    wash_m3 = given("backwash_volume_m3", 0.0)

    out: Dict[str, Any] = {
        "demand_ML_d": round(demand, 1), "filters": {"source": f["source"], "number": n, "area_m2": round(area, 1),
                                                      "media": f["media"]},
        "clarifier": clarifier, "solids_total_mg_l": total, "solids_breakdown_mg_l": parts,
        "share_to_filters": share, "solids_to_filters_mg_l": round(to_filters, 2),
        "backwash_capacity_per_day": round(wash_capacity, 2), "backwash_volume_m3": round(wash_m3, 3),
        "calibrated": False, "basis": cb.notes(),
        "filter_model_basis": model_basis, "filter_model_solids_mg_l": round(model_conc, 2),
        "filter_model_note": df_note,
    }
    if model_params:                                             # the surface share follows the top media grain size
        _, coag, hyd, col = model_params
        top = (f.get("media") or [{}])[0].get("d_mm")
        model_params = S.direct_filtration_params(coag, min(1.0, max(0.0, hyd)), float(top) if top else None, col)
    # Values that cannot describe working filters are refused, not replaced by a default.
    invalid = [what for bad, what in (
        (demand <= 0, "no flow"), (n <= 0 or area <= 0, "no filters or no filter area"),
        (head <= 0, "no head available for clogging"), (wash_m3 <= 0, "no wash water volume"),
        (math.floor(wash_capacity + 1e-9) < 1, "the wash system cannot do one wash a day")) if bad]
    if invalid:
        out.update(status="not assessed", net_output_ML_d=None, demand_met_ratio=None,
                   summary="Filter capacity not assessed: " + "; ".join(invalid) + ". Nothing is credited for these filters.")
        return out
    rate = demand * through * 1000.0 / 24.0 / (n * area)
    limit = "time cap"
    if to_filters <= 0.05:                                     # nothing to clog the bed: the run is ended on time
        run_h, r = float("inf"), {}
    else:
        r = S.assess_solids_forward(_comparator_filter(f, cb), demand * through, model_conc / through,
                                    available_head=head, params=model_params)["modes"]["N"]
        if r.get("infeasible"):
            out.update(status="not assessed", filtration_rate_m_h=round(rate, 2), net_output_ML_d=None, demand_met_ratio=None,
                       summary="Filter capacity not assessed: " + str(r.get("reason", "the filter model could not run")) + ".")
            return out
        run_h, limit = float(r["run_h"]), r.get("limit")       # the run the solids model gives, to breakthrough or head
    sched_h = min(run_h, cb.longest_run_h)                     # the run as operated: ended on time if nothing else ends it

    # One schedule for the day, in whole washes, at a fixed rate on each filter in service (no redistribution).
    # Filter-hours close: n x 24 = filtering + washing + waiting for a wash.
    hours = n * 24.0
    average = hours / (sched_h + wash_h)                       # long-run average washes a day if the wash system keeps up
    needed = float(math.ceil(average - 1e-9))                  # the day's schedule is in whole washes
    possible = float(math.floor(wash_capacity + 1e-9))         # whole washes the wash system can do
    limited = needed > possible
    washes = min(needed, possible)
    washing_h = washes * wash_h
    filtering_h = min(washes * sched_h, hours - washing_h)     # a filter cannot run past the end of its run unwashed
    waiting_h = hours - washing_h - filtering_h
    gross = demand * filtering_h / hours                       # flow through the filters at the fixed rate
    wash_ml = washes * wash_m3 / 1000.0
    net = max(0.0, gross - wash_ml)                            # what is left to deliver; never less than nothing
    shortfall = max(0.0, wash_ml - gross)                      # wash water the filtered flow cannot supply
    lost = demand - gross                                      # not filtered: filters washing, or waiting for a wash
    washwater_pct = 100.0 * wash_ml / gross if gross > 0 else 0.0
    ratio = max(0.0, min(1.0, net / demand))
    met = 100.0 * ratio
    rate_one_out = rate * n / (n - 1) if n > 1 else None
    # The same duty as a long-run average over repeating cycles, for reference.
    avg_w = min(average, wash_capacity)
    avg_gross = demand * min(avg_w * sched_h, hours - avg_w * wash_h) / hours
    avg_net = max(0.0, avg_gross - avg_w * wash_m3 / 1000.0)
    status = "output limited" if limited else ("washwater high" if washwater_pct > cb.washwater_high_pct else "adequate")
    where = ("direct filtration" if not clarifier else "below the flotation zone of the DAFF cell" if daff
             else f"after {clarifier.replace('_', ' ')}")
    timed = sched_h < run_h - 1e-9
    runs = ("runs are ended on time at " + f"{sched_h:g} hours" if run_h == float("inf") else
            f"runs would last {run_h:.0f} hours to {limit} and are ended at {sched_h:g}" if timed else f"runs last {run_h:.1f} hours")
    passed = (f"Filters pass {gross:,.2f} of the {demand:,.0f} ML/d required at a fixed rate: {washing_h:,.1f} of the {hours:,.0f} "
              f"filter-hours a day go to washing" + (f" and {waiting_h:,.1f} to waiting for a wash" if waiting_h > 0.05 else ""))
    if limited:
        summary = (f"Filters limit output to {net:,.2f} ML/d, {met:.1f}% of the {demand:,.0f} ML/d required. {passed}. "
                   f"With {to_filters:.1f} mg/L of solids reaching the filters ({where}) {runs}, "
                   f"which needs {needed:,.0f} washes a day against a capacity of {possible:,.0f}."
                   + (f" Washing would need {shortfall:,.2f} ML/d more than the filters pass, so nothing is left to deliver."
                      if shortfall > 0 else f" Washing takes {wash_ml:,.2f} ML/d."))
    else:
        summary = (f"{passed}. {to_filters:.1f} mg/L of solids reach them ({where}), "
                   f"{runs}, and {needed:,.0f} of {possible:,.0f} possible washes a day are taken. "
                   f"Wash water is {wash_ml:,.2f} ML/d, {washwater_pct:.1f}% of the flow filtered, leaving {net:,.2f} ML/d to deliver.")
    out.update(status=status, filtration_rate_m_h=round(rate, 2),
               filtration_rate_one_out_m_h=None if rate_one_out is None else round(rate_one_out, 2),
               run_h=None if run_h == float("inf") else round(run_h, 1), scheduled_run_h=round(sched_h, 1), run_limit=limit,
               ufrv_m3_m2=round(r.get("ufrv_m3_m2", 0.0), 1), solids_held_kg_m2=round(r.get("held_kg_m2", 0.0), 2),
               backwashes_needed_per_day=needed, backwashes_average_per_day=round(average, 2),
               backwashes_taken_per_day=float(washes), wash_water_ML_d=round(wash_ml, 4),
               filter_hours={"total": hours, "filtering": round(filtering_h, 3), "washing": round(washing_h, 3),
                             "waiting": round(waiting_h, 3)},
               washwater_pct=round(washwater_pct, 2), gross_filtered_ML_d=round(gross, 4),
               throughput_lost_ML_d=round(lost, 4),
               net_output_ML_d=round(net, 4), wash_shortfall_ML_d=round(shortfall, 4),
               cycle_average={"washes_per_day": round(avg_w, 3), "gross_filtered_ML_d": round(avg_gross, 4),
                              "net_output_ML_d": round(avg_net, 4)},
               operating_mode="fixed rate on each filter in service; flow is not redistributed to the others",
               demand_met_ratio=ratio, demand_met_pct=round(met, 1), summary=summary)
    # Filtration rates with filters out of service, at the flow required (unrounded area).
    out["hydraulic_rates_m_h"] = {"all_in_service": rate, "one_out": rate * n / (n - 1) if n > 1 else None,
                                  "two_out": rate * n / (n - 2) if n > 2 else None}
    out["rate_limits_m_h"] = {"continuous": cb.max_continuous_rate_m_h, "temporary": cb.max_temporary_rate_m_h}
    mode = str(inputs.get("filter_operating_mode") or cb.operating_mode)
    out["mode"] = "fixed_rate"
    if mode in ("redistribution", "n_minus_1"):
        fixed = {k: out.get(k) for k in ("status", "scheduled_run_h", "backwashes_needed_per_day", "backwashes_taken_per_day",
                                          "gross_filtered_ML_d", "wash_water_ML_d", "net_output_ML_d", "demand_met_ratio",
                                          "filter_hours", "filtration_rate_m_h")}
        moved = _redistributed(S, _comparator_filter(f, cb), cb, mode, demand=demand, through=through, n=n, area=area,
                               head=head, to_filters=to_filters, wash_h=wash_h, wash_m3=wash_m3,
                               wash_capacity=wash_capacity, where=where, model_conc=model_conc, model_params=model_params)
        out.update(moved)
        out["fixed_rate_reference"] = fixed
    elif mode != "fixed_rate":                                  # an unknown mode is refused, not run as something else
        out.update(status="not assessed", mode=mode, net_output_ML_d=None, demand_met_ratio=None,
                   summary=f"Filter capacity not assessed: '{mode}' is not an operating mode. "
                           "Use fixed_rate, redistribution or n_minus_1.")
    return out


def _redistributed(S, cf: Dict[str, Any], cb: CapacityBasis, mode: str, *, demand: float, through: float, n: int, area: float,
                   head: float, to_filters: float, wash_h: float, wash_m3: float, wash_capacity: float, where: str,
                   model_conc: Optional[float] = None, model_params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The day's schedule where the filters left in service take up the flow of those that are out.

    redistribution   all filters available; while one is washed the others run faster, up to the temporary rate
    n_minus_1        one filter unavailable all day as well; the rest wash in turn
    Quasi-steady: each run is worked at the mean rate the filter sees over its run, so the solids it collects are
    those the flow brings to it; the clean bed loss is recalculated at that rate and comes off the clogging head.
    """
    t = wash_h
    na = n - (1 if mode == "n_minus_1" else 0)                 # filters available today
    v_cont, v_temp = cb.max_continuous_rate_m_h, cb.max_temporary_rate_m_h
    k = through * 1000.0 / 24.0 / area                         # ML/d over one filter -> m/h
    v0 = demand * k / n                                        # the rate the head allowance was set at: all in service
    possible = float(math.floor(wash_capacity + 1e-9))
    base = {"mode": mode, "filters_available": na,
            "operating_mode": ("flow is redistributed to the filters in service, up to "
                               f"{v_cont:g} m/h continuously and {v_temp:g} m/h while another is washed"
                               + ("; one filter is unavailable all day" if mode == "n_minus_1" else ""))}
    if na < 1:
        return dict(base, status="not assessed", net_output_ML_d=None, demand_met_ratio=None,
                    summary="Filter capacity not assessed: no filter is left in service.")
    clean0 = [None]

    def run_at(v: float) -> Dict[str, Any]:
        """Run length at a mean rate v, with the clogging head reduced by the extra clean bed loss at that rate."""
        if to_filters <= 0.05:
            return {"run_h": float("inf"), "limit": "time cap", "clean_bed_m": None, "headloss_end_m": None}
        conc = to_filters if model_conc is None else model_conc
        call = lambda e: S.assess_solids_forward(cf, v * n / k * through, conc / through, available_head=e, params=model_params)["modes"]["N"]
        if clean0[0] is None:
            clean0[0] = float(call(head).get("clean_bed_m") or 0.0) if abs(v - v0) < 1e-9 else float(
                S.assess_solids_forward(cf, v0 * n / k * through, conc / through, available_head=head, params=model_params)["modes"]["N"].get("clean_bed_m") or 0.0)
        r = call(head)
        e = head - (float(r.get("clean_bed_m") or 0.0) - clean0[0])
        if e <= 0:
            return {"run_h": 0.0, "limit": "no head", "clean_bed_m": r.get("clean_bed_m"), "headloss_end_m": None}
        if abs(e - head) > 1e-6:
            r = call(e)
        if r.get("infeasible"):
            return {"run_h": 0.0, "limit": str(r.get("reason", "model could not run")), "clean_bed_m": None, "headloss_end_m": None}
        return r

    hours = na * 24.0

    def solve(w: float) -> Dict[str, Any]:
        """The day with w whole washes: iterate the mean rate and the run it gives."""
        v = min(v_cont, demand * k / na)
        res: Dict[str, Any] = {}
        for _ in range(25):
            r = run_at(v)
            s_h = min(float(r["run_h"]), cb.longest_run_h)
            washing = w * t
            filtering = max(0.0, min(w * s_h, hours - washing))
            waiting = hours - washing - filtering
            n_wash, n_wait = washing / 24.0, waiting / 24.0                       # average filters washing and waiting
            phi, out_wash = min(1.0, n_wash), max(1.0, n_wash)                    # share of the day with a wash underway
            capacity = (phi * max(0.0, na - out_wash - n_wait) * v_temp + (1.0 - phi) * max(0.0, na - n_wait) * v_cont) / k
            gross = min(demand, capacity)
            v_new = gross * through * 1000.0 / area / filtering if filtering > 0 else 0.0
            res = {"r": r, "run_h": float(r["run_h"]), "sched_h": s_h, "washing": washing, "filtering": filtering,
                   "waiting": waiting, "capacity": capacity, "gross": gross, "v_mean": v_new, "n_wait": n_wait,
                   "out_wash": out_wash, "need": float(math.ceil(hours / (s_h + t) - 1e-9)) if s_h + t > 0 else float("inf")}
            if abs(v_new - v) < 1e-5 or v_new <= 0:
                break
            v = 0.5 * (v + v_new)
        return res

    first = run_at(min(v_cont, demand * k / na))
    w = min(possible, float(math.ceil(hours / (min(float(first["run_h"]), cb.longest_run_h) + t) - 1e-9)))
    seen: List[float] = []
    res = solve(w)
    for _ in range(40):
        w_next = min(res["need"], possible)
        if w_next == w:
            break
        if w_next in seen:                                     # stepping between two schedules: take the one with more washes
            w = max(w, w_next)
            res = solve(w)
            break
        seen.append(w)
        w = w_next
        res = solve(w)
    r = res["r"]
    limited = res["need"] > possible
    gross = res["gross"]
    wash_ml = w * wash_m3 / 1000.0
    net = max(0.0, gross - wash_ml)
    shortfall = max(0.0, wash_ml - gross)
    lost = demand - gross
    washwater_pct = 100.0 * wash_ml / gross if gross > 0 else 0.0
    ratio = max(0.0, min(1.0, net / demand))
    in_service = max(0.0, na - res["n_wait"])
    in_wash = max(0.0, na - res["out_wash"] - res["n_wait"])
    want_all = demand * k / in_service if in_service > 0 else float("inf")
    want_wash = demand * k / in_wash if in_wash > 0 else float("inf")
    rate_all, rate_wash = min(v_cont, want_all), min(v_temp, want_wash)
    flags = []
    if want_all > v_cont + 1e-9:
        flags.append(f"continuous limit of {v_cont:g} m/h reached with {in_service:.2g} filters in service ({want_all:.2f} m/h would be needed)")
    if w > 0 and want_wash > v_temp + 1e-9:
        flags.append(f"temporary limit of {v_temp:g} m/h reached during a wash ({want_wash:.2f} m/h would be needed)")
    hl_end = r.get("headloss_end_m")
    hl_peak = None if hl_end is None or res["v_mean"] <= 0 else float(hl_end) * rate_wash / res["v_mean"]
    if hl_peak is not None and clean0[0] is not None and hl_peak > clean0[0] + head + 1e-9:
        flags.append(f"head may be short at the peak rate: about {hl_peak:.2f} m needed at the end of a run against {clean0[0] + head:.2f} m")
    rate_limited = lost > 1e-6 and not limited
    status = ("output limited" if limited else "rate limited" if rate_limited
              else "washwater high" if washwater_pct > cb.washwater_high_pct else "adequate")
    run_h, sched_h = res["run_h"], res["sched_h"]
    runs = ("runs are ended on time at " + f"{sched_h:g} hours" if run_h == float("inf") else
            f"runs would last {run_h:.0f} hours to {r.get('limit')} and are ended at {sched_h:g}" if sched_h < run_h - 1e-9
            else f"runs last {run_h:.1f} hours")
    summary = ((f"With one filter unavailable, the other {na} " if mode == "n_minus_1" else f"With flow redistributed, the {na} filters ")
               + f"pass {gross:,.2f} of the {demand:,.0f} ML/d required: {rate_all:.2f} m/h with all of them in service and "
               f"{rate_wash:.2f} m/h while one is washed. {to_filters:.1f} mg/L of solids reach them ({where}), {runs} at a mean "
               f"{res['v_mean']:.2f} m/h, and {w:,.0f} of {possible:,.0f} possible washes a day are taken"
               + (f" where {res['need']:,.0f} are needed" if limited else "") + ". "
               + (f"Washing would need {shortfall:,.2f} ML/d more than the filters pass, so nothing is left to deliver."
                  if shortfall > 0 else
                  f"Wash water is {wash_ml:,.2f} ML/d, {washwater_pct:.1f}% of the flow filtered, leaving {net:,.2f} ML/d to deliver.")
               + (" Limits: " + "; ".join(flags) + "." if flags else ""))
    return dict(base, status=status, filtration_rate_m_h=round(rate_all, 2), filtration_rate_during_wash_m_h=round(rate_wash, 2),
                mean_rate_m_h=round(res["v_mean"], 3), rate_flags=flags,
                run_h=None if run_h == float("inf") else round(run_h, 1), scheduled_run_h=round(sched_h, 1), run_limit=r.get("limit"),
                clean_bed_m=None if r.get("clean_bed_m") is None else round(float(r["clean_bed_m"]), 3),
                clean_bed_at_design_rate_m=None if clean0[0] is None else round(clean0[0], 3),
                headloss_at_peak_rate_m=None if hl_peak is None else round(hl_peak, 3),
                solids_held_kg_m2=round(float(r.get("held_kg_m2") or 0.0), 3), ufrv_m3_m2=round(float(r.get("ufrv_m3_m2") or 0.0), 1),
                backwashes_needed_per_day=res["need"], backwashes_average_per_day=round(hours / (sched_h + t), 2),
                backwashes_taken_per_day=float(w), wash_water_ML_d=round(wash_ml, 4),
                filter_hours={"total": n * 24.0, "filtering": round(res["filtering"], 3), "washing": round(res["washing"], 3),
                              "waiting": round(res["waiting"], 3), "unavailable": (n - na) * 24.0},
                hydraulic_capacity_ML_d=round(res["capacity"], 4),
                washwater_pct=round(washwater_pct, 2), gross_filtered_ML_d=round(gross, 4), throughput_lost_ML_d=round(lost, 4),
                net_output_ML_d=round(net, 4), wash_shortfall_ML_d=round(shortfall, 4), cycle_average=None,
                demand_met_ratio=ratio, demand_met_pct=round(100.0 * ratio, 1), summary=summary)