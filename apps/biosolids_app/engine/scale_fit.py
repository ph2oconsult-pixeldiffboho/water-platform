"""
Scale fit for BioPoint pathways.

The pathway scores are built from intensive quantities (per tonne of dry
solids), so on their own they are identical for a small town and a regional
centre. This module adds the missing dependence on throughput: each pathway
has a practical minimum scale, below which the equipment is not offered at
that size or cannot be staffed and kept in service for the tonnage treated.

The thermal values are the ones already used by the thermal treatment
screening (engine/thermal_treatment.py). The others are planning values and
are held in one place so they can be reviewed and changed.
"""
from dataclasses import dataclass, field
from typing import Dict


def _default_minimums() -> Dict[str, float]:
    return {
        # pathway_type: practical minimum, tonnes dry solids per day
        "baseline": 0.0,
        "drying_only": 2.0,
        "decentralised": 2.0,        # site-based drying
        "AD": 2.0,
        "HTC": 5.0,
        "HTC_sidestream": 5.0,
        "pyrolysis": 5.0,            # thermal_treatment.py
        "centralised": 5.0,          # hub with drying and pyrolysis
        "gasification": 30.0,        # thermal_treatment.py
        "incineration": 50.0,        # thermal_treatment.py
        "thp_incineration": 50.0,
    }


@dataclass
class ScaleBasis:
    minimum_tds_d: Dict[str, float] = field(default_factory=_default_minimums)
    not_recommended_below: float = 0.5     # fraction of the minimum
    floor: float = 0.25                    # lowest multiplier on operability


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


def assess_scale(pathway_type: str, throughput_tds_d: float, basis: ScaleBasis = None) -> ScaleFit:
    basis = basis or ScaleBasis()
    minimum = float(basis.minimum_tds_d.get(pathway_type, 0.0))
    if minimum <= 0 or throughput_tds_d >= minimum:
        return ScaleFit(pathway_type, throughput_tds_d, minimum, 1.0, 1.0, "At scale")
    ratio = max(0.0, throughput_tds_d / minimum)
    multiplier = max(basis.floor, ratio)
    well_below = ratio < basis.not_recommended_below
    status = "Well below practical scale" if well_below else "Below practical scale"
    note = (f"{throughput_tds_d:g} t dry solids/d is {'well ' if well_below else ''}below the practical "
            f"minimum of {minimum:g} t/d for this pathway.")
    return ScaleFit(pathway_type, throughput_tds_d, minimum, round(ratio, 3), round(multiplier, 3), status, note)
