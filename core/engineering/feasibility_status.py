"""
core/engineering/feasibility_status.py

Unified Engineering Feasibility Status
========================================
Combines compliance gate (effluent targets) and hydraulic stress
into a single "Engineering Feasibility Status" used consistently
across scoring, ranking, and all report surfaces.

Status values
-------------
PASS          All targets met, all hydraulic checks pass. Rankable as-is.
CONDITIONAL   Target met but hydraulic check warns, OR non-compliant but
              a defined remediation exists that resolves the issue.
              Rankable ONLY with remediation costs included.
FAIL          Hydraulic FAIL with no defined remediation, OR non-compliant
              with no fix path. Cannot be ranked.

Decision logic
--------------
  is_compliant=True  + hydraulic PASS     → PASS
  is_compliant=True  + hydraulic WARNING  → CONDITIONAL (hydraulic caution)
  is_compliant=True  + hydraulic FAIL     → CONDITIONAL (has remediation) | FAIL (no fix)
  is_compliant=False + remediation exists → CONDITIONAL (compliance intervention)
  is_compliant=False + no remediation     → FAIL

Confidence penalties
--------------------
PASS:        0 pts  (full confidence in cost/score)
CONDITIONAL: 10 pts (±40% already, intervention adds uncertainty)
FAIL:        excluded from ranking

This is surfaced in the report as a "Decision Pathway" showing:
  raw result → QA/hydraulic outcome → remediation → re-evaluated result
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any


FEASIBILITY_PASS        = "PASS"
FEASIBILITY_CONDITIONAL = "CONDITIONAL"
FEASIBILITY_FAIL        = "FAIL"


@dataclass
class FeasibilityStatus:
    scenario_name:      str
    status:             str            # PASS | CONDITIONAL | FAIL
    compliance_gate:    str            # "Met" | "Requires intervention" | "Failed"
    hydraulic_gate:     str            # "PASS" | "WARNING" | "FAIL"
    remediation_label:  Optional[str]  # name of fixed scenario, if any
    confidence_penalty: float          # pts to subtract from score (0 / 10)
    rationale:          str            # one-sentence explanation
    # For CONDITIONAL — the specific intervention required
    intervention_note:  str = ""


def compute_feasibility(
    scenarios:         List[Any],                  # List[ScenarioModel]
    hydraulic_results: Dict[str, Any],             # Dict[name, HydraulicStressResult]
    remediation_results: List[Any],                # List[RemediationResult]
) -> Dict[str, FeasibilityStatus]:
    """
    Compute the Unified Engineering Feasibility Status for every scenario.

    Returns dict of scenario_name → FeasibilityStatus.
    """
    # Build remediation lookup: base_scenario_name → RemediationResult
    rem_by_base: Dict[str, Any] = {}
    for rem in (remediation_results or []):
        rem_by_base[rem.scenario_name] = rem

    results: Dict[str, FeasibilityStatus] = {}

    for s in scenarios:
        name           = s.scenario_name
        is_compliant   = getattr(s, "is_compliant", True)
        comp_status    = getattr(s, "compliance_status", "")
        hs             = hydraulic_results.get(name) if hydraulic_results else None
        hs_status      = hs.overall_status if hs else "PASS"
        rem            = rem_by_base.get(name)
        rem_label      = rem.modified_scenario.scenario_name if (rem and rem.modified_scenario) else None

        # ── Determine unified status ──────────────────────────────────────
        if is_compliant and hs_status == "PASS":
            status  = FEASIBILITY_PASS
            c_gate  = "Met"
            h_gate  = "PASS"
            penalty = 0.0
            reason  = "Meets all effluent targets and passes hydraulic stress testing."
            note    = ""

        elif is_compliant and hs_status == "WARNING":
            status  = FEASIBILITY_CONDITIONAL
            c_gate  = "Met"
            h_gate  = "WARNING"
            penalty = 10.0
            reason  = ("Meets effluent targets. Hydraulic check warns at peak flow — "
                       "confirm with site-specific hydraulic modelling.")
            note    = hs.narrative if hs else ""

        elif is_compliant and hs_status == "FAIL":
            if rem and rem.feasible:
                status  = FEASIBILITY_CONDITIONAL
                c_gate  = "Met"
                h_gate  = "FAIL → fix available"
                penalty = 10.0
                reason  = (f"Meets effluent targets but fails hydraulic check at peak flow. "
                           f"Remediation available: {rem.fix_description[:60]}.")
                note    = rem.fix_description
            else:
                status  = FEASIBILITY_FAIL
                c_gate  = "Met"
                h_gate  = "FAIL — no fix"
                penalty = 0.0   # excluded entirely
                reason  = ("Meets effluent targets but fails hydraulic check. "
                           "No standard remediation available — specialist redesign required.")
                note    = ""

        elif not is_compliant:
            if rem and rem.feasible:
                status  = FEASIBILITY_CONDITIONAL
                c_gate  = "Requires intervention"
                h_gate  = hs_status
                penalty = 10.0
                reason  = (f"Does not meet effluent targets as modelled. "
                           f"Compliance achievable with: {rem.fix_description[:60]}.")
                note    = rem.fix_description
            else:
                status  = FEASIBILITY_FAIL
                c_gate  = "Failed"
                h_gate  = hs_status
                penalty = 0.0
                reason  = ("Does not meet effluent targets as modelled. "
                           "No standard remediation available.")
                note    = ""
        else:
            status  = FEASIBILITY_PASS
            c_gate  = "Met"
            h_gate  = hs_status
            penalty = 0.0
            reason  = "Engineering feasibility confirmed."
            note    = ""

        results[name] = FeasibilityStatus(
            scenario_name      = name,
            status             = status,
            compliance_gate    = c_gate,
            hydraulic_gate     = h_gate,
            remediation_label  = rem_label,
            confidence_penalty = penalty,
            rationale          = reason,
            intervention_note  = note,
        )

    return results


def apply_confidence_penalties(
    scored_options:    List[Any],        # List[ScoredOption] from ScoringEngine
    feasibility:       Dict[str, FeasibilityStatus],
) -> List[Any]:
    """
    Apply confidence penalties to scored options based on feasibility status.
    Returns the same list with .total_score adjusted.

    This is applied AFTER normalisation — it is a transparent penalty,
    not a distortion of the normalisation. The adjustment is shown in the
    report alongside the base score so reviewers can see both values.
    """
    for opt in scored_options:
        fs = feasibility.get(opt.scenario_name)
        if fs and fs.confidence_penalty > 0 and opt.is_eligible:
            # Store original for transparency
            opt.base_score     = opt.total_score
            opt.confidence_adj = -fs.confidence_penalty
            opt.total_score    = round(opt.total_score - fs.confidence_penalty, 1)
    return scored_options


# ── One ranking procedure for every weight profile ────────────────────────────

SUPERSEDED_PREFIX = "Fails the peak flow check as configured"


def restate_ranking(result: Any, fixed: List[Any]) -> None:
    """
    Rewrite the ranking statement after the feasibility gate, so the text quotes
    the same scores and the same preferred option as the score table.
    """
    eligible = sorted([o for o in result.scored_options if o.is_eligible], key=lambda o: -o.total_score)
    for i, o in enumerate(eligible):
        o.rank = i + 1
    for o in result.scored_options:
        if not o.is_eligible:
            o.rank = 0
    result.preferred = eligible[0] if eligible else None
    result.runner_up = eligible[1] if len(eligible) > 1 else None
    result.excluded = [o for o in result.scored_options if not o.is_eligible]
    result.scored_options = eligible + result.excluded
    pref, ru = result.preferred, result.runner_up
    if not pref:
        result.close_decision = False
        result.recommendation = "No option passes the compliance and feasibility gates."
        result.trade_off = ""
        return
    fixed_names = {f.scenario_name for f in (fixed or [])}
    text = f"{pref.scenario_name} is preferred on weighted score ({pref.total_score:.1f}/100)"
    if pref.scenario_name in fixed_names:
        text += ", as modified to pass the peak flow check"
    if not ru:
        result.close_decision = False
        result.recommendation = text + ". It is the only eligible option."
        result.trade_off = ""
        return
    gap = abs(pref.total_score - ru.total_score)
    threshold = max(8.0, pref.total_score * 0.15)
    result.close_decision = gap <= threshold
    result.close_decision_threshold = round(threshold, 1)
    text += f", ahead of {ru.scenario_name} ({ru.total_score:.1f}/100)."
    if result.close_decision:
        text = (f"{pref.scenario_name} ({pref.total_score:.1f}/100) and {ru.scenario_name} "
                f"({ru.total_score:.1f}/100) are co-shortlisted"
                + (f". {pref.scenario_name} is as modified to pass the peak flow check"
                   if pref.scenario_name in fixed_names else "")
                + f". The gap of {gap:.1f} points is within concept-stage uncertainty, so neither is "
                  "preferred on score and both should be carried forward.")
        result.trade_off = (f"{ru.scenario_name} is a valid alternative: the score difference "
                            "does not justify excluding it at concept stage.")
    else:
        result.trade_off = ""
    result.recommendation = text


def score_with_feasibility(
    engine:        Any,
    scenarios:     List[Any],
    weight_profile: Any,
    hydraulic:     Dict[str, Any],
    remediations:  List[Any],
    feasibility:   Dict[str, FeasibilityStatus],
    custom_weights: Any = None,
) -> Any:
    """
    Score the options under one weight profile and apply the compliance and
    feasibility gates. Every profile (balanced, low carbon, custom) is ranked by
    this one function, so no profile can prefer an option another has ruled out.

      1. Options that fail their effluent targets are excluded.
      2. Options with feasibility FAIL are excluded.
      3. An option that fails the peak flow check and has a modified version is
         excluded as configured: the modified version stands in the field for it.
      4. Remaining options with a hydraulic warning carry the confidence penalty.
         A modified version that was recalculated is tested like any other option;
         one that could not be recalculated carries a 5 point penalty.
    """
    from core.decision.compliance import compliance_map_for
    from core.engineering.hydraulic_stress import run_all_hydraulic_stress

    fixed = [r.modified_scenario for r in (remediations or []) if r.feasible and r.modified_scenario]
    superseded = {r.scenario_name: r.modified_scenario.scenario_name
                  for r in (remediations or []) if r.feasible and r.modified_scenario
                  and (hydraulic or {}).get(r.scenario_name) is not None
                  and hydraulic[r.scenario_name].overall_status == "FAIL"}
    all_scenarios = list(scenarios) + fixed
    result = engine.score(all_scenarios, weight_profile=weight_profile, custom_weights=custom_weights,
                          compliance_map=compliance_map_for(all_scenarios))

    statuses: Dict[str, Any] = dict(feasibility or {})
    recalculated = [f for f in fixed if getattr(f, "quantities_recalculated", False)]
    if recalculated:
        peak = next((h.peak_flow_factor for h in (hydraulic or {}).values()), 1.5)
        fixed_hs = run_all_hydraulic_stress(recalculated, peak)
        statuses.update(compute_feasibility(recalculated, fixed_hs, []))
        result.fixed_hydraulic = fixed_hs
    for f in fixed:
        if f.scenario_name not in statuses:
            statuses[f.scenario_name] = FeasibilityStatus(
                scenario_name=f.scenario_name, status=FEASIBILITY_CONDITIONAL, compliance_gate="Met",
                hydraulic_gate="Fix not recalculated", remediation_label=None, confidence_penalty=5.0,
                rationale="Modified to pass the peak flow check; the modification is not recalculated.",
                intervention_note="")

    for opt in result.scored_options:
        fs = statuses.get(opt.scenario_name)
        if fs is not None and fs.status == FEASIBILITY_FAIL:
            if opt.is_eligible or not opt.excluded_reason:
                opt.excluded_reason = "Engineering Feasibility: FAIL"
            opt.is_eligible = False
        elif opt.scenario_name in superseded and opt.is_eligible:
            opt.is_eligible = False
            opt.excluded_reason = f"{SUPERSEDED_PREFIX}. Carried forward as {superseded[opt.scenario_name]}"
    apply_confidence_penalties(result.scored_options, statuses)
    result.feasibility_statuses = statuses
    restate_ranking(result, fixed)
    return result
