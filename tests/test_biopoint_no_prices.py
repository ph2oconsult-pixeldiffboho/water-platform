"""
BioPoint decisions rest on quantities only (cost estimation off, the default).

No ranking, score, status, classification, recommendation or narrative may change when the
price inputs change. Where BioPoint used to infer a constrained disposal market from the
disposal price, it now reads the site input `disposal_route_security`.
"""
import dataclasses
import logging
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "apps" / "biosolids_app"
for p in (str(ROOT), str(APP)):
    if p not in sys.path:
        sys.path.insert(0, p)
logging.disable(logging.CRITICAL)

from core.costing.cost_mode import set_costs_enabled
from engine.cost_basis import disposal_security, strip_priced_text
from engine.input_schema import BioPointV1Inputs, FeedstockInputsV2, AssetInputs, StrategicInputs
from engine.biopoint_v1_runner import run_biopoint_v1

# hidden numeric economics (never displayed) and echoes of the inputs are not decision outputs
MONEY_LEAF = re.compile(r"discount|cost|price|revenue|capex|opex|net_annual|_per_yr$|_per_year$|value|saving|payback|"
                        r"credit|econom|npv|annualised|avoided", re.I)
LOW = {"assets": dict(local_power_price_per_kwh=0.05, fuel_price_per_gj=4.0, disposal_cost_per_tds=60.0,
                      transport_cost_per_tonne_km=0.05),
       "strategic": dict(carbon_credit_value_per_tco2e=0.0, discount_rate_pct=3.0)}
HIGH = {"assets": dict(local_power_price_per_kwh=0.60, fuel_price_per_gj=40.0, disposal_cost_per_tds=900.0,
                       transport_cost_per_tonne_km=2.0),
        "strategic": dict(carbon_credit_value_per_tco2e=400.0, discount_rate_pct=12.0)}


def _run(prices=None, ds=10.0, reg="moderate", pfas="unknown", **assets):
    prices = prices or {}
    a = dict(anaerobic_digestion_present=True); a.update(prices.get("assets", {})); a.update(assets)
    s = dict(regulatory_pressure=reg); s.update(prices.get("strategic", {}))
    return run_biopoint_v1(BioPointV1Inputs(
        feedstock=FeedstockInputsV2(dry_solids_tpd=ds, dewatered_ds_percent=20.0, volatile_solids_percent=70.0,
                                    gross_calorific_value_mj_per_kg_ds=12.0, pfas_present=pfas),
        assets=AssetInputs(**a), strategic=StrategicInputs(**s)))


def _flat(obj, path="", out=None, seen=None, depth=0):
    out = {} if out is None else out
    seen = set() if seen is None else seen
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        out[path] = obj
        return out
    if depth > 8 or id(obj) in seen:
        return out
    seen.add(id(obj))
    if isinstance(obj, dict):
        for k, v in obj.items():
            _flat(v, f"{path}.{k}", out, seen, depth + 1)
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _flat(v, f"{path}[{i}]", out, seen, depth + 1)
    elif dataclasses.is_dataclass(obj) or hasattr(obj, "__dict__"):
        for k, v in vars(obj).items():
            if not k.startswith("_"):
                _flat(v, f"{path}.{k}", out, seen, depth + 1)
    return out


def _decision_outputs(result, skip=()):
    out = {}
    for k, v in _flat(result).items():
        leaf = k.split(".")[-1]
        if MONEY_LEAF.search(leaf) or ".economics." in k or ".inputs." in k or ".site." in k or leaf in skip:
            continue
        out[k] = v
    return out


def _differences(a, b, skip=()):
    fa, fb = _decision_outputs(a, skip), _decision_outputs(b, skip)
    out = []
    for k in sorted(set(fa) | set(fb)):
        va, vb = fa.get(k), fb.get(k)
        if isinstance(va, float) and isinstance(vb, float):
            if abs(va - vb) > 1e-9 * max(1.0, abs(va)):
                out.append((k, va, vb))
        elif va != vb:
            out.append((k, va, vb))
    return out


def test_pathway_results_do_not_depend_on_any_price():
    set_costs_enabled(None)
    for kw in (dict(), dict(reg="high"), dict(ds=80.0), dict(pfas="confirmed"),
               dict(reg="high", disposal_route_security="constrained")):
        low, high = _run(LOW, **kw), _run(HIGH, **kw)
        assert len(_decision_outputs(low)) > 2000
        d = _differences(low, high)
        assert not d, (kw, len(d), d[:3])


def test_price_independence_across_site_conditions():
    set_costs_enabled(None)
    cases = [(3.0, True, "no", "low", "balanced", "secure"),
             (40.0, False, "confirmed", "high", "lowest_carbon", "constrained"),
             (150.0, True, "confirmed", "low", "highest_resilience", "constrained"),
             (40.0, False, "no", "high", "lowest_disposal_dependency", "secure"),
             (150.0, False, "unknown", "moderate", "balanced", "tightening")]
    for ds, ad, pfas, reg, prio, sec in cases:
        def go(prices):
            a = dict(anaerobic_digestion_present=ad, disposal_route_security=sec); a.update(prices["assets"])
            st = dict(regulatory_pressure=reg, optimisation_priority=prio); st.update(prices["strategic"])
            return run_biopoint_v1(BioPointV1Inputs(
                feedstock=FeedstockInputsV2(dry_solids_tpd=ds, dewatered_ds_percent=22.0, volatile_solids_percent=70.0,
                                            gross_calorific_value_mj_per_kg_ds=12.0, pfas_present=pfas),
                assets=AssetInputs(**a), strategic=StrategicInputs(**st)))
        d = _differences(go(LOW), go(HIGH))
        assert not d, ((ds, ad, pfas, reg, prio, sec), len(d), d[:3])


def test_rank_score_and_status_are_price_free():
    low, high = _run(LOW), _run(HIGH)
    sig = lambda r: [(f.flowsheet_id, f.rank, round(f.score, 6), f.decision_status, f.risk.overall_risk)
                     for f in sorted(r["flowsheets"], key=lambda f: f.flowsheet_id)]
    assert sig(low) == sig(high)
    assert all("cost" not in f.score_breakdown for f in low["flowsheets"])


def test_no_result_text_states_a_price():
    r = _run(HIGH, reg="high")
    for k, v in _flat(r).items():
        if isinstance(v, str) and ".inputs." not in k and ".economics." not in k:
            assert "$" not in v, (k, v[:120])


def test_disposal_route_security_replaces_the_disposal_price():
    set_costs_enabled(None)
    assert disposal_security(AssetInputs()) == "tightening"
    assert disposal_security(AssetInputs(disposal_route_security="CONSTRAINED")) == "constrained"
    assert disposal_security(AssetInputs(disposal_route_security="nonsense")) == "tightening"
    secure = _run(disposal_route_security="secure")["inevitability"]
    tight = _run(disposal_route_security="tightening")["inevitability"]
    constrained = _run(disposal_route_security="constrained")["inevitability"]
    assert not secure.disposal_driver_active and not tight.disposal_driver_active
    assert constrained.disposal_driver_active
    assert "the disposal route is constrained" in constrained.disposal_narrative
    # the price no longer switches the driver on
    assert not _run(HIGH)["inevitability"].disposal_driver_active


def test_price_thresholds_still_apply_with_costs_on():
    set_costs_enabled(True)
    try:
        assert disposal_security(AssetInputs(disposal_cost_per_tds=100.0)) == "secure"
        assert disposal_security(AssetInputs(disposal_cost_per_tds=180.0)) == "tightening"
        assert disposal_security(AssetInputs(disposal_cost_per_tds=250.0)) == "constrained"
        assert _run(HIGH)["inevitability"].disposal_driver_active                 # $900/tDS
        assert not _run(LOW)["inevitability"].disposal_driver_active
        fss = _run()["flowsheets"]
        assert all("cost" in f.score_breakdown for f in fss)
    finally:
        set_costs_enabled(None)


def test_pyrolysis_trade_off_is_physical():
    fs = next(f for f in _run(HIGH)["flowsheets"] if f.pathway_type == "pyrolysis")
    pt = fs.pyrolysis_tradeoff
    assert pt.recommended_mode == "OBJECTIVE-LED" and pt.recommended_temp == 0.0
    assert pt.recommended_value_per_tds == 0.0
    assert pt.optimal_energy_temp > pt.optimal_product_temp          # more gas hot, more char cool
    for p in pt.points:
        assert p.total_value_per_tds == 0.0 and p.energy_value_per_tds == 0.0 and p.biochar_value_per_tds == 0.0
        assert p.biochar_yield_pct > 0 and p.pyrogas_energy_kwh_d > 0   # the physics is untouched
    for row in pt.comparison_table.values():
        assert row["total_val_per_tds"] == 0.0 and row["biochar_yield_pct"] > 0
    pfas = next(f for f in _run(HIGH, pfas="confirmed")["flowsheets"] if f.pathway_type == "pyrolysis").pyrolysis_tradeoff
    assert pfas.recommended_mode == "COMPLIANCE-LED" and pfas.recommended_temp == 720.0


def test_configuration_comparison_does_not_depend_on_any_price():
    from engine.mad_compare import run_comparison, ComparisonSiteInputs, ALL_CONFIGS, DRIVER_IDS
    base = ComparisonSiteInputs()
    fields = ["electricity_buy_per_kwh", "electricity_sell_per_kwh", "disposal_cost_per_t_wet", "polymer_cost_per_kg",
              "transport_cost_per_t_km", "lime_cost_per_kg"]
    lo = dataclasses.replace(base, **{f: getattr(base, f) * 0.3 for f in fields})
    hi = dataclasses.replace(base, **{f: getattr(base, f) * 4.0 for f in fields})
    a, b = run_comparison(lo, None, list(ALL_CONFIGS)), run_comparison(hi, None, list(ALL_CONFIGS))
    assert a.winner_id == b.winner_id
    for k in a.included_ids:
        assert a.configs[k].weighted_score == b.configs[k].weighted_score, k
        for drv in DRIVER_IDS:                                   # the drivers that take part in scoring
            assert a.configs[k].driver_scores[drv] == b.configs[k].driver_scores[drv], (k, drv)
    assert "opex" not in DRIVER_IDS and "capex" not in DRIVER_IDS
    d = _differences(a, b)
    assert not d, (len(d), d[:3])


def test_disposal_trigger_is_quantity_based():
    from types import SimpleNamespace as NS
    from engine.trigger_engine import _disposal_triggers
    pathway = NS(pfas_constraint=None, mad_outputs=None)
    logistics = NS(disposal_cost_band="MEDIUM", truck_loads_per_day=3.0, future_truck_loads_per_day=4.0,
                   disposal_route="LANDFILL")
    production = NS(growth_factor=1.2, growth_rate_pct_yr=2.0, projection_years=20)
    slow = _disposal_triggers(pathway, logistics, production, 2.0)[0]
    fast = _disposal_triggers(pathway, logistics, production, 25.0)[0]
    assert slow.name == "Disposal route burden"
    assert (slow.status, slow.years_to_trigger, slow.evidence) == (fast.status, fast.years_to_trigger, fast.evidence)
    assert abs(slow.years_to_trigger - 72.0 / 2.0) < 1e-9                     # volume growth only
    set_costs_enabled(True)
    try:
        priced = _disposal_triggers(pathway, logistics, production, 25.0)[0]
        assert priced.name == "Disposal cost escalation" and priced.status == "APPROACHING"
    finally:
        set_costs_enabled(None)


def test_strip_priced_text():
    obj = {"a": "Mass falls 76%. Saving is $1,200/yr. Risk is low.", "b": ["Costs $5.", "Keep this."], "n": 3.0}
    strip_priced_text(obj)
    assert obj == {"a": "Mass falls 76%. Risk is low.", "b": ["Keep this."], "n": 3.0}


def test_inputs_page_offers_route_security_and_no_prices():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "biopoint_harness.py"), default_timeout=300)
    at.session_state["bp_page_mod"] = "page_01_inputs"
    at.run()
    assert not at.exception, [str(e.value)[:200] for e in at.exception]
    assert any(s.label == "Disposal route security" for s in at.selectbox)
    assert not any("$" in (n.label or "") for n in at.number_input)


if __name__ == "__main__":
    fns = [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn(); print(f"  PASS {fn.__name__}")
        except Exception as e:  # noqa: BLE001
            failed += 1; print(f"  FAIL {fn.__name__}: {str(e)[:600]}")
    print(f"{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
