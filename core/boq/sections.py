"""
Structural section sizes entered by the user, for every bill of quantities in the suite.

Left unset, wall and slab thicknesses come from the rule in CivilBasis (per metre of wall height,
and per metre of diameter for circular floors). A page sets the engineer's thicknesses here and
every CivilBasis created afterwards uses them.
"""
from typing import Optional, Tuple

_USER = {"wall": None, "slab": None}


def set_user_sections(wall_m: Optional[float] = None, slab_m: Optional[float] = None) -> None:
    _USER["wall"] = float(wall_m) if wall_m else None
    _USER["slab"] = float(slab_m) if slab_m else None


def user_sections() -> Tuple[Optional[float], Optional[float]]:
    return _USER["wall"], _USER["slab"]
