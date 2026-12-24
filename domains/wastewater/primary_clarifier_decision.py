"""
Primary clarifiers: the engine's own decision.

For an option that can be built with or without primary clarifiers (BNR and
MABR + BNR), the engine sizes the plant both ways and includes primaries only
when every one of the conditions below holds. Otherwise it leaves them out.
The decision, each condition and the figures behind it are recorded on the
result, so the reader can see why.

Conditions for including primary clarifiers:
  1. Sludge route   Anaerobic digestion is available on site (existing or
                    planned). Without it primary sludge has no energy route,
                    and raw primary sludge adds odour and handling.
  2. Scale          Design flow is at or above the minimum for primary
                    treatment (editable; default 5 ML/d).
  3. Carbon         Primaries do not create or increase a need for supplemental
                    carbon: the methanol dose from the denitrification balance
                    is no higher with primaries than without (within a tolerance).
  4. Effluent       No effluent parameter is worse against its target with
                    primaries than without.
  5. Energy         Net energy is lower with primaries.

The user can overrule the engine either way on the Treatment Selection page.
"""
from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Dict, List

MODE_AUTO, MODE_INCLUDE, MODE_EXCLUDE = "auto", "include", "exclude"
MODES = (MODE_AUTO, MODE_INCLUDE, MODE_EXCLUDE)

DEFAULT_MIN_FLOW_MLD = 5.0                 # engineering assumption: primary_clarifier_min_flow_mld
DEFAULT_METHANOL_TOLERANCE_KG_D = 1.0      # engineering assumption: primary_clarifier_methanol_tolerance_kg_d

_EFFLUENT = (("effluent_tn_mg_l", "TN"), ("effluent_nh4_mg_l", "NH4"), ("effluent_tp_mg_l", "TP"),
             ("effluent_bod_mg_l", "BOD"), ("effluent_tss_mg_l", "TSS"))


@dataclass
class Check:
    name: str
    passed: bool
    detail: str


@dataclass
class PrimaryClarifierDecision:
    mode: str                         # auto | include | exclude
    include: bool
    decided_by: str                   # "engine" | "user"
    summary: str
    checks: List[Check] = field(default_factory=list)
    figures: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def resolve_mode(tech_inputs: Any) -> str:
    """A ticked legacy box means include. Otherwise the stated mode, defaulting to the engine's call."""
    if getattr(tech_inputs, "include_primary_clarifier", False):
        return MODE_INCLUDE
    mode = getattr(tech_inputs, "primary_clarifier_mode", MODE_AUTO) or MODE_AUTO
    return mode if mode in MODES else MODE_AUTO


def _methanol(result: Any) -> float:
    ad = result.performance.additional
    return float(max(ad.get("methanol_post_pc_kg_day") or 0.0, ad.get("methanol_for_shortfall_kg_day") or 0.0))


def _figures(result: Any) -> Dict[str, float]:
    p = result.performance
    return {
        "reactor_volume_m3": p.reactor_volume_m3, "footprint_m2": p.footprint_m2,
        "net_energy_kwh_day": round(result.energy.net_kwh_day, 0),
        "generation_kwh_day": round(result.energy.generation_kwh_day or 0.0, 0),
        "methanol_kg_day": round(_methanol(result), 0),
        **{k: getattr(p, k, None) for k, _ in _EFFLUENT},
    }


def decide(run_variant: Callable[[bool], Any], design_flow_mld: float, digestion_available: bool,
           targets: Dict[str, float], min_flow_mld: float = DEFAULT_MIN_FLOW_MLD,
           methanol_tolerance_kg_d: float = DEFAULT_METHANOL_TOLERANCE_KG_D):
    """
    Size the option both ways and decide. `run_variant(include)` returns a TechnologyResult.
    Returns (chosen TechnologyResult, PrimaryClarifierDecision).
    """
    without, with_pc = run_variant(False), run_variant(True)
    f0, f1 = _figures(without), _figures(with_pc)
    checks: List[Check] = []

    checks.append(Check("Sludge route", bool(digestion_available),
                        "Anaerobic digestion is available on site." if digestion_available else
                        "No anaerobic digestion on site: primary sludge would have no energy route."))
    checks.append(Check("Scale", design_flow_mld >= min_flow_mld,
                        f"Design flow {design_flow_mld:g} ML/d against a minimum of {min_flow_mld:g} ML/d."))
    m0, m1 = f0["methanol_kg_day"], f1["methanol_kg_day"]
    checks.append(Check("Carbon", m1 <= m0 + methanol_tolerance_kg_d,
                        f"Supplemental carbon {m1:,.0f} kg/d methanol with primaries against {m0:,.0f} kg/d without."))
    worse = []
    for key, label in _EFFLUENT:
        v0, v1, tgt = f0.get(key), f1.get(key), targets.get(key)
        if v0 is None or v1 is None:
            continue
        limit = max(v0, tgt) if tgt is not None else v0
        if v1 > limit + 1e-6:
            worse.append(f"{label} {v1:g} mg/L with primaries against {v0:g} without"
                         + (f" (target {tgt:g})" if tgt is not None else ""))
    checks.append(Check("Effluent", not worse, "; ".join(worse) + "." if worse else
                        "No effluent parameter is worse against its target with primaries."))
    e0, e1 = f0["net_energy_kwh_day"], f1["net_energy_kwh_day"]
    checks.append(Check("Energy", e1 < e0, f"Net energy {e1:,.0f} kWh/d with primaries against {e0:,.0f} kWh/d without."))

    include = all(c.passed for c in checks)
    failed = [c for c in checks if not c.passed]
    if include:
        summary = ("Primary clarifiers included by the engine: digestion is available, the plant is large enough, "
                   f"no extra carbon is needed, effluent is not affected, and net energy falls from {e0:,.0f} to "
                   f"{e1:,.0f} kWh/d with a bioreactor of {f1['reactor_volume_m3']:,.0f} m³ in place of "
                   f"{f0['reactor_volume_m3']:,.0f} m³.")
    else:
        summary = ("Primary clarifiers left out by the engine. " + " ".join(c.detail for c in failed))
    decision = PrimaryClarifierDecision(MODE_AUTO, include, "engine", summary, checks,
                                        {"without": f0, "with": f1, "min_flow_mld": min_flow_mld})
    return (with_pc if include else without), decision


def user_decision(mode: str) -> PrimaryClarifierDecision:
    include = mode == MODE_INCLUDE
    return PrimaryClarifierDecision(mode, include, "user",
                                    "Primary clarifiers included by the user." if include
                                    else "Primary clarifiers left out by the user.")
