"""
One compliance classification for every ranking, page and report.

The status stamped on the scenario by the domain interface is the source of
truth. Where a scenario has not been stamped, the technology compliance flag
is read the same way the domain interface reads it.
"""
from typing import Any, Dict, Iterable

COMPLIANT = "Compliant"
COMPLIANT_WITH_INTERVENTION = "Compliant with intervention"
NON_COMPLIANT = "Non-compliant"
_KNOWN = (COMPLIANT, NON_COMPLIANT, COMPLIANT_WITH_INTERVENTION)


def classify_compliance(scenario: Any) -> str:
    status = getattr(scenario, "compliance_status", "")
    if status in _KNOWN:
        return status
    dso = getattr(scenario, "domain_specific_outputs", None) or {}
    result = COMPLIANT
    for tc_data in (dso.get("technology_performance", {}) or {}).values():
        if tc_data.get("compliance_flag", "") == "Review Required":
            if tc_data.get("compliance_issues", "") or "":
                return NON_COMPLIANT
            result = COMPLIANT_WITH_INTERVENTION
    return result


def compliance_map_for(scenarios: Iterable[Any]) -> Dict[str, str]:
    return {s.scenario_name: classify_compliance(s) for s in scenarios}
