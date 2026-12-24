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
    washwater_high_pct: float = 10.0           # washwater above this share of output is flagged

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
    n, area = int(f["number"]), float(f["area_m2"])
    head = float(f.get("available_head_m") or cb.available_head_m)
    wash_h = cb.wash_minutes_offline / 60.0
    wash_capacity = float(f.get("backwashes_per_day") or
                          (24.0 / wash_h) * max(1, math.ceil(n / cb.filters_per_wash_system)))
    wash_m3 = float(f.get("backwash_volume_m3") or 0.0)

    out: Dict[str, Any] = {
        "demand_ML_d": round(demand, 1), "filters": {"source": f["source"], "number": n, "area_m2": round(area, 1),
                                                      "media": f["media"]},
        "clarifier": clarifier, "solids_total_mg_l": total, "solids_breakdown_mg_l": parts,
        "share_to_filters": share, "solids_to_filters_mg_l": round(to_filters, 2),
        "backwash_capacity_per_day": round(wash_capacity, 0), "backwash_volume_m3": round(wash_m3, 0),
        "calibrated": False, "basis": cb.notes(),
    }
    if demand <= 0 or n <= 0 or area <= 0:
        out.update(status="not assessed", summary="Filter capacity not assessed: no flow or no filter area.")
        return out
    rate = demand * through * 1000.0 / 24.0 / (n * area)
    if to_filters <= 0.05:
        out.update(status="adequate", filtration_rate_m_h=round(rate, 2), run_h=None, net_output_ML_d=round(demand, 1),
                   demand_met_pct=100.0, summary="Negligible solids reach the filters.")
        return out
    r = S.assess_solids_forward(_comparator_filter(f, cb), demand * through, to_filters / through,
                                available_head=head)["modes"]["N"]
    if r.get("infeasible"):
        out.update(status="not assessed", filtration_rate_m_h=round(rate, 2),
                   summary="Filter capacity not assessed: " + str(r.get("reason", "the filter model could not run")) + ".")
        return out
    run_h = float(r["run_h"])
    needed = n * 24.0 / (run_h + wash_h)
    washes = min(needed, wash_capacity)
    gross = min(washes * run_h * rate * area / 1000.0 / through, demand)
    net = gross - washes * wash_m3 / 1000.0
    washwater_pct = 100.0 * washes * wash_m3 / 1000.0 / gross if gross > 0 else 0.0
    limited = needed > wash_capacity + 1e-6
    met = max(0.0, min(100.0, 100.0 * net / demand))
    status = "output limited" if limited else ("washwater high" if washwater_pct > cb.washwater_high_pct else "adequate")
    where = ("direct filtration" if not clarifier else "below the flotation zone of the DAFF cell" if daff
             else f"after {clarifier.replace('_', ' ')}")
    if limited:
        summary = (f"Filters limit output to about {net:,.0f} ML/d, {met:.0f}% of the {demand:,.0f} ML/d required. "
                   f"With {to_filters:.1f} mg/L of solids reaching the filters ({where}) runs last {run_h:.1f} hours, "
                   f"which needs {needed:,.0f} washes a day against a capacity of {wash_capacity:,.0f}.")
    else:
        summary = (f"Filters carry the {demand:,.0f} ML/d required: {to_filters:.1f} mg/L of solids reach them ({where}), "
                   f"runs last {run_h:.1f} hours and {needed:,.0f} of {wash_capacity:,.0f} possible washes a day are used. "
                   f"Washwater is {washwater_pct:.1f}% of output.")
    out.update(status=status, filtration_rate_m_h=round(rate, 2), run_h=round(run_h, 1), run_limit=r.get("limit"),
               ufrv_m3_m2=round(r.get("ufrv_m3_m2", 0.0), 1), solids_held_kg_m2=round(r.get("held_kg_m2", 0.0), 2),
               backwashes_needed_per_day=round(needed, 0), washwater_pct=round(washwater_pct, 1),
               net_output_ML_d=round(net, 1), demand_met_pct=round(met, 0), summary=summary)
    return out
