"""A small calculated project for report and page tests."""
from core.project.project_model import DomainType, ProjectModel, ProjectMetadata, ScenarioModel, TreatmentPathway
from core.assumptions.assumptions_manager import AssumptionsManager
from domains.wastewater.domain_interface import WastewaterDomainInterface
from domains.wastewater.input_model import WastewaterInputs

DEFAULT_TECHS = (("bnr", "BNR"), ("granular_sludge", "AGS"), ("mabr_bnr", "MABR"), ("mbr", "MBR"))


def make_project(techs=DEFAULT_TECHS, **inputs):
    a = AssumptionsManager().load_defaults(DomainType.WASTEWATER)
    iface = WastewaterDomainInterface(a)
    inp = WastewaterInputs(design_flow_mld=10.0, **inputs)
    project = ProjectModel(metadata=ProjectMetadata(project_name="Test", plant_name="WWTP"))
    for code, name in techs:
        calc = iface.run_scenario(inp, [code], {})
        sc = ScenarioModel(scenario_name=name)
        sc.treatment_pathway = TreatmentPathway(pathway_name=code, technology_sequence=[code], technology_parameters={})
        sc.domain_inputs = {k: getattr(inp, k) for k in inp.__dataclass_fields__ if not k.startswith("_")}
        iface.update_scenario_model(sc, calc)
        project.add_scenario(sc)
    return project
