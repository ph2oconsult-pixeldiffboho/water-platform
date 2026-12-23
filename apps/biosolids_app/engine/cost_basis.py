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


def strip_priced_text(obj, _seen=None, _depth=0):
    """
    Walk a result (dataclasses, dicts, lists) and remove sentences that state a price or a
    currency amount from every string, in place. Structured numbers are left alone.
    Used on engine results when costs are off, so no narrative depends on a price input.
    """
    import dataclasses
    try:
        from engine.report_filter import scrub
    except ImportError:
        from .report_filter import scrub
    _seen = set() if _seen is None else _seen

    def fix(v):
        return scrub(v) if isinstance(v, str) and "$" in v else v

    if _depth > 9 or id(obj) in _seen or isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    _seen.add(id(obj))
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            if isinstance(v, str):
                obj[k] = fix(v)
            else:
                strip_priced_text(v, _seen, _depth + 1)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            if isinstance(v, str):
                obj[i] = fix(v)
            else:
                strip_priced_text(v, _seen, _depth + 1)
        obj[:] = [v for v in obj if v != ""]
    elif dataclasses.is_dataclass(obj) or hasattr(obj, "__dict__"):
        for k, v in list(vars(obj).items()):
            if k in ("inputs", "economics"):
                continue
            if isinstance(v, str):
                try:
                    setattr(obj, k, fix(v))
                except Exception:
                    pass
            else:
                strip_priced_text(v, _seen, _depth + 1)
    return obj


DISPOSAL_SECURITY = ("secure", "tightening", "constrained")


def disposal_security(assets) -> str:
    """
    How secure the disposal or reuse route is: "secure", "tightening" or "constrained".

    With costs off this is the site input `disposal_route_security`. BioPoint used to infer
    it from the disposal price; with costs on it still does, on the same thresholds
    (below $150/tDS secure, $150 to $250 tightening, $250 and above constrained).
    """
    if not costs_enabled():
        v = str(getattr(assets, "disposal_route_security", "tightening") or "tightening").lower()
        return v if v in DISPOSAL_SECURITY else "tightening"
    price = float(getattr(assets, "disposal_cost_per_tds", 0.0) or 0.0)
    return "constrained" if price >= 250 else "tightening" if price >= 150 else "secure"


def non_cost_weights(weights: dict, cost_keys=("cost",)) -> dict:
    """Drop cost dimensions and renormalise the rest to sum to 1.0."""
    w = {k: v for k, v in weights.items() if k not in cost_keys}
    total = sum(w.values())
    return {k: v / total for k, v in w.items()} if total > 0 else w
