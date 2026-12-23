"""
BioPoint cost basis.

The suite does not report capital cost, operating cost in currency or lifecycle cost
(core/costing/cost_mode.py). BioPoint follows the same switch. With costs off:
  - pathway and configuration ranking use non-cost dimensions only
  - pages show quantities (mass, energy, haulage, products), not currency
The economic engine is retained and still runs; its results are not displayed.
"""


def costs_enabled() -> bool:
    try:
        from core.costing.cost_mode import costs_enabled as _f
        return bool(_f())
    except Exception:
        return False


def non_cost_weights(weights: dict, cost_keys=("cost",)) -> dict:
    """Drop cost dimensions and renormalise the rest to sum to 1.0."""
    w = {k: v for k, v in weights.items() if k not in cost_keys}
    total = sum(w.values())
    return {k: v / total for k, v in w.items()} if total > 0 else w
