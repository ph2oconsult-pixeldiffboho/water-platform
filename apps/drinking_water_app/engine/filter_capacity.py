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

STATUS. The forward model's deposit parameters are illustrative, not calibrated
to this plant. Use the result to rank raw water conditions and to see when
output becomes limited, and calibrate against plant run lengths before design.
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

    def notes(self) -> List[str]:
        return [
            "Solids to the filters: all coagulation solids for direct filtration; with a clarifier, "
            + ", ".join(f"{v:.0%} after {k.replace('_', ' ')}" for k, v in self.clarifier_carryover.items()) + ".",
            f"A filter is offline {self.wash_minutes_offline:g} minutes per wash, one wash at a time for each "
            f"{self.filters_per_wash_system} filters.",
            "Run length from the Filter Comparator forward solids model, uncalibrated: indicative only.",
        ]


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
    }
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
        r = S.assess_solids_forward(_comparator_filter(f, cb), demand * through, to_filters / through,
                                    available_head=head)["modes"]["N"]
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
    return out