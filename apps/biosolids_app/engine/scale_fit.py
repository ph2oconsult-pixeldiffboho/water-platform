"""
Scale fit for BioPoint pathways.

The pathway scores are built from intensive quantities (per tonne of dry
solids), so on their own they are identical for a small town and a regional
centre. This module adds the missing dependence on throughput: each pathway
has a practical minimum scale, below which the equipment is not offered at
that size or cannot be staffed and kept in service for the tonnage treated.

The minimums are screening assumptions, not limits of the technology. They are
held in one place, each with its basis, and every one can be changed: in code
through `ScaleBasis`, per run through `AssetInputs.practical_minimum_scale_tds_d`,
and in the app on the Inputs page.

How a pathway is treated against its minimum:
    at or above the minimum      normal assessment
    50% to 100% of the minimum   conditional; operability reduced in proportion
    below 50% of the minimum     not recommended

Three site conditions change the assessment:
    existing plant       a pathway whose core plant already exists on site is
                         assessed at scale: the question of building below scale
                         does not arise
    imported feed        regional sludge or co-digestion feed that the pathway
                         would also treat counts towards its throughput
    waste heat           where waste heat covers at least half of the dryer heat
                         demand, the minimum for the drying pathways is halved
"""
from dataclasses import dataclass, field
from typing import Dict, Optional

# pathway_type: (practical minimum in tonnes dry solids per day, basis)
MINIMUM_SCALE_BASIS: Dict[str, tuple] = {
    "baseline":         (0.0,  "No process plant."),
    "drying_only":      (2.0,  "Planning value. Smallest belt and paddle dryers in municipal service, with the "
                               "operator attendance and heat supply a dryer needs. Provisional."),
    "decentralised":    (2.0,  "Site-based drying: as for drying only. Provisional."),
    "AD":               (2.0,  "Planning value. New mesophilic digestion with gas handling is rarely built for "
                               "works smaller than this without imported feed. Provisional."),
    "HTC":              (5.0,  "Planning value. Smallest commercial hydrothermal carbonisation lines. Provisional."),
    "HTC_sidestream":   (5.0,  "As for HTC, with sidestream treatment of the process liquor. Provisional."),
    "pyrolysis":        (5.0,  "From the thermal treatment screening (engine/thermal_treatment.py)."),
    "centralised":      (5.0,  "Hub with drying and pyrolysis: as for pyrolysis."),
    "gasification":     (30.0, "From the thermal treatment screening (engine/thermal_treatment.py)."),
    "incineration":     (50.0, "From the thermal treatment screening (engine/thermal_treatment.py)."),
    "thp_incineration": (50.0, "As for incineration."),
}

# Which existing plant puts a pathway at scale, and which pathways waste heat relieves.
EXISTING_PLANT_FLAG = {"AD": "anaerobic_digestion_present", "drying_only": "drying_system_present"}
WASTE_HEAT_PATHWAYS = ("drying_only", "decentralised")


def _default_minimums() -> Dict[str, float]:
    return {k: v[0] for k, v in MINIMUM_SCALE_BASIS.items()}


@dataclass
class ScaleBasis:
    minimum_tds_d: Dict[str, float] = field(default_factory=_default_minimums)
    not_recommended_below: float = 0.5     # fraction of the minimum
    floor: float = 0.25                    # lowest multiplier on operability
    waste_heat_share_for_relief: float = 0.5   # share of dryer heat that waste heat must cover
    waste_heat_relief: float = 0.5             # multiplier on the minimum when it does

    @classmethod
    def with_overrides(cls, overrides: Optional[Dict[str, float]]) -> "ScaleBasis":
        basis = cls()
        for k, v in (overrides or {}).items():
            if k in basis.minimum_tds_d and v is not None and float(v) >= 0:
                basis.minimum_tds_d[k] = float(v)
        return basis


@dataclass
class ScaleFit:
    pathway_type: str
    throughput_tds_d: float
    minimum_tds_d: float
    ratio: float                 # throughput / minimum, capped at 1
    multiplier: float            # applied to the operability score
    status: str                  # "At scale" | "Below practical scale" | "Well below practical scale"
    note: str = ""

    @property
    def at_scale(self) -> bool:
        return self.status == "At scale"

    @property
    def not_recommended(self) -> bool:
        return self.status == "Well below practical scale"


def assess_scale(pathway_type: str, throughput_tds_d: float, basis: ScaleBasis = None,
                 existing_plant: bool = False, imported_feed_tds_d: float = 0.0,
                 waste_heat_share: float = 0.0) -> ScaleFit:
    basis = basis or ScaleBasis()
    minimum = float(basis.minimum_tds_d.get(pathway_type, 0.0))
    notes = []
    if existing_plant and minimum > 0:
        return ScaleFit(pathway_type, throughput_tds_d, minimum, 1.0, 1.0, "At scale",
                        "The core plant for this pathway already exists on site, so it is assessed at scale.")
    if pathway_type in WASTE_HEAT_PATHWAYS and waste_heat_share >= basis.waste_heat_share_for_relief and minimum > 0:
        minimum *= basis.waste_heat_relief
        notes.append(f"Waste heat covers {waste_heat_share:.0%} of the dryer heat demand, so the minimum is "
                     f"taken as {minimum:g} t/d.")
    total = throughput_tds_d + max(0.0, imported_feed_tds_d or 0.0)
    if imported_feed_tds_d and imported_feed_tds_d > 0:
        notes.append(f"Includes {imported_feed_tds_d:g} t/d of imported or co-digestion feed.")
    if minimum <= 0 or total >= minimum:
        return ScaleFit(pathway_type, total, minimum, 1.0, 1.0, "At scale", " ".join(notes))
    ratio = max(0.0, total / minimum)
    multiplier = max(basis.floor, ratio)
    well_below = ratio < basis.not_recommended_below
    status = "Well below practical scale" if well_below else "Below practical scale"
    notes.insert(0, f"{total:g} t dry solids/d is {'well ' if well_below else ''}below the practical "
                    f"minimum of {minimum:g} t/d for this pathway.")
    return ScaleFit(pathway_type, total, minimum, round(ratio, 3), round(multiplier, 3), status, " ".join(notes))


def assess_flowsheet_scale(flowsheet) -> ScaleFit:
    """Scale fit for a flowsheet, reading the site conditions from its inputs."""
    assets = flowsheet.inputs.assets
    basis = ScaleBasis.with_overrides(getattr(assets, "practical_minimum_scale_tds_d", None))
    flag = EXISTING_PLANT_FLAG.get(flowsheet.pathway_type)
    existing = bool(flag and getattr(assets, flag, False))
    dc = getattr(flowsheet, "drying_calc", None)
    need = getattr(dc, "drying_energy_actual_kwh_per_day", 0.0) or 0.0
    heat = getattr(assets, "waste_heat_available_kwh_per_day", 0.0) or 0.0
    share = min(1.0, heat / need) if need > 0 else 0.0
    return assess_scale(flowsheet.pathway_type, flowsheet.mass_balance.ds_in_tpd, basis,
                        existing_plant=existing,
                        imported_feed_tds_d=getattr(assets, "imported_feed_for_scale_tds_d", 0.0) or 0.0,
                        waste_heat_share=share)
