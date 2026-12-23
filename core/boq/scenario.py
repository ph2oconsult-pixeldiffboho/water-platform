"""Build a bill of quantities for a saved ScenarioModel by re-running its process calculation."""
from typing import Any, Optional

from core.boq.boq import BillOfQuantities, CivilBasis, build_boq
from core.boq.me_scope import MEBasis


def boq_for_scenario(scenario: Any, civil_basis: Optional[CivilBasis] = None,
                     me_basis: Optional[MEBasis] = None) -> Optional[BillOfQuantities]:
    """
    Returns None when the scenario has no inputs or no treatment pathway.
    The scenario is not modified.
    """
    from core.project.project_model import DomainType
    from core.assumptions.assumptions_manager import AssumptionsManager
    from domains.wastewater.domain_interface import WastewaterDomainInterface
    from domains.wastewater.input_model import WastewaterInputs

    pathway = getattr(scenario, "treatment_pathway", None)
    raw = getattr(scenario, "domain_inputs", None)
    if not pathway or not getattr(pathway, "technology_sequence", None) or not raw:
        return None
    assumptions = getattr(scenario, "assumptions", None) or AssumptionsManager().load_defaults(DomainType.WASTEWATER)
    known = {f for f in WastewaterInputs.__dataclass_fields__ if not f.startswith("_")}
    inputs = WastewaterInputs(**{k: v for k, v in raw.items() if k in known})
    calc = WastewaterDomainInterface(assumptions).run_scenario(
        inputs=inputs, technology_sequence=pathway.technology_sequence,
        technology_parameters=getattr(pathway, "technology_parameters", None) or {})
    return build_boq(calc, inputs, title=getattr(scenario, "scenario_name", "") or "",
                     civil_basis=civil_basis, me_basis=me_basis)
