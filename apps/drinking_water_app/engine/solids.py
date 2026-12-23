"""
Solids produced by coagulation, in mg/L of water treated.

One function serves the residuals quantities in the bill of quantities and the
filter capacity check, so the sludge that is measured is the sludge the filters
or clarifiers have to carry.

    solids = turbidity x factor + colour x factor + coagulant x factor
             + iron x 1.91 + manganese x 1.58 + algal cells x mass per cell

The form is the standard water works sludge production formula. Iron and
manganese factors are stoichiometric (Fe to Fe(OH)3, Mn to MnO2).
"""
from dataclasses import dataclass
from typing import Any, Dict, Tuple


@dataclass
class SolidsBasis:
    solids_per_ntu: float = 1.3            # mg/L suspended solids per NTU
    solids_per_hu: float = 0.2             # mg/L per Hazen unit of true colour removed
    alum_factor: float = 0.44              # kg solids per kg alum, as Al2(SO4)3.14H2O
    ferric_factor: float = 0.66            # kg solids per kg FeCl3
    pacl_factor: float = 1.53              # kg Al(OH)3 per kg PACl expressed as Al2O3
    polymer_factor: float = 1.0
    iron_factor: float = 1.91              # Fe to Fe(OH)3
    manganese_factor: float = 1.58         # Mn to MnO2
    algae_pg_per_cell: float = 100.0       # dry mass per algal cell, pg

    @classmethod
    def from_dw_basis(cls, b: Any) -> "SolidsBasis":
        return cls(solids_per_ntu=getattr(b, "solids_per_ntu", 1.3),
                   solids_per_hu=getattr(b, "solids_per_hu", 0.2),
                   alum_factor=getattr(b, "alum_sludge_factor", 0.44),
                   ferric_factor=getattr(b, "ferric_sludge_factor", 0.66),
                   pacl_factor=getattr(b, "pacl_sludge_factor", 1.53),
                   iron_factor=getattr(b, "iron_sludge_factor", 1.91),
                   manganese_factor=getattr(b, "manganese_sludge_factor", 1.58),
                   algae_pg_per_cell=getattr(b, "algae_pg_per_cell", 100.0))


def coagulation_solids_mg_l(source_water: Dict[str, Any], chemicals: Dict[str, Dict[str, Any]],
                            basis: SolidsBasis = None) -> Tuple[float, Dict[str, float]]:
    """(total mg/L, breakdown by origin) for the raw water and the chemical doses given."""
    b = basis or SolidsBasis()
    sw = source_water or {}
    val = lambda k: float(sw.get(k, 0) or 0)
    dose = lambda k: float((chemicals or {}).get(k, {}).get("dose_mg_L", 0) or 0)
    parts = {
        "Turbidity": b.solids_per_ntu * val("turbidity_ntu"),
        "Colour": b.solids_per_hu * val("colour_hu"),
        "Coagulant": b.alum_factor * dose("alum") + b.ferric_factor * dose("ferric_chloride") + b.pacl_factor * dose("pacl"),
        "Polymer": b.polymer_factor * (dose("polymer") + dose("polydadmac")),
        "Iron": b.iron_factor * val("iron_mg_l"),
        "Manganese": b.manganese_factor * val("manganese_mg_l"),
        "Algae": val("algal_cells_ml") * b.algae_pg_per_cell * 1e-6,
    }
    parts = {k: round(v, 2) for k, v in parts.items() if v > 0}
    return round(sum(parts.values()), 2), parts
