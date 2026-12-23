"""
Cost output switch.

WaterPoint no longer reports capital cost, operating cost in currency or lifecycle cost.
Concept-level unit rates cannot carry local market, site and delivery conditions, so the
product hands an unpriced bill of quantities (core/boq) to an estimator instead.

The costing code is retained but switched off. With costs off:
  - option ranking uses non-cost criteria only (scoring engine and decision engine)
  - pages and reports show quantities, not currency

Turn costs back on for a session with set_costs_enabled(True), or for a process with the
environment variable WATERPOINT_COSTS=1. Legacy cost tests do this explicitly.
"""
import os

_COSTS_ENABLED = None          # None = follow the environment; default off


def costs_enabled() -> bool:
    if _COSTS_ENABLED is not None:
        return bool(_COSTS_ENABLED)
    return os.environ.get("WATERPOINT_COSTS", "0").strip().lower() in ("1", "true", "yes", "on")


def set_costs_enabled(value) -> None:
    """True / False to force; None to follow the environment again."""
    global _COSTS_ENABLED
    _COSTS_ENABLED = value


COST_CRITERIA = ("lcc", "capex")
ENERGY_WEIGHT_WHEN_COSTS_OFF = 0.10


def non_cost_weights(weights: dict) -> dict:
    """
    Drop cost criteria from a weight set, add energy intensity where it is not already a
    criterion, and renormalise to 1.0. Brownfield profiles (bf_* criteria) do not get energy:
    their criteria describe the retrofit, not the process.
    """
    w = {k: v for k, v in weights.items() if k not in COST_CRITERIA}
    if "energy" not in w and not any(k.startswith("bf_") for k in w):
        w["energy"] = ENERGY_WEIGHT_WHEN_COSTS_OFF
    total = sum(w.values())
    return {k: v / total for k, v in w.items()} if total > 0 else w


def money(text: str) -> str:
    """Return a cost phrase only when costs are switched on; otherwise an empty string."""
    return text if costs_enabled() else ""


_NOTE_SWAPS = (
    ("CAPEX excludes", "Quantities exclude"),
    ("CAPEX: ", "Scope: "),
    ("upgrade costs included", "upgrade quantities included"),
)
_NOTE_BLOCK = ("$", "capex", "opex", "lcc", "lifecycle cost")


def neutral_notes(notes):
    """
    With costs off, reword scope notes that were written about CAPEX and drop notes that
    quote money. With costs on, return the list unchanged.
    """
    if costs_enabled() or not notes:
        return notes
    out = []
    for n in notes:
        if not isinstance(n, str):
            out.append(n); continue
        for a, b in _NOTE_SWAPS:
            n = n.replace(a, b)
        if any(w in n.lower() for w in _NOTE_BLOCK):
            continue
        out.append(n)
    return out
