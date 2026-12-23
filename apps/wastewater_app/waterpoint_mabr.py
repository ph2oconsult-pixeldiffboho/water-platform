"""
apps/wastewater_app/waterpoint_mabr.py

MABR (Membrane Aerated Biofilm Reactor) WaterPoint Model
OxyMem OxyFAS hybrid retrofit + OxyFILM (V1 stub).

Activated when wp.mabr_enabled == True (technology_code == "mabr_oxyfas").

V1 focuses on OxyFAS:
  - Drop-in retrofit into existing AS tanks
  - Hybrid suspended growth + membrane biofilm
  - Direct oxygen delivery via hollow-fibre membranes
  - Simultaneous nitrification/denitrification (SND) via counter-diffusion

Technical anchors (OxyMem Gen 4 + Kawana modelling):
  - Module membrane area: ~1452 m² per OxyFAS module
  - Oxygen delivery: ~12 g O2/m²·d on air; ~4× with >90% O2
  - Aeration efficiency up to 14 kgO2/kWh
  - NHx <0.1 mg/L across all Kawana scenarios (strong nitrification resilience)
  - TN improvement requires COD/recycle/methanol support — NOT membrane alone
  - MLSS rises 4700→6850 mg/L under tighter N targets
  - Airflow rises ~8-18% under same conditions

Membrane utilisation:
  - Load-based (scale-aware) when an NH4-N or TN mass load is supplied:
    required O2 = NH4 load × membrane design share × 4.57; util = required / installed.
    Design share defaults to 30%; override with wp.mabr_design_nh4_fraction.
  - Legacy module-count proxy (Kawana, 4 modules) only when no nitrogen load exists.

Clarifier loading (hybrid mode):
  - Calculated when clarifier area is supplied: SOR and solids loading at average
    flow and at the event flow, each against its own limit. Otherwise the manual
    clarifier_stress_flag and a flow-ratio heuristic are used.

Settleability:
  - With wp.svi_mLg supplied, the solids loading limit comes from solids flux
    theory (Daigger 1995 SVI correlation, state point analysis, 0.80 rating on
    settling velocity). Average flow is checked for thickening at the current RAS;
    a flow peak is checked against the overflow criterion, with the RAS rate needed
    to thicken reported alongside. inDENSE is modelled as an SVI reduction to a
    planning value of 125 mL/g (or a site value in wp.indense_target_svi_mLg), with
    the 80 mL/g potential reported beside it. The MLSS the clarifier can carry at
    average flow and through the flow peak is reported. Without an SVI, fixed
    typical limits and the flat 1.3x inDENSE factor are used.

inDENSE screening:
  - When the clarifier is constraining (>= 85% of its limit, or flagged), the
    decision layer puts inDENSE forward and tests the 1.3x clarifier capacity
    factor against the calculated loading (indense_sufficient).

Key distinction enforced:
  - OxyFAS = hybrid (MLSS + clarifier + recycle still matter)
  - OxyFILM = pure biofilm, no MLSS (V1 stub only)
  - Strong NHx ≠ strong TN (NOx/carbon is a separate constraint)

All functions are pure — no Streamlit, no I/O, no side effects.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

# ── Engineering constants ──────────────────────────────────────────────────────

_MABR_O2_AREA_AIR_G_M2D   = 12.0    # g O2/m²·d on air (OxyMem Gen 4)
_MABR_O2_AREA_O2_MULT     = 4.0     # enriched/pure O2 multiplier
_MABR_MODULE_AREA_M2       = 1452.0  # m² per OxyFAS Gen4 module
_MABR_MODULE_O2_KGD_AIR    = 17.0    # kgO2/d per module on air (spec cap)

# Load-based membrane utilisation (scale-aware)
_O2_PER_N_NITRIFIED        = 4.57    # kg O2 / kg NH4-N nitrified (stoichiometric)
_MABR_DESIGN_NH4_FRACTION  = 0.30    # default share of NH4 load carried by the membrane
                                     # (matches domains/wastewater/technologies/mabr_bnr.py)
_NH4_OF_TN_FALLBACK        = 0.70    # NH4-N / TN when only a TN load is supplied

# Secondary clarifier loading limits (hybrid OxyFAS still depends on the clarifier).
# SOR limits match waterpoint_engine (_SOR_WARN_M_HR / _SOR_LIMIT_M_HR).
# SLR limits: Metcalf & Eddy 5th Ed., secondary clarifiers after air activated
# sludge — average 4–6 kg/m²·h, peak 8 kg/m²·h.
_CLAR_SOR_AVG_LIMIT_M_H    = 1.0
_CLAR_SOR_PEAK_LIMIT_M_H   = 1.5
_CLAR_SLR_AVG_LIMIT_KG_M2H = 6.0
_CLAR_SLR_PEAK_LIMIT_KG_M2H = 8.0
_CLAR_RAS_RATIO_DEFAULT    = 1.0     # RAS / average flow when not supplied

# inDENSE (hydrocyclone sludge densification) — same conservative clarifier capacity
# factor as stack_generator (published range 1.2–1.5×).
_INDENSE_CLARIFIER_FACTOR  = 1.3

# SVI-based solids flux limit (state point analysis), used when an SVI is supplied.
#   Settling velocity: Vs = V0 × exp(−(k1 + k2 × SVI) × X)   [m/h, X in g/L, SVI in mL/g]
#   Daigger (1995), Water Environment Research 67(1): ln V0 = 1.871, k1 = 0.1646, k2 = 0.001586
#   Limiting flux = minimum of X × r × Vs(X) + u × X for X >= feed MLSS, u = Q_RAS / A.
#   r = 0.80 rating on settling velocity (1-D theory over-predicts capacity; after
#   Ekama & Marais 2004 — value to be confirmed).
#   A flow peak is judged on the overflow criterion SOR <= r × Vs(feed MLSS), which is
#   RAS-independent; holding RAS constant through a peak fails thickening by construction.
_DAIGGER_LN_V0             = 1.871
_DAIGGER_K1                = 0.1646
_DAIGGER_K2                = 0.001586
_FLUX_RATING               = 0.80
_SVI_VALID_RANGE           = (35.0, 400.0)   # mL/g — range of the correlation database
# SVI assumed with inDENSE. Published results reach 50–80 mL/g at full biomass selection,
# but early planning should not bank that: the verdict uses the planning value and the
# potential value is reported beside it. A site value (wp.indense_target_svi_mLg)
# replaces the planning value.
_INDENSE_TARGET_SVI        = 125.0   # mL/g — conservative planning value
_INDENSE_POTENTIAL_SVI     = 80.0    # mL/g — upper end of the published 50–80 range

SLR_BASIS_SVI   = "svi_flux"         # limit from SVI via solids flux theory
SLR_BASIS_FIXED = "fixed"            # typical fixed limits, no settleability data

CLAR_BASIS_CALC = "calculated"       # SOR / SLR from area, flow, MLSS and RAS
CLAR_BASIS_FLAG = "flag"             # clarifier_stress_flag only — no area supplied

UTIL_BASIS_LOAD   = "load"           # required O2 from NH4 load vs installed O2 capacity
UTIL_BASIS_LEGACY = "legacy_proxy"   # module-count proxy (Kawana, 4 modules) — not scale-aware

# Utilisation state thresholds
_MBR_STABLE   = 0.60
_MBR_TIGHTEN  = 0.85
_MBR_FRAGILE  = 1.00

# Fouling risk proxy: sustained high util → thickening
_FOULING_UTIL_THRESHOLD = 0.80


def settling_velocity_m_h(svi_ml_g: float, x_g_l: float) -> float:
    """Zone settling velocity from SVI — Daigger (1995)."""
    import math
    return math.exp(_DAIGGER_LN_V0 - (_DAIGGER_K1 + _DAIGGER_K2 * svi_ml_g) * x_g_l)


def limiting_solids_flux(svi_ml_g: float, feed_x_g_l: float, underflow_m_h: float,
                         rating: float = 1.0) -> Tuple[float, float]:
    """
    State point analysis. Returns (limiting flux kg/m²·h, concentration g/L where it occurs).

    The total flux curve is G(X) = X·rating·Vs(X) + u·X. The clarifier is safe when
    the applied flux does not exceed the minimum of G for X >= feed concentration.
    A minimum at the feed concentration itself is the overflow criterion
    (Q/A <= rating·Vs at the feed MLSS); a minimum above it is the thickening criterion.

    The rating derates the settling velocity, not the bulk underflow transport, so
    the two criteria stay consistent: with enough RAS the limit tends to the
    overflow criterion and no further.
    """
    best_g, best_x = float("inf"), feed_x_g_l
    x = feed_x_g_l
    while x <= 40.0:
        g = x * rating * settling_velocity_m_h(svi_ml_g, x) + underflow_m_h * x
        if g < best_g:
            best_g, best_x = g, x
        x += 0.01
    return best_g, best_x


def required_ras_ratio(svi_ml_g: float, feed_x_g_l: float, overflow_m_h: float,
                       avg_overflow_m_h: float, rating: float = 1.0) -> Optional[float]:
    """
    Smallest RAS flow, as a ratio of average flow, at which the clarifier carries
    the given overflow rate at the feed MLSS. None when the overflow criterion
    fails (no RAS rate is enough) or more than 5× average flow would be needed.
    """
    if overflow_m_h >= rating * settling_velocity_m_h(svi_ml_g, feed_x_g_l):
        return None
    k = 0.0
    while k <= 5.0001:
        u = k * avg_overflow_m_h
        if (overflow_m_h + u) * feed_x_g_l <= limiting_solids_flux(svi_ml_g, feed_x_g_l, u, rating)[0] + 1e-9:
            return round(k, 2)
        k += 0.05
    return None


def max_mlss_for_overflow(svi_ml_g: float, overflow_m_h: float, rating: float = 1.0) -> float:
    """Highest feed MLSS (g/L) at which overflow_m_h stays below rating × Vs — the overflow criterion inverted."""
    import math
    if overflow_m_h <= 0:
        return float("inf")
    return max(0.0, (_DAIGGER_LN_V0 + math.log(rating) - math.log(overflow_m_h)) / (_DAIGGER_K1 + _DAIGGER_K2 * svi_ml_g))


def max_mlss_for_thickening(svi_ml_g: float, overflow_m_h: float, underflow_m_h: float, rating: float = 1.0) -> float:
    """Highest feed MLSS (g/L, to 0.05) at which the applied flux stays within the limiting flux at this RAS."""
    x, best = 0.5, 0.0
    while x <= 12.0:
        if (overflow_m_h + underflow_m_h) * x <= limiting_solids_flux(svi_ml_g, x, underflow_m_h, rating)[0]:
            best = x
        else:
            break
        x += 0.05
    return best


# ── Result dataclass ───────────────────────────────────────────────────────────

@dataclass
class MABRStressResult:
    """Output from the MABR stress model."""
    domains:              List[Tuple[str, float, str]] = field(default_factory=list)
    # Key computed values
    membrane_util:        float = 0.0   # required / available O2
    available_o2_kgd:     float = 0.0
    required_o2_kgd:      float = 0.0
    util_basis:           str   = UTIL_BASIS_LEGACY
    nh4_load_kgd:         float = 0.0   # NH4-N load used for the membrane duty (event-adjusted)
    membrane_nh4_duty_kgd:     float = 0.0   # NH4-N the membrane is asked to nitrify
    membrane_nh4_capacity_kgd: float = 0.0   # NH4-N the installed O2 capacity can nitrify
    membrane_share_supported_pct: float = 0.0  # capacity as % of the NH4 load
    design_nh4_fraction:  float = 0.0   # share of NH4 load assigned to the membrane
    # Secondary clarifier loading (hybrid mode)
    clarifier_basis:      str   = CLAR_BASIS_FLAG
    clarifier_util:       float = 0.0   # worst loading / limit (0 when not calculated)
    clarifier_governing:  str   = ""    # which check governs
    clarifier_sor_avg_m_h:        float = 0.0
    clarifier_sor_event_m_h:      float = 0.0
    clarifier_slr_avg_kg_m2_h:    float = 0.0
    clarifier_slr_event_kg_m2_h:  float = 0.0
    clarifier_event_flow_mld:     float = 0.0
    clarifier_overloaded: bool  = False
    clarifier_slr_basis:  str   = ""    # SLR_BASIS_SVI or SLR_BASIS_FIXED ("" when no MLSS)
    clarifier_svi_ml_g:   float = 0.0
    clarifier_flux_limit_kg_m2_h: float = 0.0   # rated limiting flux (SVI basis only)
    clarifier_settling_velocity_m_h: float = 0.0  # Vs at the feed MLSS (SVI basis only)
    indense_basis:        str   = ""    # how the inDENSE case was derived
    # Suspended-growth nitrification sludge age (biofilm not credited)
    nit_checked:            bool  = False
    nit_aerobic_srt_days:   float = 0.0
    nit_min_aerobic_srt_days: float = 0.0
    nit_safety_factor:      float = 0.0
    nit_status:             str   = ""
    nit_message:            str   = ""
    indense_target_svi_ml_g: float = 0.0   # planning SVI assumed with inDENSE (SVI basis only)
    indense_potential_svi_ml_g: float = 0.0  # potential SVI with inDENSE (SVI basis only)
    clarifier_util_with_indense_potential: float = 0.0
    indense_sufficient_at_potential: bool = False
    # MLSS the clarifier can carry (SVI basis only), mg/L: at average flow (thickening at
    # the current RAS) and through the flow peak (overflow criterion). 0 when not calculated.
    clarifier_max_mlss_avg_mgL:   float = 0.0
    clarifier_max_mlss_event_mgL: float = 0.0
    clarifier_max_mlss_avg_indense_mgL:   float = 0.0
    clarifier_max_mlss_event_indense_mgL: float = 0.0
    # SVI basis only. A flow peak is tested against the overflow criterion — the
    # overflow rate must stay below the rated settling velocity at the feed MLSS,
    # which no RAS rate can overcome — and the RAS rate needed to thicken is reported.
    # (At a fixed RAS a multiple-of-ADWF peak always fails the thickening check,
    # so that figure is reported for information only.)
    clarifier_settling_velocity_indense_m_h: float = 0.0
    clarifier_event_sor_limit_m_h:           float = 0.0   # rating × Vs at feed MLSS
    clarifier_event_sor_limit_indense_m_h:   float = 0.0
    event_sor_exceeds_settling:          bool = False
    event_sor_exceeds_settling_indense:  bool = False
    event_ras_current_ratio:             float = 0.0   # RAS / average flow as supplied
    event_ras_required_ratio:            float = 0.0   # 0 when not achievable or no event
    event_ras_required_ratio_indense:    float = 0.0
    clarifier_util_event_constant_ras:   float = 0.0   # information only
    # inDENSE screening — set when the clarifier is constraining
    indense_candidate:           bool  = False
    clarifier_util_with_indense: float = 0.0   # clarifier_util / 1.3 (0 when not calculated)
    indense_sufficient:          bool  = False # brings calculated loading back under the limit
    fouling_risk:         bool  = False
    mixing_adequate:      bool  = True
    hybrid_constrained:   bool  = False # clarifier/MLSS limiting
    carbon_limited_tn:    bool  = False # TN limited by COD, not NHx
    # State
    state:      str = "Stable"
    rate:       str = "Stable"
    t2b:        str = "> 5 years"
    proximity:  float = 0.0   # uncapped
    confidence: str = "Medium"
    rationale:  str = ""
    primary_constraint: str = ""


@dataclass
class MABRFailureMode:
    title:       str
    description: str
    severity:    str   # Low / Medium / High


# ── Main MABR stress function ──────────────────────────────────────────────────

def calculate_mabr_stress(wp) -> MABRStressResult:
    """
    Calculate system stress for a MABR OxyFAS hybrid plant.

    Parameters
    ----------
    wp : WaterPointInput with mabr_enabled == True

    Returns
    -------
    MABRStressResult
    """
    result = MABRStressResult()

    # ── Safe input extraction ──────────────────────────────────────────────────
    base_flow  = wp.average_flow_mld or 1.0
    adj_flow   = wp.flow_adjusted_flow_mld or base_flow
    flow_ratio = adj_flow / base_flow if base_flow > 0 else 1.0
    fst        = wp.flow_scenario_type or ""
    mode       = getattr(wp, "mabr_mode", "oxyfas") or "oxyfas"

    n_modules     = getattr(wp, "mabr_module_count", None) or 1
    mem_area_m2   = getattr(wp, "mabr_membrane_area_m2", None) or (n_modules * _MABR_MODULE_AREA_M2)
    o2_cap_kgd    = getattr(wp, "mabr_oxygen_capacity_kgod", None)
    enriched      = getattr(wp, "mabr_enriched_air_enabled", False)
    pure_o2       = getattr(wp, "mabr_pure_oxygen_enabled", False)
    biofilm_ctrl  = getattr(wp, "mabr_biofilm_control_enabled", True)
    scour_ctrl    = getattr(wp, "mabr_scour_control_enabled", True)
    mixing_ok     = (getattr(wp, "mabr_mixing_mode", "airlift") or "airlift") != "none"
    hybrid        = getattr(wp, "mabr_hybrid_with_as", True)    # OxyFAS default
    clar_dep      = getattr(wp, "mabr_clarifier_dependent", True)
    shrouded      = getattr(wp, "mabr_shrouded_modules", True)

    # Hybrid system context
    mlss          = getattr(wp, "mlss_mgL", None)
    clar_avail    = getattr(wp, "clarifier_available", True)
    clar_stress   = getattr(wp, "clarifier_stress_flag", False)
    ras_ratio     = getattr(wp, "ras_ratio", None)
    ir_ratio      = getattr(wp, "internal_recycle_ratio", None)
    cod_n_ratio   = getattr(wp, "cod_to_n_ratio", None)
    ext_carbon    = getattr(wp, "external_carbon_dosing_ld", None) or 0.0

    # ── Compute available MABR O2 capacity ─────────────────────────────────────
    if o2_cap_kgd:
        avail_o2 = o2_cap_kgd
    else:
        # Infer from membrane area and mode
        if pure_o2 or enriched:
            avail_o2 = (mem_area_m2 * _MABR_O2_AREA_AIR_G_M2D * _MABR_O2_AREA_O2_MULT) / 1000.0
        else:
            avail_o2 = (mem_area_m2 * _MABR_O2_AREA_AIR_G_M2D) / 1000.0
    result.available_o2_kgd = round(avail_o2, 1)

    # ── MABR utilisation ──────────────────────────────────────────────────────
    # Preferred (scale-aware): required membrane O2 / installed membrane O2.
    #   duty      = NH4-N load × event load ratio × membrane design share
    #   required  = duty × 4.57 kg O2/kg N
    #   util      = required / available
    # Used whenever an NH4-N (or TN) mass load is supplied. Utilisation then
    # scales with plant load and installed membrane area, at any plant size.
    #
    # Fallback (legacy): module-count proxy calibrated to Kawana (4 modules at
    # DWF = util 0.50). It ignores plant load, so it is only meaningful for
    # plants of Kawana's size. Used only when no nitrogen load is available.
    _load      = getattr(wp, "current_load", None)
    _nh4_base  = getattr(_load, "nh4_kg_d", None) if _load else None
    _nh4_src   = "NH4 load"
    if not _nh4_base:
        _tn = getattr(_load, "tn_kg_d", None) if _load else None
        if _tn:
            _nh4_base = _tn * _NH4_OF_TN_FALLBACK
            _nh4_src  = f"NH4 est. as {_NH4_OF_TN_FALLBACK:.0%} of TN load"

    if _nh4_base and avail_o2 > 0:
        # Event load ratio: mass-load ratio if the flow scenario supplies one,
        # otherwise the flow ratio (conservative: assumes load rises with flow).
        _bod_base = getattr(_load, "bod_kg_d", None)
        _bod_adj  = getattr(wp, "flow_adjusted_bod_kg_d", None)
        if _bod_base and _bod_adj:
            load_ratio, _ratio_src = _bod_adj / _bod_base, "mass-load ratio"
        elif abs(flow_ratio - 1.0) > 1e-9:
            load_ratio, _ratio_src = flow_ratio, "flow ratio, no event load supplied"
        else:
            load_ratio, _ratio_src = 1.0, ""

        _frac = getattr(wp, "mabr_design_nh4_fraction", None)
        if not _frac or _frac <= 0:
            _frac = _MABR_DESIGN_NH4_FRACTION
        _frac = min(1.0, _frac)

        nh4_load  = _nh4_base * load_ratio
        duty_n    = nh4_load * _frac
        cap_n     = avail_o2 / _O2_PER_N_NITRIFIED
        req_o2    = duty_n * _O2_PER_N_NITRIFIED
        membrane_util = req_o2 / avail_o2

        result.util_basis                   = UTIL_BASIS_LOAD
        result.nh4_load_kgd                 = round(nh4_load, 1)
        result.membrane_nh4_duty_kgd        = round(duty_n, 1)
        result.membrane_nh4_capacity_kgd    = round(cap_n, 1)
        result.membrane_share_supported_pct = round(cap_n / nh4_load * 100.0, 1)
        result.design_nh4_fraction          = round(_frac, 3)
        _basis_note = (
            f" | membrane carries {_frac:.0%} of {nh4_load:.0f} kgN/d ({_nh4_src}"
            f"{', ' + _ratio_src if _ratio_src else ''}); "
            f"installed area supports {cap_n / nh4_load:.0%}"
        )
    else:
        _REF_CAP_FACTOR = 0.50
        # NHx margin adjustment: if NHx is well below target, membrane is coping (lower util)
        _nit_load_factor = 1.0
        if wp.effluent_nh4_mg_l is not None and wp.nh4_target_mg_l is not None:
            _margin = wp.nh4_target_mg_l - wp.effluent_nh4_mg_l
            if _margin > 0.5:
                _nit_load_factor = 0.75   # plenty of margin → lower membrane load
            elif _margin < 0.1:
                _nit_load_factor = 1.30   # near limit → membrane is working hard
        membrane_util = (flow_ratio * _nit_load_factor) / max(1, n_modules) / _REF_CAP_FACTOR
        req_o2 = membrane_util * avail_o2
        result.util_basis = UTIL_BASIS_LEGACY
        _basis_note = " | module-count proxy: no nitrogen load supplied, not scale-aware"

    result.required_o2_kgd = round(req_o2, 1)
    result.membrane_util = round(membrane_util, 3)

    # ── Domain A: Membrane oxygen delivery ────────────────────────────────────
    detail_a = (
        f"{req_o2:.1f} kgO2/d required vs {avail_o2:.1f} kgO2/d available "
        f"({'enriched' if (enriched or pure_o2) else 'air'}, "
        f"{n_modules} module{'s' if n_modules > 1 else ''}, {mem_area_m2:.0f} m\u00b2)"
        f"{_basis_note}"
    )
    result.domains.append(("Membrane O\u2082 delivery", membrane_util, detail_a))

    # ── Domain B: Biofilm thickness / fouling ─────────────────────────────────
    # Fouling risk rises with: high util, no scour, no biofilm control, unshrouded
    fouling_score = 0.0
    if membrane_util > _FOULING_UTIL_THRESHOLD: fouling_score += 0.30
    if not scour_ctrl:                          fouling_score += 0.35
    if not biofilm_ctrl:                        fouling_score += 0.25
    if not shrouded:                            fouling_score += 0.10
    result.fouling_risk = fouling_score > 0.40
    # Map to 0–1 domain util
    fouling_util = min(1.2, fouling_score)
    result.domains.append((
        "Biofilm thickness / fouling",
        fouling_util,
        f"scour={'on' if scour_ctrl else 'off'} | "
        f"biofilm_ctrl={'on' if biofilm_ctrl else 'off'} | "
        f"shrouded={'yes' if shrouded else 'no'}",
    ))

    # ── Domain C: Substrate delivery / mixing ─────────────────────────────────
    # Airlift mixing is the primary mechanism; supplemental/none = risk
    if not mixing_ok:
        mix_util = 0.75
    elif not shrouded:
        mix_util = 0.55   # unshrouded → short-circuiting risk
    else:
        mix_util = 0.30   # shrouded + airlift = low risk
    result.mixing_adequate = mix_util < 0.65
    result.domains.append((
        "Substrate delivery / mixing",
        mix_util,
        f"mode={getattr(wp, 'mabr_mixing_mode', 'airlift')} | "
        f"shrouded={'yes' if shrouded else 'no'}",
    ))

    # ── Domain D: Hybrid integration (OxyFAS only) ────────────────────────────
    if hybrid and mode == "oxyfas":
        hybrid_util = 0.30   # start low — good hybrid
        if clar_stress:             hybrid_util = max(hybrid_util, 0.80)
        if not clar_avail:          hybrid_util = max(hybrid_util, 0.90)
        if mlss and mlss > 6500:    hybrid_util = max(hybrid_util, 0.70)

        # Clarifier loading — calculated when the clarifier area is known.
        #   SOR = Q / A                      (m/h)
        #   SLR = (Q + Q_RAS) × MLSS / A     (kg/m²·h), RAS held at ratio × average flow
        # Checked at average flow and at the event flow (the larger of the
        # scenario flow and the design peak flow), each against its own limit.
        _limits   = getattr(wp, "process_limits", None)
        clar_area = (getattr(wp, "clarifier_area_m2", None)
                     or (getattr(_limits, "clarifier_capacity_m2", None) if _limits else None))
        _avg_flow = wp.average_flow_mld
        _clar_detail = ""
        if clar_area and clar_area > 0 and _avg_flow and _avg_flow > 0:
            q_avg_m3h   = _avg_flow * 1000.0 / 24.0
            _event_mld  = max(adj_flow, getattr(wp, "peak_flow_mld", None) or 0.0, _avg_flow)
            q_evt_m3h   = _event_mld * 1000.0 / 24.0
            sor_avg     = q_avg_m3h / clar_area
            sor_evt     = q_evt_m3h / clar_area
            checks = [("SOR at average flow", sor_avg / _CLAR_SOR_AVG_LIMIT_M_H,
                       f"{sor_avg:.2f} m/h vs {_CLAR_SOR_AVG_LIMIT_M_H:.1f}")]
            if _event_mld > _avg_flow * 1.001:
                checks.append((f"SOR at {_event_mld / _avg_flow:.1f}\u00d7 ADWF",
                               sor_evt / _CLAR_SOR_PEAK_LIMIT_M_H,
                               f"{sor_evt:.2f} m/h vs {_CLAR_SOR_PEAK_LIMIT_M_H:.1f}"))
            _ras_note = ""
            if mlss and mlss > 0:
                _ras = ras_ratio if (ras_ratio is not None and ras_ratio >= 0) else _CLAR_RAS_RATIO_DEFAULT
                if ras_ratio is None:
                    _ras_note = f", RAS {_ras:.0%} assumed"
                q_ras_m3h = q_avg_m3h * _ras
                x_kg_m3   = mlss / 1000.0
                slr_avg   = (q_avg_m3h + q_ras_m3h) * x_kg_m3 / clar_area
                slr_evt   = (q_evt_m3h + q_ras_m3h) * x_kg_m3 / clar_area
                _svi = getattr(wp, "svi_mLg", None)
                _flux_ind = None      # rated flux limit with inDENSE (SVI basis only)
                if _svi and _svi > 0:
                    # Solids flux limit from SVI (state point analysis, rated settling velocity).
                    #   Average flow: applied flux vs limiting flux at the current RAS rate.
                    #   Event flow:   overflow rate vs rated settling velocity at the feed MLSS
                    #                 (RAS-independent), plus the RAS rate needed to thicken.
                    _r        = _FLUX_RATING
                    _u        = q_ras_m3h / clar_area
                    _flux_lim = limiting_solids_flux(_svi, x_kg_m3, _u, _r)[0]
                    _vs       = settling_velocity_m_h(_svi, x_kg_m3)
                    _sor_lim  = _r * _vs
                    _svi_note = f" (SVI {_svi:.0f} mL/g"
                    if not (_SVI_VALID_RANGE[0] <= _svi <= _SVI_VALID_RANGE[1]):
                        _svi_note += ", outside correlation range"
                    _svi_note += ")"
                    checks.append(("solids flux at average flow", slr_avg / _flux_lim,
                                   f"{slr_avg:.1f} kg/m\u00b2\u00b7h vs {_flux_lim:.1f}{_svi_note}"))
                    _ind_target = getattr(wp, "indense_target_svi_mLg", None)
                    if not _ind_target or _ind_target <= 0:
                        _ind_target = _INDENSE_TARGET_SVI
                    _svi_ind     = min(_svi, _ind_target)
                    _svi_pot     = min(_svi_ind, _INDENSE_POTENTIAL_SVI)
                    _flux_pot    = limiting_solids_flux(_svi_pot, x_kg_m3, _u, _r)[0]
                    _sor_lim_pot = _r * settling_velocity_m_h(_svi_pot, x_kg_m3)
                    result.indense_potential_svi_ml_g = round(_svi_pot, 1)
                    result.clarifier_max_mlss_avg_mgL = round(1000 * max_mlss_for_thickening(_svi, sor_avg, _u, _r), -1)
                    result.clarifier_max_mlss_avg_indense_mgL = round(1000 * max_mlss_for_thickening(_svi_ind, sor_avg, _u, _r), -1)
                    _flux_ind    = limiting_solids_flux(_svi_ind, x_kg_m3, _u, _r)[0]
                    _vs_ind      = settling_velocity_m_h(_svi_ind, x_kg_m3)
                    _sor_lim_ind = _r * _vs_ind
                    _is_event    = _event_mld > _avg_flow * 1.001
                    if _is_event:
                        checks.append((f"overflow rate vs settling velocity at {_event_mld / _avg_flow:.1f}\u00d7 ADWF",
                                       sor_evt / _sor_lim,
                                       f"{sor_evt:.2f} m/h vs {_sor_lim:.2f}{_svi_note}"))
                        _req     = required_ras_ratio(_svi, x_kg_m3, sor_evt, sor_avg, _r)
                        _req_ind = required_ras_ratio(_svi_ind, x_kg_m3, sor_evt, sor_avg, _r)
                        result.event_ras_required_ratio         = _req or 0.0
                        result.event_ras_required_ratio_indense = _req_ind or 0.0
                        result.clarifier_util_event_constant_ras = round(slr_evt / _flux_lim, 3)
                        if _req and _req > _ras + 1e-9:
                            _ras_note += f", event RAS needed {_req:.0%} of ADWF (current {_ras:.0%})"
                    result.clarifier_slr_basis             = SLR_BASIS_SVI
                    result.clarifier_svi_ml_g              = round(_svi, 1)
                    result.clarifier_flux_limit_kg_m2_h    = round(_flux_lim, 2)
                    result.clarifier_settling_velocity_m_h = round(_vs, 2)
                    result.clarifier_settling_velocity_indense_m_h = round(_vs_ind, 2)
                    result.clarifier_event_sor_limit_m_h         = round(_sor_lim, 2)
                    result.clarifier_event_sor_limit_indense_m_h = round(_sor_lim_ind, 2)
                    result.event_ras_current_ratio            = round(_ras, 2)
                    result.event_sor_exceeds_settling         = _is_event and sor_evt >= _sor_lim
                    result.event_sor_exceeds_settling_indense = _is_event and sor_evt >= _sor_lim_ind
                    if _is_event:
                        result.clarifier_max_mlss_event_mgL = round(1000 * max_mlss_for_overflow(_svi, sor_evt, _r), -1)
                        result.clarifier_max_mlss_event_indense_mgL = round(1000 * max_mlss_for_overflow(_svi_ind, sor_evt, _r), -1)
                else:
                    checks.append(("solids loading at average flow", slr_avg / _CLAR_SLR_AVG_LIMIT_KG_M2H,
                                   f"{slr_avg:.1f} kg/m\u00b2\u00b7h vs {_CLAR_SLR_AVG_LIMIT_KG_M2H:.0f}"))
                    if _event_mld > _avg_flow * 1.001:
                        checks.append((f"solids loading at {_event_mld / _avg_flow:.1f}\u00d7 ADWF",
                                       slr_evt / _CLAR_SLR_PEAK_LIMIT_KG_M2H,
                                       f"{slr_evt:.1f} kg/m\u00b2\u00b7h vs {_CLAR_SLR_PEAK_LIMIT_KG_M2H:.0f}"))
                    result.clarifier_slr_basis = SLR_BASIS_FIXED
                result.clarifier_slr_avg_kg_m2_h   = round(slr_avg, 2)
                result.clarifier_slr_event_kg_m2_h = round(slr_evt, 2)
            else:
                _ras_note = ", MLSS not supplied \u2014 SOR only"
            _gov_name, clar_util, _gov_val = max(checks, key=lambda c: c[1])
            result.clarifier_basis          = CLAR_BASIS_CALC
            result.clarifier_util           = round(clar_util, 3)
            result.clarifier_governing      = f"{_gov_name}: {_gov_val} limit"
            result.clarifier_sor_avg_m_h    = round(sor_avg, 2)
            result.clarifier_sor_event_m_h  = round(sor_evt, 2)
            result.clarifier_event_flow_mld = round(_event_mld, 2)
            result.clarifier_overloaded     = clar_util >= 1.0
            hybrid_util = max(hybrid_util, clar_util)
            _clar_detail = (
                f"clarifier {clar_area:.0f} m\u00b2 at {clar_util:.0%} of limit \u2014 "
                f"{_gov_name} {_gov_val}{_ras_note}"
            )
            # A calculated clarifier is constraining once it reaches the tightening band;
            # the manual flag and MLSS heuristics keep their original trigger.
            result.hybrid_constrained = (
                clar_util >= _MBR_TIGHTEN or clar_stress or not clar_avail
                or bool(mlss and mlss > 6500)
            )
            # inDENSE screening: densified sludge raises allowable clarifier loading.
            if clar_util >= _MBR_TIGHTEN or clar_stress:
                if result.clarifier_slr_basis == SLR_BASIS_SVI:
                    # Model inDENSE as an SVI reduction to the target; overflow-rate
                    # checks are unchanged because their limits are fixed.
                    _sor_worst = max(c[1] for c in checks if c[0].startswith("SOR"))
                    _with = max(_sor_worst, slr_avg / _flux_ind,
                                (sor_evt / _sor_lim_ind) if _is_event else 0.0)
                    _with_pot = max(_sor_worst, slr_avg / _flux_pot,
                                    (sor_evt / _sor_lim_pot) if _is_event else 0.0)
                    result.clarifier_util_with_indense_potential = round(_with_pot, 3)
                    result.indense_sufficient_at_potential = _with_pot < 1.0
                    result.indense_target_svi_ml_g = round(_ind_target, 1)
                    if result.clarifier_svi_ml_g <= _ind_target:
                        result.indense_basis = (
                            f"SVI is already {result.clarifier_svi_ml_g:.0f} mL/g, at or below the "
                            f"{_ind_target:.0f} mL/g inDENSE planning value \u2014 little further gain assumed"
                        )
                    else:
                        result.indense_basis = (
                            f"SVI reduced from {result.clarifier_svi_ml_g:.0f} to "
                            f"{_ind_target:.0f} mL/g (planning value); allowable overflow rate at this MLSS "
                            f"{_sor_lim:.2f} \u2192 {_sor_lim_ind:.2f} m/h"
                            + ("; fixed overflow-rate limit then governs" if _sor_worst >= _with - 1e-9 else "")
                        )
                else:
                    _with = clar_util / _INDENSE_CLARIFIER_FACTOR
                    result.indense_basis = f"{_INDENSE_CLARIFIER_FACTOR:.1f}\u00d7 clarifier capacity factor (no SVI supplied)"
                result.indense_candidate           = True
                result.clarifier_util_with_indense = round(_with, 3)
                result.indense_sufficient          = _with < 1.0
        else:
            # No clarifier area: flags and a flow-ratio heuristic only.
            if flow_ratio > 1.5:    hybrid_util = min(1.2, hybrid_util + (flow_ratio - 1.5) * 0.15)
            result.hybrid_constrained = hybrid_util > 0.65
            result.indense_candidate  = bool(clar_stress)   # flagged, not quantified
        result.domains.append((
            "Hybrid AS integration",
            hybrid_util,
            _clar_detail or (
                f"MLSS={mlss:.0f} mg/L" if mlss else
                f"clarifier={'ok' if clar_avail else 'unavailable'} | "
                f"flow {flow_ratio:.1f}\u00d7 ADWF"
            ),
        ))

    # ── Domain E: Carbon / denitrification ────────────────────────────────────
    # NHx strong but TN limited by NOx → carbon limited
    carbon_util = 0.30   # default: assume adequate COD
    if cod_n_ratio is not None:
        if cod_n_ratio < 4.0:
            carbon_util = 0.85   # low COD/N → very carbon limited
        elif cod_n_ratio < 6.0:
            carbon_util = 0.60
    if ir_ratio is not None and ir_ratio < 2.0:
        carbon_util = max(carbon_util, 0.55)  # insufficient recycle
    if ext_carbon > 0:
        carbon_util = max(0.10, carbon_util - 0.20)  # external carbon helps
    # Check effluent NOx proxy: if TN > target by a wide margin while NHx is low
    if (wp.effluent_tn_mg_l is not None and wp.tn_target_mg_l is not None
            and wp.effluent_nh4_mg_l is not None):
        nox_proxy = wp.effluent_tn_mg_l - (wp.effluent_nh4_mg_l or 0)
        if nox_proxy > 5.0 and (wp.effluent_nh4_mg_l or 9) < 1.0:
            # High NOx, low NHx → carbon-limited denitrification
            carbon_util = max(carbon_util, 0.75)
    result.carbon_limited_tn = carbon_util >= 0.60
    result.domains.append((
        "Carbon / denitrification balance",
        carbon_util,
        f"COD/N={cod_n_ratio:.1f}" if cod_n_ratio else
        (f"ext_carbon={ext_carbon:.0f} L/d" if ext_carbon > 0 else "COD balance inferred"),
    ))

    # ── Suspended-growth nitrification sludge age (reported, not a stress domain) ─
    # In a hybrid the biofilm nitrifies independently of sludge age and seeds the
    # mixed liquor, so a short sludge age is a dependency on the membrane rather
    # than a capacity exceedance. It is surfaced as a failure mode and action.
    try:
        from apps.wastewater_app.waterpoint_engine import nitrification_check
        _nit = nitrification_check(wp)
    except Exception:
        _nit = None
    if _nit is not None:
        result.nit_checked              = True
        result.nit_aerobic_srt_days     = round(_nit.aerobic_srt_days, 1)
        result.nit_min_aerobic_srt_days = (round(_nit.min_aerobic_srt_days, 1)
                                           if _nit.min_aerobic_srt_days != float("inf") else 0.0)
        result.nit_safety_factor        = round(_nit.safety_factor, 2)
        result.nit_status               = _nit.status
        result.nit_message              = _nit.message

    # ── Pick most constrained domain ──────────────────────────────────────────
    if not result.domains:
        result.state     = "Unknown"
        result.rationale = "Insufficient MABR data to assess system stress."
        result.confidence = "Low"
        return result

    dom_name, max_util, dom_detail = max(result.domains, key=lambda x: x[1])
    result.proximity = round(max_util * 100.0, 1)

    # ── State logic ───────────────────────────────────────────────────────────
    if wp.flow_overflow_flag:
        state = "Failure Risk"
        rate  = "Accelerating"
        t2b   = "< 12 months \u2014 active overflow"
    elif membrane_util >= _MBR_FRAGILE:
        state = "Failure Risk"
        rate  = "Accelerating"
        t2b   = "< 12 months \u2014 membrane capacity exceeded"
    elif result.hybrid_constrained or membrane_util >= _MBR_TIGHTEN:
        state = "Fragile"
        rate  = "Accelerating"
        t2b   = "12\u201324 months"
    elif membrane_util >= _MBR_STABLE or result.fouling_risk or result.carbon_limited_tn:
        state = "Tightening"
        rate  = "Tightening"
        t2b   = "3\u20135 years"
    else:
        state = "Stable"
        rate  = "Stable"
        t2b   = "> 5 years"

    # AWWF without overflow → chronic planning language
    from apps.wastewater_app.flow_scenario_engine import SCENARIO_AWWF
    if fst == SCENARIO_AWWF and not wp.flow_overflow_flag and state not in ("Failure Risk",):
        t2b = "Chronic planning condition \u2014 address within 1\u20133 year capital programme"

    result.state = state
    result.rate  = rate
    result.t2b   = t2b

    # ── Confidence ────────────────────────────────────────────────────────────
    missing  = len(wp.missing_fields) if wp.missing_fields else 0
    n_doms   = len(result.domains)
    if n_doms >= 4 and missing <= 1:
        result.confidence = "High"
    elif n_doms >= 3 or missing <= 3:
        result.confidence = "Medium"
    else:
        result.confidence = "Low"
    if result.util_basis == UTIL_BASIS_LEGACY and result.confidence == "High":
        result.confidence = "Medium"   # proxy ignores plant load

    # ── Rationale ─────────────────────────────────────────────────────────────
    result.rationale = _mabr_rationale(
        state, membrane_util, result.carbon_limited_tn,
        result.hybrid_constrained, result.fouling_risk, flow_ratio, mode
    )

    # Constraint label with exceedance for extreme events
    _label = f"{dom_name} ({dom_detail})"
    if flow_ratio >= 2.0:
        _label += f" | {round((flow_ratio - 1)*100)}% above design average"
    result.primary_constraint = _label

    return result


def _mabr_rationale(state, mem_util, carbon_lim, hybrid_const,
                    fouling, flow_ratio, mode) -> str:
    tech = "OxyFAS hybrid MABR" if mode == "oxyfas" else "MABR"
    if state == "Stable":
        return (
            f"{tech} is extending biological capacity through direct membrane oxygen delivery "
            f"rather than conventional bubble aeration. "
            f"Membrane utilisation {mem_util*100:.0f}% is within the operating envelope."
        )
    if state == "Tightening":
        note = ""
        if carbon_lim:
            note = " TN performance is limited by denitrification capacity / COD availability, not ammonia oxidation."
        if fouling:
            note += " Biofilm thickness or fouling is beginning to reduce effective membrane transfer."
        return (
            f"{tech} nitrification capacity is adequate but margins are tightening "
            f"at {mem_util*100:.0f}% membrane utilisation.{note}"
        )
    if state == "Fragile":
        if hybrid_const:
            return (
                "Installed MABR membrane capacity is performing, but the surrounding "
                "activated sludge / solids handling system is narrowing the operating margin. "
                "Hybrid integration is the primary constraint."
            )
        return (
            f"Membrane delivery at {mem_util*100:.0f}% utilisation is approaching the reliable "
            "operating limit. Strong NHx performance is currently maintained, "
            "but remaining margin for nitrification resilience is limited."
        )
    # Failure Risk
    if flow_ratio > 2.0:
        return (
            f"Extreme hydraulic loading ({flow_ratio:.1f}\u00d7 ADWF) has exceeded the "
            "reliable operating envelope for the hybrid MABR system. "
            "Membrane integrity and hybrid solids stability are at risk."
        )
    return (
        f"Installed MABR capacity or hybrid system integration is beyond the reliable "
        f"operating window at {mem_util*100:.0f}% membrane utilisation. "
        "Nitrification resilience or hybrid solids control cannot be assured."
    )


# ── MABR failure modes ─────────────────────────────────────────────────────────

def detect_mabr_failure_modes(wp, mabr: MABRStressResult) -> List[MABRFailureMode]:
    """Return MABR-specific failure modes."""
    modes: List[MABRFailureMode] = []
    fst  = wp.flow_scenario_type or ""
    mu   = mabr.membrane_util

    # 1. Membrane oxygen delivery limit
    if mu >= _MBR_STABLE:
        modes.append(MABRFailureMode(
            title="Membrane oxygen delivery limit",
            description=(
                f"Installed membrane oxygen delivery ({mabr.available_o2_kgd:.1f} kgO2/d available "
                f"vs {mabr.required_o2_kgd:.1f} kgO2/d estimated demand) is approaching or "
                "below the required nitrification load. Additional modules or enriched air "
                "may be required to maintain NHx compliance under current loading."
            ),
            severity="High" if mu >= _MBR_FRAGILE else "Medium",
        ))

    # 2. Biofilm over-thickening / fouling risk
    if mabr.fouling_risk:
        modes.append(MABRFailureMode(
            title="Biofilm over-thickening / fouling risk",
            description=(
                "Biofilm thickness or membrane fouling may be reducing effective "
                "oxygen transfer and treatment performance. "
                "Sustained high utilisation without adequate scour or biofilm thickness "
                "control increases the risk of membrane performance decline."
            ),
            severity="Medium",
        ))

    # 3. Substrate delivery limitation
    if not mabr.mixing_adequate:
        modes.append(MABRFailureMode(
            title="Substrate delivery limitation",
            description=(
                "Liquid mixing or pollutant contact around the MABR modules may be "
                "insufficient to fully utilise the membrane surface. "
                "Without adequate airlift mixing and shrouding, short-circuiting "
                "reduces effective biofilm-pollutant contact."
            ),
            severity="Medium",
        ))

    # 4. Hybrid system integration constraint
    if mabr.hybrid_constrained:
        modes.append(MABRFailureMode(
            title="Hybrid system integration constraint",
            description=(
                "The surrounding activated sludge and solids handling system is constraining "
                "overall MABR-hybrid performance. MLSS accumulation, clarifier loading, or "
                "recycle limitations are reducing the effective benefit of installed MABR capacity."
            ),
            severity="High" if mabr.state == "Failure Risk" else "Medium",
        ))

    # 4b. Nitrification depends on the membrane biofilm
    if getattr(mabr, "nit_checked", False) and mabr.nit_safety_factor < 1.5:
        _both_short = mabr.nit_safety_factor < 1.0 and mu >= _MBR_FRAGILE
        modes.append(MABRFailureMode(
            title="Nitrification depends on the membrane biofilm",
            description=(
                "Suspended growth alone does not hold nitrification with a design margin: "
                + mabr.nit_message
                + " The biofilm is not credited in that figure, so ammonia compliance relies on "
                "the membrane staying in service \u2014 loss of membrane air, fouling or a module "
                "outage removes the margin."
                + (" Membrane oxygen delivery is also at or beyond capacity." if _both_short else "")
            ),
            severity="High" if _both_short else "Medium",
        ))

    # 5. Carbon-limited denitrification
    if mabr.carbon_limited_tn:
        modes.append(MABRFailureMode(
            title="Carbon-limited denitrification",
            description=(
                "Ammonia removal remains strong due to membrane-supported nitrification, "
                "but TN performance is limited by denitrification capacity / COD availability. "
                "NOx polishing is the governing TN constraint, not ammonia oxidation. "
                "Recycle optimisation, COD diversion, or external carbon may be required."
            ),
            severity="Medium",
        ))

    # 6. Clarifier limitation in hybrid mode
    clar_dep = getattr(wp, "mabr_clarifier_dependent", True)
    clar_str = getattr(wp, "clarifier_stress_flag", False)
    clar_over = getattr(mabr, "clarifier_overloaded", False)
    clar_tight = (getattr(mabr, "clarifier_basis", "") == CLAR_BASIS_CALC
                  and mabr.clarifier_util >= _MBR_TIGHTEN)
    if clar_dep and (clar_str or clar_over or clar_tight):
        _calc = ""
        if getattr(mabr, "clarifier_basis", "") == CLAR_BASIS_CALC:
            _calc = (
                f" Calculated loading is {mabr.clarifier_util:.0%} of the limit "
                f"({mabr.clarifier_governing})."
            )
        modes.append(MABRFailureMode(
            title="Clarifier limitation in hybrid mode",
            description=(
                "Hybrid MABR operation is being limited by downstream solids separation. "
                "Elevated MLSS from intensified biological operation may be increasing "
                "clarifier loading beyond its design SOR, risking solids carryover."
                + _calc
            ),
            severity="High" if (clar_str or clar_over) else "Medium",
        ))

    # 7. Air distribution / module imbalance
    shrouded = getattr(wp, "mabr_shrouded_modules", True)
    if not shrouded and mu > 0.50:
        modes.append(MABRFailureMode(
            title="Air distribution / module imbalance",
            description=(
                "Unshrouded module configuration may cause uneven gas delivery or "
                "hydraulic short-circuiting, reducing effective MABR performance. "
                "Module-level flow distribution should be verified under elevated loading."
            ),
            severity="Low",
        ))

    # 8. Wet weather hybrid instability
    from apps.wastewater_app.flow_scenario_engine import SCENARIO_AWWF, SCENARIO_PWWF
    if fst in (SCENARIO_AWWF, SCENARIO_PWWF) and mu > 0.70:
        ww_dur = wp.flow_wet_weather_duration_hr or 0.0
        modes.append(MABRFailureMode(
            title="Wet weather hybrid instability",
            description=(
                f"Hydraulic conditions ({fst}) are reducing the stability of the hybrid "
                f"MABR\u2013activated sludge system. Dilution, MLSS washout, and "
                f"increased hydraulic loading may reduce membrane contact efficiency "
                f"and hybrid process control{f' over {ww_dur:.0f}h duration' if ww_dur > 0 else ''}."
            ),
            severity="Medium" if mu < _MBR_FRAGILE else "High",
        ))

    return modes


# ── MABR decision layer ────────────────────────────────────────────────────────

def generate_mabr_decisions(
    wp,
    mabr:  MABRStressResult,
    modes: List[MABRFailureMode],
) -> dict:
    """Returns dict: short_term, medium_term, long_term, capex_range, risk_if_no_action."""
    from apps.wastewater_app.flow_scenario_engine import SCENARIO_AWWF, SCENARIO_PWWF
    fst   = wp.flow_scenario_type or ""
    state = mabr.state
    short:  List[str] = []
    medium: List[str] = []
    long_:  List[str] = []

    # ── Short-term ─────────────────────────────────────────────────────────────
    if wp.flow_overflow_flag:
        short.append(
            "ACTIVE HYDRAULIC EVENT: preserve membrane system integrity and stabilise "
            "the hybrid activated sludge process under peak flow conditions."
        )
        short.append(
            "Prioritise solids separation and core biological stability while maintaining "
            "essential MABR operation."
        )
        short.append(
            "Initiate incident response and regulatory notification pathway."
        )

    elif fst == SCENARIO_PWWF:
        short.append(
            "Maintain membrane airflow under peak hydraulic conditions and verify "
            "modules remain within the oxygen delivery envelope."
        )
        short.append(
            "Monitor MLSS and clarifier loading \u2014 elevated flow may increase solids "
            "load on the hybrid settling system."
        )
        if state in ("Fragile", "Failure Risk"):
            short.append(
                "Prioritise NHx compliance and hybrid solids control over throughput "
                "maximisation under peak wet weather conditions."
            )

    elif fst == SCENARIO_AWWF:
        short.append(
            "Review membrane utilisation and hybrid MLSS under sustained wet weather loading "
            "\u2014 confirm NHx and NOx trends separately."
        )
        short.append(
            "Maintain biofilm control and scour routine to prevent fouling accumulation "
            "during extended high-utilisation operation."
        )

    elif state == "Failure Risk":
        short.append(
            "Installed MABR capacity or hybrid system integration is beyond the reliable "
            "operating window \u2014 stabilise nitrification and prevent ammonia breakthrough first."
        )
        short.append(
            "Review whether TN underperformance is driven by carbon limitation, solids "
            "limitation, or membrane loading before adding more conventional aeration."
        )

    elif state == "Fragile":
        short.append(
            "Current performance is becoming dependent on tight membrane and hybrid system "
            "control \u2014 prioritise NHx compliance and confirm available denitrification margin."
        )
        short.append(
            "Optimise recycle, bypass, and carbon strategy before further load increase."
        )
        short.append(
            "Confirm module fouling and biofilm condition before assuming additional "
            "membrane capacity is available."
        )

    elif state == "Tightening":
        short.append(
            "Review membrane utilisation and increase airflow or oxygen concentration if "
            "nitrification demand is rising."
        )
        short.append(
            "Check biofilm thickness control and verify mixing / airlift performance "
            "around the installed modules."
        )
        short.append(
            "Review hybrid MLSS, clarifier loading, and recycle rates to ensure the "
            "activated sludge system is not constraining MABR benefit."
        )

    else:  # Stable
        short.append(
            "Maintain membrane airflow and verify modules are operating within the intended "
            "oxygen delivery envelope."
        )
        short.append(
            "Monitor NHx, NOx and TN separately to confirm nitrification remains strong "
            "and identify any denitrification limitation."
        )
        short.append(
            "Maintain biofilm control / scour routine to preserve membrane performance."
        )

    # ── Medium-term — clarifier relief first when the clarifier is the limit ───
    if getattr(mabr, "indense_candidate", False):
        _x = _INDENSE_CLARIFIER_FACTOR
        if mabr.clarifier_basis == CLAR_BASIS_CALC:
            _now, _with = mabr.clarifier_util, mabr.clarifier_util_with_indense
            if mabr.clarifier_slr_basis == SLR_BASIS_SVI:
                _lead = f"Basis: {mabr.indense_basis}. Calculated loading goes from "
            else:
                _lead = f"At the {_x:.1f}\u00d7 clarifier capacity factor, calculated loading falls from "
            _pot = ""
            if (mabr.clarifier_slr_basis == SLR_BASIS_SVI
                    and mabr.indense_potential_svi_ml_g < min(mabr.indense_target_svi_ml_g, mabr.clarifier_svi_ml_g) - 1e-9):
                _pot = (
                    f" If inDENSE reaches its potential of {mabr.indense_potential_svi_ml_g:.0f} mL/g the figure is "
                    f"{mabr.clarifier_util_with_indense_potential:.0%}"
                    + (" \u2014 within the limit, but not to be relied on for planning."
                       if mabr.indense_sufficient_at_potential and not mabr.indense_sufficient else ".")
                )
            if mabr.indense_sufficient:
                _verdict = (
                    f"{_lead}{_now:.0%} to {_with:.0%} of the limit \u2014 inDENSE alone restores headroom." + _pot
                )
            else:
                _verdict = (
                    f"{_lead}{_now:.0%} to {_with:.0%} of the limit \u2014 inDENSE alone does not clear the "
                    "overload; combine it with additional clarifier area, peak flow attenuation "
                    "or a storm operating mode." + _pot
                )
        else:
            _verdict = (
                f"Clarifier stress is flagged but not quantified \u2014 supply clarifier area, MLSS "
                f"and RAS ratio to test the {_x:.1f}\u00d7 capacity factor against the actual loading."
            )
        _avg_over = (mabr.clarifier_slr_basis == SLR_BASIS_SVI and mabr.clarifier_max_mlss_avg_mgL
                     and (getattr(wp, "mlss_mgL", None) or 0) > mabr.clarifier_max_mlss_avg_mgL)
        medium.append(
            ("inDENSE (hydrocyclone sludge densification) or an equivalent settleability improvement is a "
             f"precondition for this intensification, not an alternative to it: at the current SVI of "
             f"{mabr.clarifier_svi_ml_g:.0f} mL/g the clarifier carries about "
             f"{mabr.clarifier_max_mlss_avg_mgL:,.0f} mg/L at average flow, below the {wp.mlss_mgL:,.0f} mg/L "
             "the hybrid needs. " if _avg_over else
             "Evaluate inDENSE (hydrocyclone sludge densification) to relieve the secondary "
             "clarifier before adding clarifier area \u2014 the hybrid MABR raises MLSS and the "
             "clarifier, not the membrane, is limiting. ") + _verdict
        )
        if mabr.clarifier_slr_basis == SLR_BASIS_SVI and mabr.clarifier_max_mlss_event_mgL:
            medium.append(
                f"MLSS is the storm lever: at {mabr.clarifier_sor_event_m_h:.2f} m/h the clarifier passes the "
                f"flow peak only with feed solids below about {mabr.clarifier_max_mlss_event_mgL:,.0f} mg/L now and "
                f"{mabr.clarifier_max_mlss_event_indense_mgL:,.0f} mg/L with inDENSE "
                f"(operating MLSS {wp.mlss_mgL:,.0f} mg/L). A storm mode that holds solids back from the "
                "clarifier (step feed, contact stabilisation or biomass transfer) closes that gap without "
                "more clarifier area; confirm by dynamic simulation."
            )
        if mabr.clarifier_slr_basis == SLR_BASIS_SVI and mabr.clarifier_event_flow_mld > (wp.average_flow_mld or 0) * 1.001:
            _sor  = mabr.clarifier_sor_event_m_h
            _lim, _limi = mabr.clarifier_event_sor_limit_m_h, mabr.clarifier_event_sor_limit_indense_m_h
            _cur  = mabr.event_ras_current_ratio
            if mabr.event_sor_exceeds_settling_indense:
                _ras = (
                    f"event overflow rate {_sor:.2f} m/h exceeds the allowable rate at this MLSS both now "
                    f"({_lim:.2f} m/h) and with inDENSE ({_limi:.2f} m/h), so no RAS rate makes this "
                    "condition safe \u2014 it needs lower MLSS to the clarifier (step feed / storm mode), "
                    "more clarifier area or peak flow attenuation."
                )
            elif mabr.event_sor_exceeds_settling:
                _need = mabr.event_ras_required_ratio_indense
                _ras = (
                    f"event overflow rate {_sor:.2f} m/h exceeds the allowable rate at this MLSS now "
                    f"({_lim:.2f} m/h) but not with inDENSE ({_limi:.2f} m/h)"
                    + (f"; with inDENSE the event needs RAS of about {_need:.0%} of ADWF (current {_cur:.0%})"
                       if _need else "; with inDENSE the RAS rate needed exceeds 500% of ADWF")
                    + " \u2014 confirm RAS pumping capacity."
                )
            else:
                _need = mabr.event_ras_required_ratio
                _ras = (
                    f"event overflow rate {_sor:.2f} m/h is within the allowable rate at this MLSS "
                    f"({_lim:.2f} m/h)"
                    + (f"; the event needs RAS of about {_need:.0%} of ADWF (current {_cur:.0%})"
                       if _need else "; the RAS rate needed exceeds 500% of ADWF")
                    + " \u2014 confirm RAS pumping capacity."
                )
            medium.append("Storm RAS strategy: " + _ras)
        medium.append(
            "inDENSE checks: gain is a steady-state settleability improvement (published results reach "
            "50\u201380 mL/g over 4\u20138 weeks; plan on about 125 mL/g until site data confirm better), "
            "not instantaneous storm protection; "
            "confirm current SVI and solids flux by settling tests, and confirm an anaerobic "
            "selector zone is available for sustained densification."
        )

    if getattr(mabr, "nit_checked", False) and mabr.nit_safety_factor < 1.5:
        medium.append(
            f"Nitrification resilience: suspended-growth sludge age gives a safety factor of "
            f"{mabr.nit_safety_factor:.2f} ({mabr.nit_aerobic_srt_days:.1f} d aerobic vs "
            f"{mabr.nit_min_aerobic_srt_days:.1f} d minimum), so nitrification depends on the membrane "
            "biofilm. Size membrane redundancy and blower standby for an outage, and ask the "
            "supplier for a module-out-of-service case."
        )

    # ── Medium-term — MABR-first optimisation before civil expansion ───────────
    medium.append(
        "Increase installed membrane area or module count if oxygen delivery utilisation "
        "is the controlling constraint \u2014 expand MABR capacity before adding conventional aeration."
    )
    medium.append(
        "Optimise biofilm thickness control and scour interval to maintain membrane "
        "transfer efficiency under sustained loading."
    )
    medium.append(
        "Optimise recycle, bypass, and carbon strategy to convert strong NHx performance "
        "into improved TN performance \u2014 address NOx polishing as a separate constraint."
    )
    medium.append(
        "Optimise hybrid MLSS and clarifier loading so the surrounding activated sludge "
        "process does not negate MABR benefits."
    )
    if getattr(wp, "mabr_enriched_air_enabled", False) is False and mabr.membrane_util > 0.70:
        medium.append(
            "Review use of enriched air or oxygen enrichment if peak oxygen demand is "
            "episodic \u2014 this is a capital-light intensification option before adding modules."
        )
    if mabr.carbon_limited_tn:
        medium.append(
            "Quantify COD/N ratio and internal recycle performance \u2014 model TN improvement "
            "from recycle and bypass optimisation before committing to external carbon dosing."
        )
    if state in ("Fragile", "Failure Risk"):
        medium.append(
            "Commission independent process audit of membrane utilisation, hybrid solids "
            "balance, and denitrification carbon regime before planning civil expansion."
        )

    # ── Long-term ──────────────────────────────────────────────────────────────
    long_.append(
        "Expand OxyFAS module count to increase biological capacity before major "
        "civil expansion \u2014 exhaust the MABR intensification pathway first."
    )
    long_.append(
        "Reconfigure the hybrid process to shift more nitrification load onto MABR "
        "and reduce conventional aeration burden and energy cost."
    )
    long_.append(
        "Add or optimise carbon management and denitrification infrastructure if TN, "
        "not NHx, is the governing long-term compliance limit."
    )
    long_.append(
        "Convert selected aeration lanes to higher-MABR fraction operation if "
        "footprint and energy minimisation are strategic priorities."
    )

    # ── Capex ──────────────────────────────────────────────────────────────────
    capex = ""
    if wp.outputs and wp.outputs.capex_estimate:
        if state == "Stable":
            capex = "MABR operational optimisation: $0.1\u20130.5M for airflow and biofilm control tuning."
        elif state == "Tightening":
            capex = "Module optimisation or limited expansion: $0.5\u20132M for additional modules or enriched air."
        else:
            capex = (
                "MABR capacity review and potential hybrid civil works: "
                "$2\u201310M+ depending on nitrogen target and selected pathway."
            )

    # ── Risk if no action ──────────────────────────────────────────────────────
    risk_map = {
        "Stable":       "MABR is performing well. Sustain membrane and biofilm control focus.",
        "Tightening":   "Membrane utilisation growth or carbon limitation will reduce TN compliance margin without intervention.",
        "Fragile":      "NHx or TN compliance breach is probable under peak load or without hybrid system optimisation.",
        "Failure Risk": "Ammonia breakthrough or hybrid system failure is imminent. Immediate operational response required.",
    }

    return dict(
        short_term=short, medium_term=medium, long_term=long_,
        capex_range=capex,
        risk_if_no_action=risk_map.get(state, "Insufficient data to assess risk."),
    )


# ── MABR compliance risk ───────────────────────────────────────────────────────

def assess_mabr_compliance(
    wp, mabr: MABRStressResult, modes: List[MABRFailureMode]
) -> dict:
    """Returns dict matching ComplianceRisk fields."""
    state = mabr.state
    mu    = mabr.membrane_util

    if state == "Failure Risk" or any(m.severity == "High" for m in modes):
        risk_level = "High"
    elif state == "Fragile" or any(m.severity == "Medium" for m in modes):
        risk_level = "Medium"
    else:
        risk_level = "Low"

    if wp.flow_overflow_flag:
        risk_level = "High"

    # Breach type — NHx and TN are separated explicitly per Kawana calibration
    if wp.flow_overflow_flag:
        breach = "Wet weather overflow / bypass event \u2014 notifiable incident"
    elif mabr.hybrid_constrained:
        breach = (
            "Hybrid system solids / clarifier limits may constrain the full "
            "benefit of installed MABR capacity"
        )
    elif mabr.carbon_limited_tn and mu < _MBR_FRAGILE:
        breach = (
            "MABR capacity appears adequate for nitrification; NOx polishing / carbon "
            "availability is the controlling compliance risk"
        )
    elif mu >= _MBR_TIGHTEN:
        breach = (
            "Ammonia compliance is becoming dependent on tight membrane utilisation; "
            "TN remains sensitive to denitrification and carbon balance"
        )
    else:
        breach = (
            "TN / TP compliance sensitive to DO control, recycle strategy, "
            "and carbon availability in the hybrid MABR system"
        )

    # Regulatory exposure
    if risk_level == "High":
        if wp.flow_overflow_flag:
            reg_exp = (
                "Wet weather overflow or bypass is a notifiable incident under most "
                "licence conditions. Immediate regulator notification required. "
                "Document bypass duration, volume, and receiving environment exposure."
            )
        elif mabr.hybrid_constrained:
            reg_exp = (
                "Hybrid MABR system integration is failing. Clarifier or solids handling "
                "limitations are exposing the plant to TSS / ammonia compliance breach. "
                "Prepare corrective action plan and notify regulator proactively."
            )
        else:
            reg_exp = (
                "Membrane oxygen delivery is at or beyond its reliable limit. "
                "Ammonia compliance is at immediate risk. "
                "Notify regulator proactively and implement emergency operational response."
            )
    elif risk_level == "Medium":
        reg_exp = (
            "Ammonia compliance is currently protected by membrane-supported nitrification, "
            "but total nitrogen remains sensitive to denitrification capacity. "
            "Maintain enhanced effluent monitoring. "
            "Prepare corrective action plan if carbon-limited TN breaches persist."
        )
    else:
        reg_exp = (
            "MABR is providing strong nitrification resilience. "
            "Maintain standard monitoring of NHx, NOx, and TN separately "
            "to detect early signs of carbon-limited denitrification."
        )

    # Reputational risk
    if risk_level == "High":
        rep = (
            "Overflow or compliance exceedance events are discoverable and reportable. "
            "Proactive communications and community engagement recommended."
        )
    elif risk_level == "Medium":
        rep = (
            "Moderate reputational exposure if TN limits are missed due to carbon "
            "limitation or hybrid system constraint. "
            "MABR technology credibility may be questioned if NHx is strong but TN fails."
        )
    else:
        rep = "Low reputational exposure. MABR nitrification performance is within compliance."

    return dict(
        compliance_risk=risk_level,
        likely_breach_type=breach,
        regulatory_exposure=reg_exp,
        reputational_risk=rep,
    )
