"""
AquaPoint Reasoning Engine — Tier 1–4 Scoring Framework
Comparative scoring of viable treatment archetypes.

Tier 1: Compliance / safety (pass/fail)
Tier 2: Robustness and reliability (weighted, high influence)
Tier 3: Resource and environmental performance
Tier 4: Cost and flexibility
"""

from dataclasses import dataclass, field
from .archetypes import ARCHETYPES, ArchetypeSelectionResult
from .lrv import LRVResult, get_lrv_for_archetype
from .residuals import ResidualsResult
from .classifier import SourceWaterInputs


@dataclass
class ArchetypeScore:
    archetype_key: str = ""
    archetype_label: str = ""

    # Tier 1
    tier1_pass: bool = True
    tier1_issues: list = field(default_factory=list)

    # Tier 2 (0–10 each)
    variability_robustness: float = 0.0
    barrier_redundancy: float = 0.0
    event_response: float = 0.0
    operability: float = 0.0
    tier2_score: float = 0.0

    # Tier 3 (0–10 each)
    chemical_demand: float = 0.0
    energy_demand: float = 0.0
    residuals_burden: float = 0.0
    footprint: float = 0.0
    tier3_score: float = 0.0

    # Tier 4 (0–10 each)
    capex: float = 0.0
    opex: float = 0.0
    expandability: float = 0.0
    delivery_risk: float = 0.0
    tier4_score: float = 0.0

    # Overall (not used to override Tier 1)
    overall_score: float = 0.0
    recommendation_strength: str = ""  # strong / moderate / conditional / not_recommended


# ─── Scoring Tables ───────────────────────────────────────────────────────────

# Operability (lower = more complex = lower score)
OPERABILITY_SCORES = {
    "Low complexity — few moving parts, simple chemical programme": 9,
    "Moderate — requires coagulant control, sludge management": 7,
    "Moderate-high — mechanical systems require more maintenance": 6,
    "Moderate — pressurisation system, float removal": 6,
    "Moderate — biological system management required": 6,
    "High complexity — lime slaking, multiple pH control points, sludge handling": 3,
    "High — ozone system management, media monitoring, H₂O₂ if AOP": 4,
    "High — membrane integrity, CIP systems, concentrate management": 4,
    "Variable — depends on specific contaminant train": 5,
}

# Energy class scores (high energy = lower score)
ENERGY_SCORES = {
    "low": 9, "low_moderate": 7, "moderate": 6,
    "moderate_high": 4, "high": 3, "variable": 5,
}

# Chemical class scores
CHEMICAL_SCORES = {
    "low": 9, "moderate": 6, "moderate_high": 4, "high": 3, "variable": 5,
}

# Footprint scores (high footprint = lower score)
FOOTPRINT_SCORES = {
    "very_low": 10, "low_moderate": 8, "low": 9, "moderate": 6, "high": 4, "very_high": 2,
}

# Residuals complexity scores
RESIDUALS_SCORES = {
    "low": 9, "moderate": 6, "high": 3, "very_high": 1,
}

# Softening-specific residuals penalty — lime sludge is uniquely burdensome
# and requires explicit additional penalty beyond generic very_high rating
SOFTENING_RESIDUALS_PENALTY = 2  # Additional deduction from residuals_burden score

# Variability robustness (how well the archetype handles raw water variability)
VARIABILITY_ROBUSTNESS = {
    "A": 3,   # Direct filtration very sensitive to variability
    "B": 8,   # Conventional sedimentation — proven workhorse
    "C": 7,   # Densadeg — comparable, needs its sludge inventory
    "J": 7,   # Actiflo — held level with Densadeg until the two are separated on evidence
    "D": 8,   # DAF — robust for algae/NOM but higher energy
    "K": 8,   # DAFF — the DAF source fit applies
    "E": 7,   # Enhanced coagulation — good but chemical-dependent
    "F": 6,   # Softening — robust for hardness but less so for variability
    "G": 6,   # Ozone+BAC — relies on upstream treatment being adequate
    "H": 7,   # Membrane — absolute barrier, but fouling risk in events
    "I": 5,   # Contaminant-specific — depends on primary train
}

# Event response (how quickly/safely the system responds to acute events)
EVENT_RESPONSE = {
    "A": 2,   # Very limited — filter overload risk
    "B": 7,   # Good — sedimentation provides buffer
    "C": 7,
    "J": 7,
    "D": 8,   # DAF responds well to algal events
    "K": 8,   # DAFF — the DAF source fit applies, less one point off a normal solids load
    "E": 6,
    "F": 5,
    "G": 5,   # Ozone needs upstream clarification to function
    "H": 6,   # Membrane — physically robust but fouling events possible
    "I": 5,
}

# Barrier redundancy
BARRIER_REDUNDANCY = {
    "A": 3,   # Single main barrier — filter only
    "B": 7,
    "C": 7,
    "J": 7,
    "D": 8,   # DAF + filtration + disinfection
    "K": 7,   # DAFF — flotation and filtration share a cell, so a fault in one takes out both
    "E": 7,
    "F": 5,   # Good hardness removal but fewer pathogen barriers
    "G": 8,   # Multiple barriers including advanced oxidation
    "H": 9,   # Multiple validated membrane barriers
    "I": 5,
}

# Capital cost relative scores (low CAPEX = high score)
CAPEX_SCORES = {
    "A": 9, "B": 5, "C": 6, "D": 6, "E": 5, "F": 4, "G": 5, "H": 4, "I": 6, "J": 6, "K": 6,
}

# Expandability
EXPANDABILITY_SCORES = {
    "A": 7, "B": 5, "C": 8, "D": 7, "E": 6, "F": 4, "G": 7, "H": 6, "I": 5, "J": 8, "K": 7,
}

# Delivery risk (technology maturity, supply chain)
DELIVERY_RISK_SCORES = {
    "A": 9, "B": 9, "C": 7, "D": 8, "E": 8, "F": 7, "G": 6, "H": 6, "I": 6, "J": 7, "K": 7,
}


# DAF source fit. The table values for DAF (8 and 8) describe algae and NOM
# waters, where flotation has its advantage. Turbidity alone does not decide the
# matter, so the score reads four things from the source water:
#   what makes the particles float   algae, cyanobacteria, high TOC, high colour
#   how heavy the solids load is      95th percentile turbidity
#   how long it lasts                 median turbidity: a high median is a
#                                     sustained load, a high 95th percentile on a
#                                     low median is an event
# Particle density and the mineral share of the solids are not inputs; where the
# load is high the assessment flags them for treatability testing.
DAF_TURBIDITY_COMFORT_NTU = 50.0    # above this, flotation is working outside its usual range
DAF_TURBIDITY_LIMIT_NTU = 100.0     # above this, sedimentation is the indicated clarifier
DAF_COLOUR_DRIVER_HU = 40.0
DAF_TOC_DRIVER_MG_L = 8.0

# (variability robustness, event response) by solids load and flotation driver
DAF_FIT = {
    ("normal", True): (8, 8),      ("normal", False): (7, 6),
    ("elevated", True): (7, 6),    ("elevated", False): (5, 4),
    ("high", True): (5, 4),        ("high", False): (3, 3),
    ("sustained", True): (3, 3),   ("sustained", False): (3, 3),
}


# How the criteria combine. Tier 1 is a gate: an option that fails it scores zero.
TIER2_WEIGHTS = {"variability_robustness": 0.35, "event_response": 0.25, "barrier_redundancy": 0.25, "operability": 0.15}
TIER3_WEIGHTS = {"energy_demand": 0.25, "chemical_demand": 0.25, "residuals_burden": 0.30, "footprint": 0.20}
TIER4_WEIGHTS = {"capex": 0.35, "opex": 0.30, "expandability": 0.15, "delivery_risk": 0.20}
OVERALL_WEIGHTS = {"tier2": 0.50, "tier3": 0.30, "tier4": 0.20}
STRENGTH_THRESHOLDS = {"strong": 7.5, "moderate": 6.0, "conditional": 4.5}

# DAF is housed in a building over the cells; Densadeg and Actiflo are not.
DAF_BUILDING_FOOTPRINT_PENALTY = 1
# DAFF is housed too, but one structure replaces the DAF cells and the filter block,
# which offsets the building: it carries no footprint penalty.
DAFF_COMBINED_STRUCTURE_CREDIT = 1
# Nothing sits between flotation and the bed in a DAFF cell: off a normal solids load
# its event response is one point below DAF's.
DAFF_EVENT_PENALTY = 1


def daff_source_fit(inputs: "SourceWaterInputs") -> tuple:
    """(variability robustness, event response) for DAFF: DAF's fit, less the event penalty off a normal load."""
    variability, event = daf_source_fit(inputs)
    if daf_solids_load(inputs) != "normal":
        event = max(1, event - DAFF_EVENT_PENALTY)
    return variability, event

# Densadeg (C) and Actiflo (J) score level with DAF on algae inside their range.
HIGH_RATE_CLARIFIERS = ("C", "J")
HIGH_RATE_CLARIFIER_ALGAE_LIMIT = 200_000    # cells/mL


def has_algae(inputs: SourceWaterInputs) -> bool:
    return (inputs.algae_risk in ("moderate", "high", "confirmed_bloom")
            or getattr(inputs, "cyanobacteria_confirmed", False))


def high_rate_clarifier_source_fit(key: str, inputs: SourceWaterInputs) -> tuple:
    """
    (variability robustness, event response) for Densadeg or Actiflo. On an algae water inside
    200,000 cells/mL they take DAF's algae values, so the three are level on algae; turbidity
    does not reduce them, as it does DAF. Otherwise their own table values apply.
    """
    own = (VARIABILITY_ROBUSTNESS[key], EVENT_RESPONSE[key])
    if has_algae(inputs) and inputs.algal_cells_per_ml <= HIGH_RATE_CLARIFIER_ALGAE_LIMIT:
        return max(own[0], VARIABILITY_ROBUSTNESS["D"]), max(own[1], EVENT_RESPONSE["D"])
    return own


def daf_has_flotation_driver(inputs: SourceWaterInputs) -> bool:
    return (inputs.algae_risk in ("moderate", "high", "confirmed_bloom")
            or getattr(inputs, "cyanobacteria_confirmed", False)
            or inputs.toc_median_mg_l > DAF_TOC_DRIVER_MG_L
            or getattr(inputs, "colour_median_hu", 0.0) > DAF_COLOUR_DRIVER_HU)


def daf_solids_load(inputs: SourceWaterInputs) -> str:
    """normal, elevated, high (event load above the limit) or sustained (usual load above the comfort level)."""
    if inputs.turbidity_median_ntu > DAF_TURBIDITY_COMFORT_NTU:
        return "sustained"
    if inputs.turbidity_p95_ntu > DAF_TURBIDITY_LIMIT_NTU:
        return "high"
    if inputs.turbidity_p95_ntu > DAF_TURBIDITY_COMFORT_NTU:
        return "elevated"
    return "normal"


def daf_source_fit(inputs: SourceWaterInputs) -> tuple:
    """(variability robustness, event response) for DAF on this source, each 1 to 10."""
    return DAF_FIT[(daf_solids_load(inputs), daf_has_flotation_driver(inputs))]


# ─── Tier 1 Assessment ────────────────────────────────────────────────────────

def _assess_tier1(archetype_key: str, inputs: SourceWaterInputs,
                  lrv_result: LRVResult) -> tuple:
    """Returns (pass: bool, issues: list)."""
    issues = []

    # LRV deficit
    for pathogen in ["protozoa", "bacteria", "virus"]:
        if lrv_result.gap_high.get(pathogen, 0) > 0:
            issues.append(
                f"LRV deficit for {pathogen}: maximum achievable {lrv_result.total_credited_high.get(pathogen, 0):.1f} log "
                f"vs. required {lrv_result.required.get(pathogen, 0):.1f} log."
            )

    # No primary disinfection
    da = lrv_result.disinfection_assessment
    if not da.get("primary_disinfection"):
        issues.append("No primary disinfection barrier in archetype default train.")

    # No protozoan inactivation barrier
    if not da.get("protozoan_inactivation_barrier"):
        issues.append("No validated protozoan inactivation barrier (UV or ozone). Chlorine alone is insufficient for Cryptosporidium.")

    # Direct filtration with variability
    if archetype_key == "A" and inputs.variability_class in ["high", "extreme"]:
        issues.append("Direct filtration is not appropriate for high-variability source water.")

    # Ozone without cell removal for cyanobacteria
    if archetype_key == "G" and inputs.cyanobacteria_confirmed:
        issues.append(
            "Archetype G (ozone) requires clarification upstream to remove cyanobacterial cells before oxidation. "
            "Train must include cell removal before ozone contact."
        )

    return len(issues) == 0, issues


# ─── Main Scoring Function ────────────────────────────────────────────────────

def score_archetypes(
    viable_archetypes: list,    # list of ArchetypeAssessment
    inputs: SourceWaterInputs,
    residuals_assessments: dict,   # archetype_key → ResidualsResult
    required_lrv: dict,
) -> list:
    """
    Score all viable archetypes. Returns list of ArchetypeScore, sorted by overall score.
    """
    scores = []

    for aa in viable_archetypes:
        key = aa.key
        arch_data = ARCHETYPES.get(key, {})
        s = ArchetypeScore(archetype_key=key, archetype_label=aa.label)

        # LRV
        _fw = ({"framework": "adwg", "filter_monitoring": getattr(inputs, "filter_turbidity_monitoring", "individual_online")}
               if getattr(inputs, "adwg_source_category", 0) in (1, 2, 3, 4) and inputs.treatment_objective != "recycled"
               else {})
        lrv_result = get_lrv_for_archetype(key, required_lrv, **_fw)

        # Tier 1
        s.tier1_pass, s.tier1_issues = _assess_tier1(key, inputs, lrv_result)

        # Tier 2
        s.variability_robustness = VARIABILITY_ROBUSTNESS.get(key, 5)
        s.event_response = EVENT_RESPONSE.get(key, 5)
        if key == "D":
            s.variability_robustness, s.event_response = daf_source_fit(inputs)
        elif key == "K":
            s.variability_robustness, s.event_response = daff_source_fit(inputs)
        elif key in HIGH_RATE_CLARIFIERS:
            s.variability_robustness, s.event_response = high_rate_clarifier_source_fit(key, inputs)
        s.barrier_redundancy = BARRIER_REDUNDANCY.get(key, 5)
        s.operability = OPERABILITY_SCORES.get(arch_data.get("operability", ""), 5)
        # Scale operability for remote/small sites
        if inputs.remote_operation and s.operability < 7:
            s.operability = max(1, s.operability - 2)

        s.tier2_score = round(
            sum(getattr(s, k) * w for k, w in TIER2_WEIGHTS.items()), 1
        )

        # Tier 3
        s.energy_demand = ENERGY_SCORES.get(arch_data.get("energy_class", "moderate"), 5)
        s.chemical_demand = CHEMICAL_SCORES.get(arch_data.get("chemical_class", "moderate"), 5)
        s.footprint = FOOTPRINT_SCORES.get(arch_data.get("footprint_class", "moderate"), 5)
        if key == "D":
            s.footprint = max(1, s.footprint - DAF_BUILDING_FOOTPRINT_PENALTY)
        elif key == "K":
            s.footprint = max(1, s.footprint - DAF_BUILDING_FOOTPRINT_PENALTY + DAFF_COMBINED_STRUCTURE_CREDIT)
        residuals = residuals_assessments.get(key)
        s.residuals_burden = RESIDUALS_SCORES.get(
            residuals.complexity_rating if residuals else "moderate", 5
        )
        # Heavy penalty for classified wastes
        if residuals and residuals.classified_waste_streams:
            s.residuals_burden = max(1, s.residuals_burden - 2)
        # Additional penalty for softening — lime sludge volume/dewaterability is uniquely burdensome
        if key == "F":
            s.residuals_burden = max(1, s.residuals_burden - SOFTENING_RESIDUALS_PENALTY)

        s.tier3_score = round(
            sum(getattr(s, k) * w for k, w in TIER3_WEIGHTS.items()), 1
        )

        # Tier 4
        s.capex = CAPEX_SCORES.get(key, 5)
        s.opex = max(1, 10 - (10 - s.energy_demand) // 2 - (10 - s.chemical_demand) // 2)
        s.expandability = EXPANDABILITY_SCORES.get(key, 5)
        s.delivery_risk = DELIVERY_RISK_SCORES.get(key, 7)

        from core.costing.cost_mode import costs_enabled
        if costs_enabled():
            s.tier4_score = round(
                sum(getattr(s, k) * w for k, w in TIER4_WEIGHTS.items()), 1
            )
        else:
            # Costs off: tier 4 is expandability and delivery risk only, in their
            # original 15:20 proportion.
            s.tier4_score = round(
                (s.expandability * TIER4_WEIGHTS["expandability"] + s.delivery_risk * TIER4_WEIGHTS["delivery_risk"])
                / (TIER4_WEIGHTS["expandability"] + TIER4_WEIGHTS["delivery_risk"]), 1
            )

        # Overall (Tier 1 gates, then weighted Tier 2–4)
        if not s.tier1_pass:
            s.overall_score = 0.0
            s.recommendation_strength = "not_recommended"
        else:
            s.overall_score = round(
                s.tier2_score * OVERALL_WEIGHTS["tier2"] + s.tier3_score * OVERALL_WEIGHTS["tier3"]
                + s.tier4_score * OVERALL_WEIGHTS["tier4"],
                1
            )
            if s.overall_score >= STRENGTH_THRESHOLDS["strong"]:
                s.recommendation_strength = "strong"
            elif s.overall_score >= STRENGTH_THRESHOLDS["moderate"]:
                s.recommendation_strength = "moderate"
            elif s.overall_score >= STRENGTH_THRESHOLDS["conditional"]:
                s.recommendation_strength = "conditional"
            else:
                s.recommendation_strength = "not_recommended"

        scores.append(s)

    # Sort: Tier 1 pass first, then by overall score
    scores.sort(key=lambda x: (0 if x.tier1_pass else 1, -x.overall_score))
    return scores
