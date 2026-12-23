"""
apps/wastewater_app/waterpoint_mob.py

MOB Intensified SBR WaterPoint Model
miGRATE™ migrating biofilm carriers + inDENSE® gravimetric selection.

Activated when wp.mob_enabled == True (technology_code == "migrate_indense").

This is a process-intensified hybrid biomass system:
  - Existing SBR tanks retained (no new reactor volume)
  - Capacity increase via biofilm carriers (miGRATE) and densified sludge (inDENSE)
  - Three interacting biomass domains: suspended growth, biofilm, densified AS

Design anchors from Lang Lang STP process modelling report:
  - ADWF 2.50 MLD, PWWF 4.82 MLD
  - 2 × SBRs, 840 m³ each, 191 m³ fill volume each
  - Normal cycle 3.0 hr, Storm cycle 2.5 hr
  - miGRATE: 3.34 mm carriers, 1.3% fill, 228 m²/m³ added surface area
  - inDENSE: 35 psig, overflow WAS 70–80% flow / 60–65% solids

All functions are pure — no Streamlit, no I/O, no side effects.
"""
from __future__ import annotations
from core.costing.cost_mode import costs_enabled

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

# ── Constants ──────────────────────────────────────────────────────────────────

# Lang Lang defaults
_LL_ADWF_MLD         = 2.50
_LL_PWWF_MLD         = 4.82
_LL_SBR_COUNT        = 2
_LL_SBR_VOL_M3       = 840.0
_LL_FILL_VOL_M3      = 191.0
_LL_CYCLE_NORMAL_HR  = 3.0
_LL_CYCLE_STORM_HR   = 2.5

# Throughput thresholds (utilisation fractions)
_TIGHTEN_UTIL = 0.80
_FRAGILE_UTIL = 0.92
_FAIL_UTIL    = 1.00


# ── Result dataclass ───────────────────────────────────────────────────────────

@dataclass
class MOBStressResult:
    """Output from the MOB intensified SBR stress model."""
    domains:                List[Tuple[str, float, str]] = field(default_factory=list)
    # Key computed values
    throughput_util:        float = 0.0    # daily throughput / intensified capacity
    intensified_capacity_mld: float = 0.0
    normal_capacity_mld:    float = 0.0
    storm_capacity_mld:     float = 0.0
    storm_cycle_required:   bool  = False  # adj_flow > normal capacity
    migrate_active:         bool  = False
    indense_active:         bool  = False
    selector_operational:   bool  = True
    upgrade_stage:          str   = "none"  # none|indense_only|migrate_only|full_mob
    cycle_compression_risk: bool  = False   # cycle < 4h without inDENSE
    solids_carryover_risk:  bool  = False   # high MLSS + rising load, no settling
    # State
    state:      str = "Stable"
    rate:       str = "Stable"
    t2b:        str = "> 5 years"
    proximity:  float = 0.0   # uncapped
    confidence: str = "Medium"
    rationale:  str = ""
    primary_constraint: str = ""


@dataclass
class MOBFailureMode:
    title:       str
    description: str
    severity:    str   # Low / Medium / High


# ── Main MOB stress function ───────────────────────────────────────────────────

def calculate_mob_stress(wp) -> MOBStressResult:
    """
    Calculate system stress for a MOB intensified SBR plant.

    Parameters
    ----------
    wp : WaterPointInput with mob_enabled=True

    Returns
    -------
    MOBStressResult
    """
    result = MOBStressResult()

    # ── Pull inputs with safe defaults ────────────────────────────────────────
    base_flow    = wp.average_flow_mld or _LL_ADWF_MLD
    adj_flow     = wp.flow_adjusted_flow_mld or base_flow
    flow_ratio   = adj_flow / base_flow if base_flow > 0 else 1.0
    fst          = wp.flow_scenario_type or ""

    sbr_count    = getattr(wp, "sbr_count", None) or _LL_SBR_COUNT
    fill_vol_m3  = getattr(wp, "sbr_fill_volume_m3", None) or _LL_FILL_VOL_M3
    sbr_vol_m3   = getattr(wp, "sbr_volume_m3", None) or _LL_SBR_VOL_M3

    cycle_normal = getattr(wp, "cycle_time_normal_hr", None) or _LL_CYCLE_NORMAL_HR
    cycle_storm  = getattr(wp, "cycle_time_storm_hr",  None) or _LL_CYCLE_STORM_HR

    migrate_on   = getattr(wp, "migrate_enabled", False)
    indense_on   = getattr(wp, "indense_enabled", False)
    selector_ok  = getattr(wp, "selector_operational", True)
    screening_ok = getattr(wp, "carrier_screening_available", True)

    result.migrate_active      = migrate_on
    result.indense_active      = indense_on
    result.selector_operational= selector_ok

    # V2: Upgrade stage — determines dependency and rationale logic
    if migrate_on and indense_on:    stage = "full_mob"
    elif indense_on:                 stage = "indense_only"
    elif migrate_on:                 stage = "migrate_only"
    else:                            stage = "none"
    result.upgrade_stage = stage

    # V2: Cycle compression risk — cycle < 4h without inDENSE
    result.cycle_compression_risk = (cycle_normal < 4.0 and not indense_on)

    # V2: Solids carry-over risk proxy
    mlss_val   = getattr(wp, "mlss_mgL", None) or 0.0
    result.solids_carryover_risk = (
        not indense_on and (mlss_val > 4000 or flow_ratio > 1.2)
    )


    # ── Domain A: Cycle throughput — ADWF-anchored (Patch 1) ──────────────
    # util = flow_ratio / intensification_factor (ADWF-normalised)
    # Intensification factors: baseline=1.0 | miGRATE-only=1.3 | full MOB=2.0
    # State mapping: <0.80 Stable | 0.80-1.00 Tightening | 1.00-1.20 Fragile | >1.20 Failure Risk
    if indense_on and selector_ok:
        intensification_factor = 2.0   # full MOB: conservative calibration
    elif migrate_on and not indense_on:
        intensification_factor = 2.0   # miGRATE only: biofilm adds capacity; settling governs via domain B
    else:
        intensification_factor = 1.0   # baseline SBR, no intensification

    throughput_util = flow_ratio / intensification_factor
    result.throughput_util = round(throughput_util, 3)

    # Retain cycle capacity fields for reference / UI compatibility (legacy)
    fills_normal = 24.0 / cycle_normal
    fills_storm  = 24.0 / cycle_storm
    cap_normal_mld = fill_vol_m3 * sbr_count * fills_normal / 1000.0
    cap_storm_mld  = fill_vol_m3 * sbr_count * fills_storm  / 1000.0
    cap_intensified_mld = base_flow * intensification_factor   # ADWF x factor
    result.normal_capacity_mld     = round(cap_normal_mld, 2)
    result.storm_capacity_mld      = round(cap_storm_mld, 2)
    result.intensified_capacity_mld= round(cap_intensified_mld, 2)
    storm_required = adj_flow > cap_normal_mld
    result.storm_cycle_required    = storm_required

    detail_thru = (
        f"flow_ratio {flow_ratio:.2f}× ADWF "
        f"÷ intensification_factor {intensification_factor:.1f} "
        f"= util {throughput_util:.2f} "
        f"(ADWF {base_flow:.2f} MLD → intensified envelope {cap_intensified_mld:.2f} MLD)"
    )
    result.domains.append(("Cycle throughput", throughput_util, detail_thru))

    # ── Domain B: Settling / solids retention ─────────────────────────────────
    # inDENSE = strong settling improvement; miGRATE alone = minimal SVI improvement
    if indense_on and selector_ok:
        settling_util = 0.35   # well-controlled: low stress
    elif indense_on and not selector_ok:
        settling_util = 0.75   # selector down: reduced benefit
    elif migrate_on and not indense_on:
        settling_util = 0.65   # miGRATE only: modest, settling NOT consistently improved
    else:
        settling_util = 0.55   # baseline SBR (reasonable for well-operated plant)

    # Elevated flow increases settling stress
    if flow_ratio > 2.0:
        settling_util = min(1.2, settling_util + (flow_ratio - 1.0) * 0.15)
    elif flow_ratio > 1.5:
        settling_util = min(1.0, settling_util + (flow_ratio - 1.5) * 0.10)

    result.domains.append((
        "Settling / solids retention",
        settling_util,
        f"inDENSE={'on' if indense_on else 'off'} | "
        f"selector={'ok' if selector_ok else 'degraded'} | "
        f"flow {flow_ratio:.1f}x ADWF",
    ))

    # ── Domain C: Biofilm nitrification ───────────────────────────────────────
    # miGRATE carriers boost nitrification resilience
    if migrate_on and screening_ok:
        nit_util = max(0.20, 0.60 - 0.10 * flow_ratio)   # more resilient under load
    else:
        nit_util = max(0.30, 0.75 - 0.08 * flow_ratio)   # baseline SBR nitrification

    # Check effluent ammonia margin
    if wp.effluent_nh4_mg_l is not None and wp.nh4_target_mg_l is not None:
        margin = wp.nh4_target_mg_l - wp.effluent_nh4_mg_l
        if margin < 0.2:
            nit_util = max(nit_util, 0.90)
        elif margin < 0.5:
            nit_util = max(nit_util, 0.70)

    result.domains.append((
        "Biofilm nitrification resilience",
        nit_util,
        f"miGRATE={'on' if migrate_on else 'off'} | "
        f"screening={'ok' if screening_ok else 'risk'} | "
        f"flow {flow_ratio:.1f}x ADWF",
    ))

    # ── Domain D: Selector / inDENSE ─────────────────────────────────────────
    if indense_on:
        if selector_ok:
            sel_util = 0.30   # operational: low stress
        else:
            sel_util = 0.90   # selector down: near limit
    else:
        sel_util = 0.0    # no selector — not a stress domain
    if sel_util > 0:
        result.domains.append((
            "Selector / inDENSE operation",
            sel_util,
            f"pressure={'nominal' if selector_ok else 'degraded'} | "
            f"inDENSE={'active' if indense_on else 'absent'}",
        ))

    # ── Pick most constrained domain ──────────────────────────────────────────
    if not result.domains:
        result.state     = "Unknown"
        result.rationale = "Insufficient MOB data to assess system stress."
        result.confidence = "Low"
        return result

    dom_name, max_util, dom_detail = max(result.domains, key=lambda x: x[1])
    result.proximity = round(max_util * 100.0, 1)

    # ── State logic (updated thresholds for ADWF-anchored util) ──────────
    # Stable: util<0.80 | Tightening: 0.80–1.00 | Fragile: 1.00–1.20 | Failure Risk: >1.20
    if wp.flow_overflow_flag:
        state = "Failure Risk"
        rate  = "Accelerating"
        t2b   = "< 12 months — overflow active"
    elif throughput_util >= 1.20:
        state = "Failure Risk"
        rate  = "Accelerating"
        t2b   = "< 12 months — intensified capacity exceeded"
    elif (not selector_ok and indense_on) or throughput_util >= 1.00:
        state = "Fragile"
        rate  = "Accelerating"
        t2b   = "12–24 months"
    elif throughput_util >= 0.80:
        state = "Tightening"
        rate  = "Tightening"
        t2b   = "3–5 years"
    else:
        state = "Stable"
        rate  = "Stable"
        t2b   = "> 5 years"
    # Patch 1: wet-weather floor — never Stable at flow_ratio ≥ 2.0 in wet weather
    from apps.wastewater_app.flow_scenario_engine import SCENARIO_AWWF, SCENARIO_PWWF
    if flow_ratio >= 2.0 and fst in (SCENARIO_AWWF, SCENARIO_PWWF) and state == "Stable":
        state = "Tightening"
        rate  = "Tightening"
        t2b   = "3–5 years"
    if fst == SCENARIO_AWWF and not wp.flow_overflow_flag and state not in ("Failure Risk",):
        t2b = "Chronic planning condition — address within 1–3 year capital programme"


    # Patch 3: miGRATE-only state cap — settling still unresolved → cap at Tightening
    # This ensures B (miGRATE-only) reads as Tightening, not Stable.
    if migrate_on and not indense_on and state == "Stable":
        # Check if settling limitation is present (it always is in miGRATE-only)
        state = "Tightening"
        rate  = "Tightening"
        if t2b == "> 5 years":
            t2b = "3–5 years"

    result.state = state
    result.rate  = rate
    result.t2b   = t2b

    # ── Confidence ────────────────────────────────────────────────────────────
    missing  = len(wp.missing_fields) if wp.missing_fields else 0
    n_doms   = len(result.domains)
    if n_doms >= 3 and missing <= 1:
        result.confidence = "High"
    elif n_doms >= 2 or missing <= 3:
        result.confidence = "Medium"
    else:
        result.confidence = "Low"

    # ── Rationale ─────────────────────────────────────────────────────────────
    result.rationale = _mob_rationale(
        state, throughput_util, migrate_on, indense_on, selector_ok,
        storm_required, flow_ratio, stage
    )

    # Constraint label
    _label = f"{dom_name} ({dom_detail})"
    if flow_ratio >= 2.0:
        _label += f" | {round((flow_ratio-1)*100)}% above design average"
    result.primary_constraint = _label

    return result


def _mob_rationale(state, thru_util, migrate, indense, selector_ok,
                   storm, flow_ratio, stage="full_mob") -> str:
    """Generate rationale text using V2 upgrade-stage logic (Army Bay sequencing)."""
    stage_prefix = {
        "none":         "The baseline SBR is operating without process intensification.",
        "indense_only": ("inDENSE gravimetric selection has been installed, stabilising settling "
                         "and enabling shorter or more productive cycle operation. "
                         "Biological optimisation (miGRATE) is the next step."),
        "migrate_only": ("miGRATE biofilm carriers are improving nitrification resilience and "
                         "biological performance. However, miGRATE does not replace the need for "
                         "enhanced settling — inDENSE remains the settling prerequisite."),
        "full_mob":     ("The full MOB sequence (inDENSE settling stabilisation + miGRATE biological "
                         "optimisation) is in place. Capacity is being extended through process "
                         "intensification rather than additional tank volume."),
    }.get(stage, "")

    if state == "Stable":
        return (f"{stage_prefix} "
                f"Throughput utilisation {thru_util*100:.0f}% is within the intensified operating envelope. "
                "MOB can unlock practical throughput by improving settling and biology, "
                "but does not fully resolve extreme wet weather hydraulics.")
    if state == "Tightening":
        extra = " Storm cycle operation is now required." if storm else ""
        return (f"{stage_prefix}{extra} "
                f"Throughput at {thru_util*100:.0f}% of intensified capacity — margin is reducing. "
                "The practical upgrade sequence is: inDENSE first, then miGRATE, then cycle intensification.")
    if state == "Fragile":
        sel_note = " Selector underperformance is reducing the inDENSE benefit." if (indense and not selector_ok) else ""
        return (f"The plant is under pressure at {thru_util*100:.0f}% throughput utilisation.{sel_note} "
                f"{stage_prefix} "
                "Some flow attenuation or storage remains necessary under peak-day events.")
    # Failure Risk
    if flow_ratio > 2.0:
        return (f"Extreme hydraulic loading ({flow_ratio:.1f}× ADWF) has exceeded the intensified "
                "SBR envelope. Even with full MOB intensification, extreme peak wet weather "
                "requires balancing, storage, or attenuation — process intensification alone "
                "cannot resolve extreme hydraulic events.")
    return (f"Required throughput at {thru_util*100:.0f}% of intensified capacity. "
            f"{stage_prefix} Reliable compliance under current loading is no longer assured.")


# ── MOB failure modes ──────────────────────────────────────────────────────────

def detect_mob_failure_modes(wp, mob: MOBStressResult) -> List[MOBFailureMode]:
    """Return MOB-specific failure modes (technology-specific, no clarifier language)."""
    modes: List[MOBFailureMode] = []
    fst         = wp.flow_scenario_type or ""
    state       = mob.state
    tu          = mob.throughput_util
    base_flow   = wp.average_flow_mld or 1.0
    adj_flow    = wp.flow_adjusted_flow_mld or base_flow
    flow_ratio  = adj_flow / base_flow if base_flow > 0 else 1.0
    cycle_normal= getattr(wp, "cycle_time_normal_hr", None) or 3.0


    # 1. Cycle throughput saturation
    if tu >= 0.92:
        modes.append(MOBFailureMode(
            title="Cycle throughput saturation",
            description=(
                f"Required daily throughput ({tu*100:.0f}% of intensified capacity) "
                "is approaching or exceeding the intensified SBR cycle envelope. "
                "Further throughput increase risks treatment compliance and solids control."
            ),
            severity="High" if tu >= _FAIL_UTIL else "Medium",
        ))

    # 2. Selector underperformance
    if mob.indense_active and not mob.selector_operational:
        modes.append(MOBFailureMode(
            title="Selector underperformance",
            description=(
                "inDENSE selective wasting and return is not operating within design parameters. "
                "Dense biomass inventory may be eroding, reducing settling improvement "
                "and the capacity uplift attributed to inDENSE."
            ),
            severity="High",
        ))

    # 3. Settling capacity limitation
    # miGRATE alone — settling NOT consistently improved (Lang Lang finding)
    if mob.migrate_active and not mob.indense_active:
        modes.append(MOBFailureMode(
            title="Settling capacity limitation",
            description=(
                "miGRATE biofilm carriers are active but inDENSE gravimetric selection is absent. "
                "The Lang Lang process modelling report found that miGRATE alone does not "
                "consistently improve SVI. Settling and solids retention improvement "
                "cannot be assumed without inDENSE."
            ),
            severity="Medium",
        ))
    elif mob.indense_active and not mob.selector_operational and tu > 0.8:
        modes.append(MOBFailureMode(
            title="Settling capacity limitation",
            description=(
                "Selector underperformance means settling improvement from inDENSE "
                "is partially compromised. Solids retention is at risk under current loading."
            ),
            severity="Medium",
        ))

    # 4. Carrier retention / screening risk
    if mob.migrate_active and not getattr(wp, "carrier_screening_available", True):
        modes.append(MOBFailureMode(
            title="Carrier retention / screening risk",
            description=(
                "Carrier separation and retention performance may be insufficient. "
                "Loss of migrating media reduces biofilm contribution to nitrification "
                "and capacity, and may cause downstream screening issues."
            ),
            severity="High",
        ))

    # 5. Nitrification resilience under load
    if not mob.migrate_active and tu > 0.85:
        modes.append(MOBFailureMode(
            title="Nitrification resilience under load",
            description=(
                "Ammonia oxidation capacity is under pressure without biofilm augmentation. "
                "miGRATE carriers have not been activated to supplement suspended growth "
                "nitrification resilience."
            ),
            severity="Medium",
        ))
    elif mob.migrate_active and tu > 0.95:
        modes.append(MOBFailureMode(
            title="Nitrification resilience under load",
            description=(
                "Even with miGRATE biofilm augmentation, ammonia oxidation capacity "
                "is under extreme throughput pressure. "
                "Ammonia compliance risk is elevated."
            ),
            severity="High",
        ))

    # 6. Wet weather cycle compression
    from apps.wastewater_app.flow_scenario_engine import SCENARIO_AWWF, SCENARIO_PWWF
    if fst in (SCENARIO_AWWF, SCENARIO_PWWF) and mob.storm_cycle_required:
        ww_dur = wp.flow_wet_weather_duration_hr or 0.0
        modes.append(MOBFailureMode(
            title="Wet weather cycle compression",
            description=(
                f"Storm operation ({_LL_CYCLE_STORM_HR:.1f}h cycle) is compressing react, settle, "
                f"and decant timing. Sustained compression ({ww_dur:.0f}h) reduces treatment "
                "stability and increases risk of solids carryover."
            ),
            severity="Medium" if tu < _FAIL_UTIL else "High",
        ))

    # 7. High TP trimming dependency
    if wp.effluent_tp_mg_l is not None and wp.tp_target_mg_l is not None:
        if wp.effluent_tp_mg_l > wp.tp_target_mg_l * 0.8:
            modes.append(MOBFailureMode(
                title="High TP trimming dependency",
                description=(
                    f"Effluent TP {wp.effluent_tp_mg_l:.2f} mg/L is approaching the "
                    f"target ({wp.tp_target_mg_l:.2f} mg/L). "
                    "Chemical phosphorus trimming remains critical under intensified operation. "
                    "Optimise DO and carbon partitioning to reduce dependency."
                ),
                severity="Medium",
            ))

    # 8. DO / aeration limitation
    if wp.o2_demand_kg_day and wp.aeration_kwh_day:
        blower_kw = (wp.aeration_kwh_day / 24) * 1.30
        max_o2    = blower_kw * 1.8 * 24
        if max_o2 > 0 and wp.o2_demand_kg_day / max_o2 > 0.85:
            modes.append(MOBFailureMode(
                title="DO / aeration optimisation limitation",
                description=(
                    "Oxygen delivery is approaching blower capacity. "
                    "This limits nutrient removal optimisation and intensified performance. "
                    "Aeration control upgrade may be required before further load increase."
                ),
                severity="Medium",
            ))

    # ── V2: Army Bay failure modes ────────────────────────────────────────
    stage = getattr(mob, "upgrade_stage", "none")
    fst   = wp.flow_scenario_type or ""

    # V2-1: Settling constraint — inDENSE required as gateway upgrade
    # Fires when settling is the bottleneck and inDENSE is not installed
    if not mob.indense_active and (flow_ratio > 1.2 or mob.solids_carryover_risk):
        modes.append(MOBFailureMode(
            title="Settling constraint — inDENSE required",
            description=(
                "Solids carry-over risk is active because settling enhancement is not installed. "
                "The Army Bay process modelling confirms that inDENSE is required in the short term "
                "to enable continued compliance and to unlock the practical hydraulic capacity "
                "available from the cycle calculations. "
                "Install inDENSE before adding miGRATE or attempting shorter cycle operation."
            ),
            severity="High" if flow_ratio > 1.5 else "Medium",
        ))

    # V2-2: Solids carry-over risk at elevated MLSS / rising load
    if mob.solids_carryover_risk and not mob.indense_active:
        modes.append(MOBFailureMode(
            title="Solids carry-over risk at elevated MLSS",
            description=(
                "Elevated MLSS under rising load increases the risk of solids washout "
                "and compliance failure. Without settling enhancement (inDENSE), "
                "solids carry-over risk increases with MLSS and rising load, "
                "even near current design flows."
            ),
            severity="Medium",
        ))

    # V2-3: Cycle compression without settling support
    if mob.cycle_compression_risk:
        modes.append(MOBFailureMode(
            title="Cycle compression without settling support",
            description=(
                f"A {cycle_normal:.1f}-hour cycle is being attempted without inDENSE. "
                "A 3-hour cycle is credible only with inDENSE installed; "
                "without settling support the shorter settle/decant period is not operationally credible. "
                "Install inDENSE to validate cycle compression."
            ),
            severity="Medium",
        ))

    # V2-4: Biological optimisation not yet installed (inDENSE only, no miGRATE)
    if stage == "indense_only":
        # Check if TN or nitrification pressure is present
        _tn_pressure = (wp.effluent_tn_mg_l is not None and wp.tn_target_mg_l is not None
                        and wp.effluent_tn_mg_l > wp.tn_target_mg_l * 0.80)
        if _tn_pressure or tu > 0.60:
            modes.append(MOBFailureMode(
                title="Biological optimisation not yet installed",
                description=(
                    "Settling has been stabilised by inDENSE, but TN performance, aerobic mass fraction, "
                    "and nitrification optimisation remain limited. "
                    "Adding miGRATE will further reduce TN by reducing the required aerobic mass fraction "
                    "and/or solids inventory while maintaining nitrification."
                ),
                severity="Low",
            ))

    # V2-5: Extreme peak-flow attenuation required
    from apps.wastewater_app.flow_scenario_engine import SCENARIO_AWWF, SCENARIO_PWWF
    if fst in (SCENARIO_AWWF, SCENARIO_PWWF) and flow_ratio >= 2.0:
        _has_balancing = getattr(wp, "nereda_has_flow_balancing", True)  # proxy
        modes.append(MOBFailureMode(
            title="Extreme peak-flow attenuation required",
            description=(
                f"Extreme wet weather flow ({flow_ratio:.1f}× ADWF) exceeds what process "
                "intensification alone can address. Even with full MOB intensification, "
                "extreme peak wet weather requires balancing, storage, or flow attenuation "
                "upstream. MOB cannot substitute for hydraulic attenuation infrastructure."
            ),
            severity="High" if flow_ratio >= 3.0 else "Medium",
        ))

    return modes


# ── MOB decision layer ────────────────────────────────────────────────────────

def generate_mob_decisions(
    wp,
    mob:   MOBStressResult,
    modes: List[MOBFailureMode],
) -> dict:
    """Returns dict: short_term, medium_term, long_term, capex_range, risk_if_no_action."""
    from apps.wastewater_app.flow_scenario_engine import SCENARIO_AWWF, SCENARIO_PWWF
    fst   = wp.flow_scenario_type or ""
    state = mob.state
    short: List[str] = []
    medium: List[str] = []
    long_: List[str] = []

    # ── Short-term ────────────────────────────────────────────────────────────
    if wp.flow_overflow_flag:
        short.append(
            "ACTIVE OVERFLOW: divert excess flow and protect biomass retention "
            "within the intensified SBR system."
        )
        short.append(
            "Initiate incident response and regulatory notification pathway."
        )
        short.append(
            "Preserve core treatment train stability while handling peak hydraulic exceedance. "
            "Do not sacrifice solids inventory to throughput."
        )
    elif fst == SCENARIO_PWWF:
        short.append(
            "Prepare for peak hydraulic event: verify cycle timing is set to storm mode "
            "and confirm inDENSE pressure and flow split are within design range."
        )
        short.append(
            "Confirm carrier screening and return performance before peak flow arrival."
        )
        if state in ("Fragile", "Failure Risk"):
            short.append(
                "Prioritise solids retention and ammonia compliance over throughput maximisation. "
                "Reduce cycle compression if treatment stability is at risk."
            )
    elif fst == SCENARIO_AWWF:
        short.append(
            "Monitor cycle throughput utilisation and inDENSE selector performance "
            "under sustained wet weather loading."
        )
        short.append(
            "Verify DO control and wasting strategy to maintain dense biomass "
            "and biofilm performance through the event duration."
        )
    elif state == "Failure Risk":
        short.append(
            "Current load is beyond reliable intensified capacity. "
            "Reduce cycle compression and preserve treatment stability."
        )
        short.append(
            "Prioritise solids retention and ammonia compliance over throughput maximisation."
        )
    elif state == "Fragile":
        short.append(
            "Shift to storm cycle operation and prioritise solids retention "
            "and ammonia stability."
        )
        short.append(
            "Tighten control of DO and wasting strategy to preserve dense biomass "
            "and biofilm performance."
        )
        short.append(
            "Verify selector pressure, flow split, and screen performance before "
            "further load increase."
        )
    elif state == "Tightening":
        short.append(
            "Review cycle timing and fill/decant utilisation against the intensified "
            "throughput envelope."
        )
        short.append(
            "Verify inDENSE pressure and flow split are within design range."
        )
        short.append(
            "Confirm carrier screening and return performance."
        )
    else:  # Stable
        short.append(
            "Maintain standard SBR cycle timing and verify carrier retention "
            "and selector operation."
        )
        short.append(
            "Monitor DO, ammonia, and sludge settleability under intensified operation."
        )

    # ── Medium-term — V2 staged upgrade sequence (Army Bay logic) ─────────────
    stage = getattr(mob, "upgrade_stage", "full_mob")

    if stage == "none":
        # Baseline: inDENSE is the first and mandatory upgrade
        medium.append(
            "Install inDENSE to stabilise settling, reduce solids carry-over risk, "
            "and enable shorter or more productive cycle operation. "
            "inDENSE is the gateway upgrade — do not attempt cycle compression or "
            "carrier addition before settling resilience is established."
        )
        medium.append(
            "After inDENSE is commissioned and stable, evaluate miGRATE to further "
            "reduce TN by lowering the required aerobic mass fraction and improving "
            "nitrification resilience."
        )
        medium.append(
            "Validate cycle time reduction to 3h only after inDENSE is operational "
            "and settling performance is confirmed under the shorter cycle."
        )

    elif stage == "migrate_only":
        # miGRATE installed, inDENSE missing — settling is still the problem
        medium.append(
            "Install inDENSE as the immediate priority. "
            "miGRATE is improving biology, but settling and solids carry-over risk "
            "remains active without inDENSE. "
            "inDENSE is the settling prerequisite — install before attempting cycle compression."
        )
        medium.append(
            "Once inDENSE is operational, validate cycle timing and carrier retention "
            "together to confirm the combined MOB envelope."
        )

    elif stage == "indense_only":
        # inDENSE installed, miGRATE not yet added — biological optimisation next
        medium.append(
            "Add miGRATE to improve nitrification resilience, reduce TN, "
            "and reduce the required solids inventory and aerobic mass fraction. "
            "miGRATE is the biological optimisation layer that follows settling stabilisation."
        )
        medium.append(
            "Optimise inDENSE selector pressure, underflow split, and wasting strategy "
            "to consolidate settling benefit before adding biofilm carriers."
        )
        medium.append(
            "Validate 3-hour cycle or equivalent intensified operation once miGRATE "
            "is commissioned and biological performance is confirmed."
        )

    else:  # full_mob
        # Both installed — optimise the combined system, defer civil expansion
        medium.append(
            "Optimise inDENSE pressure, underflow split, and wasting strategy "
            "to maximise densified biomass benefit and settling resilience."
        )
        medium.append(
            "Review carrier inventory and screen performance to maintain "
            "biofilm contribution to nitrification and TN performance."
        )
        medium.append(
            "Validate 3-hour cycle against real diurnal and wet weather fill patterns "
            "— confirm cycle is achievable without treatment compromise."
        )
        medium.append(
            "Optimise DO control to reduce over-aeration and improve TN/TP removal "
            "under intensified mixed liquor conditions."
        )
        if state in ("Fragile", "Failure Risk"):
            medium.append(
                "Commission independent process review to confirm the intensified operating "
                "envelope before considering civil expansion. "
                "Extreme peak wet weather still requires balancing or storage attenuation."
            )


    # ── Long-term — intensify first, build later ──────────────────────────────
    long_.append(
        "Extend intensified SBR capacity with additional selector or carrier stages "
        "before adding new reactor volume — exhaust the intensification envelope first."
    )
    long_.append(
        "Add balancing storage to reduce peak fill rate and protect intensified "
        "cycle operation under PWWF conditions."
    )
    long_.append(
        "Expand to a third SBR only if the intensified envelope is demonstrably "
        "exhausted and alternative process intensification options are unavailable."
    )

    # ── Capex ─────────────────────────────────────────────────────────────────
    capex = ""
    if wp.outputs and wp.outputs.capex_estimate and costs_enabled():
        if state == "Stable":
            capex = "Operational optimisation: $0.1\u20130.5M for selector and carrier tuning."
        elif state == "Tightening":
            capex = "Process control upgrades: $0.5\u20132M for DO, inDENSE and carrier optimisation."
        else:
            capex = ("Intensification review and potential civil works: "
                     "$2\u201310M+ depending on capacity gap and selected pathway.")

    # ── Risk if no action ─────────────────────────────────────────────────────
    risk_map = {
        "Stable":       "Intensified SBR is performing within design parameters. Sustain current operational focus.",
        "Tightening":   "Throughput growth will exhaust the intensified envelope without operational optimisation.",
        "Fragile":      "Compliance breach risk is elevated under storm or peak conditions without intervention.",
        "Failure Risk": "Overflow and licence breach are imminent. Immediate operational response required.",
    }

    return dict(
        short_term=short, medium_term=medium, long_term=long_,
        capex_range=capex,
        risk_if_no_action=risk_map.get(state, "Insufficient data to assess risk."),
    )


# ── MOB compliance risk ───────────────────────────────────────────────────────

def assess_mob_compliance(wp, mob: MOBStressResult, modes: List[MOBFailureMode]) -> dict:
    """Returns dict matching ComplianceRisk fields."""
    state = mob.state
    tu    = mob.throughput_util

    if state == "Failure Risk" or any(m.severity == "High" for m in modes):
        risk_level = "High"
    elif state == "Fragile" or any(m.severity == "Medium" for m in modes):
        risk_level = "Medium"
    else:
        risk_level = "Low"

    if wp.flow_overflow_flag:
        risk_level = "High"

    # Breach type
    if wp.flow_overflow_flag:
        breach = "Wet weather overflow or bypass event \u2014 notifiable incident"
    elif any(m.title == "Cycle throughput saturation" for m in modes):
        breach = "Compliance risk from cycle throughput saturation and solids retention limit"
    elif any("Selector" in m.title for m in modes):
        breach = "Settling and solids retention risk from selector underperformance"
    elif any("Nitrification" in m.title for m in modes):
        breach = "Ammonia / TN compliance risk from nitrification resilience under load"
    elif any("Settling" in m.title for m in modes):
        breach = "TSS / settling compliance risk without inDENSE solids selection"
    else:
        breach = "TN / TP compliance sensitive to DO and solids selection under intensified operation"

    # Regulatory exposure
    if risk_level == "High":
        if wp.flow_overflow_flag:
            reg_exp = (
                "Overflow or bypass is a notifiable incident under most licence conditions. "
                "Immediate regulator notification required. "
                "Document bypass duration, volume, and receiving environment exposure."
            )
        elif tu >= _FAIL_UTIL:
            reg_exp = (
                "Intensified cycle throughput is saturated. "
                "Compliance with effluent limits for ammonia, TN, and TSS is at immediate risk. "
                "Prepare corrective action plan and notify regulator proactively."
            )
        else:
            reg_exp = (
                "Selector underperformance or settling limitation is creating elevated compliance risk. "
                "Ammonia compliance remains protected by biofilm capacity but "
                "settling resilience depends on selector performance. "
                "Engage regulator if performance margins are persistently narrow."
            )
    elif risk_level == "Medium":
        reg_exp = (
            "Compliance risk is increasing because intensified cycle throughput "
            "is approaching the solids-retention limit. "
            "TN/TP compliance is sensitive to DO control and solids selection. "
            "Maintain enhanced effluent monitoring and prepare contingency cycle programme."
        )
    else:
        reg_exp = (
            "Intensified SBR is operating within the design envelope. "
            "Ammonia compliance is protected by biofilm capacity. "
            "Maintain standard monitoring and selector / carrier performance tracking."
        )

    # Reputational
    if risk_level == "High":
        rep = (
            "Overflow or compliance exceedance events are discoverable and reportable. "
            "Proactive communications strategy and community engagement plan recommended."
        )
    elif risk_level == "Medium":
        rep = (
            "Moderate reputational exposure if effluent limits are missed under storm conditions. "
            "Demonstrates system is operating near the intensified design limit."
        )
    else:
        rep = "Low reputational exposure under current operating conditions."

    return dict(
        compliance_risk=risk_level,
        likely_breach_type=breach,
        regulatory_exposure=reg_exp,
        reputational_risk=rep,
    )
