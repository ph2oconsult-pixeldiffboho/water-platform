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
    boq = build_boq(calc, inputs, title=getattr(scenario, "scenario_name", "") or "",
                    civil_basis=civil_basis, me_basis=me_basis)
    note = getattr(scenario, "remediation_note", "")
    if note and boq is not None:
        if getattr(scenario, "quantities_recalculated", False):
            boq.process_assumptions.insert(0, f"Modified from {getattr(scenario, 'remediated_from', 'the base option')} "
                                              f"to pass the peak flow check. {note}")
        else:
            boq.warnings.insert(0, "These quantities are for the unmodified configuration. Not included: " + note)
    return boq


def boqs_for_export(scenario: Any, civil_basis: Optional[CivilBasis] = None,
                    me_basis: Optional[MEBasis] = None):
    """
    The bills of quantities to export for one option, and the remediation if there is one.

    Where the option fails the peak flow check and a modified version exists, the
    modified plant comes first, followed by the plant as configured. Returns
    (list of BillOfQuantities, RemediationResult or None).
    """
    base = boq_for_scenario(scenario, civil_basis, me_basis)
    if base is None:
        return [], None
    try:
        from core.engineering.remediation import modified_version_of
        rem = modified_version_of(scenario)
        mod = boq_for_scenario(rem.modified_scenario, civil_basis, me_basis) if rem is not None else None
    except Exception:
        rem, mod = None, None
    if mod is None:
        return [base], None
    return [mod, base], rem
