"""
Costs switched off (the product default): no currency in ranking, decision, report or pages,
and an unpriced bill of quantities in place of cost tables. The costing code is retained;
the last tests check it still works when switched back on.
"""
import dataclasses
import io
import os
import re
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.costing.cost_mode import costs_enabled, set_costs_enabled, non_cost_weights
from core.decision.scoring_engine import ScoringEngine, WeightProfile, WEIGHT_PROFILES
from domains.wastewater.decision_engine import evaluate_scenario
from domains.wastewater.input_model import WastewaterInputs
from core.reporting.report_engine import ReportEngine
from core.reporting.report_exporter import ReportExporter
from tests.support.sample_project import make_project

MONEY = re.compile(r"\$|capex|opex|\blcc\b|lifecycle cost|\bAUD\b|\bNPV\b|discount rate", re.I)


def _strings(o, path=""):
    if isinstance(o, str):
        yield path, o
    elif isinstance(o, dict):
        for k, v in o.items():
            yield from _strings(v, f"{path}.{k}")
    elif isinstance(o, (list, tuple)):
        for v in o:
            yield from _strings(v, path + "[]")
    elif dataclasses.is_dataclass(o) and not isinstance(o, type):
        for f in dataclasses.fields(o):
            yield from _strings(getattr(o, f.name), f"{path}.{f.name}")


def _money_hits(obj):
    return [(p, l[:120]) for p, t in _strings(obj) if "cost_result" not in p
            for l in t.split("\n") if MONEY.search(l)]


_PROJECT = None
def _project():
    global _PROJECT
    if _PROJECT is None:
        _PROJECT = make_project()
    return _PROJECT


def _scenarios():
    return list(_project().scenarios.values())


def test_costs_are_off_by_default():
    set_costs_enabled(None)
    assert os.environ.get("WATERPOINT_COSTS", "0") in ("0", "") and not costs_enabled()


def test_scoring_uses_non_cost_criteria_only():
    for profile, weights in WEIGHT_PROFILES.items():
        w = non_cost_weights(weights)
        assert "lcc" not in w and "capex" not in w, profile
        assert abs(sum(w.values()) - 1.0) < 1e-9, profile
    res = ScoringEngine().score(_scenarios(), weight_profile=WeightProfile.BALANCED,
                                compliance_map={s.scenario_name: "Compliant" for s in _scenarios()})
    assert "lcc" not in res.weights and "capex" not in res.weights and "energy" in res.weights
    for o in res.scored_options:
        assert "lcc" not in o.criterion_scores and "capex" not in o.criterion_scores
        assert o.criterion_scores["energy"].raw_unit == "kWh/ML"
    assert not _money_hits([res.recommendation, res.trade_off, res.rationale])
    # the budget profile no longer puts cost first
    b = ScoringEngine().score(_scenarios(), weight_profile=WeightProfile.BUDGET,
                              compliance_map={s.scenario_name: "Compliant" for s in _scenarios()})
    assert "lcc" not in b.weights


def test_decision_selects_on_non_cost_score():
    inp = WastewaterInputs(design_flow_mld=10.0)
    d = evaluate_scenario(_scenarios(), inp)
    assert "non-cost" in d.selection_basis or "Sole compliant" in d.selection_basis
    top = max((o for o in d.weighted_decision.scored_options if o.is_eligible), key=lambda o: o.total_score)
    names = {s.scenario_name: s for s in _scenarios()}
    assert names[top.scenario_name].treatment_pathway.technology_sequence[0] == d.recommended_tech
    assert d.alternative_pathways == [] and d.client_framing is None
    text = [d.selection_basis, d.why_recommended, d.key_risks, d.regulatory_note, d.alternative_note,
            d.conclusion, d.trade_offs, d.confidence.drivers, d.confidence.caveats]
    assert not _money_hits(text), _money_hits(text)
    assert any("bill of quantities" in t.lower() for t in d.trade_offs + [d.conclusion])


def test_report_has_boq_and_no_currency():
    rep = ReportEngine().build_report(_project(), list(_project().scenarios.keys()), True)
    assert not rep.cost_table and not rep.opex_breakdown_table
    assert "capex_comparison" not in rep.charts and "opex_breakdown" not in rep.charts
    # one table per option, and one for the modified plant the report carries forward
    assert set(rep.boq_tables) == {"BNR", "AGS", "MABR", "MBR", "AGS + 4th Reactor"}
    rows = rep.boq_tables["BNR"]["rows"]
    assert any("Process air blowers" in r["Description"] for r in rows)
    assert any("Supply transformers" in r["Description"] for r in rows)
    assert any(r["Unit"] == "kWh/yr" for r in rows)
    titles = [s.title for s in rep.sections]
    assert any(t.startswith("Bill of Quantities") for t in titles) and "Cost Summary" not in titles
    assert not any("$" in c["Criterion"] or "Cost" in c["Criterion"] for c in rep.comparison_table)
    hits = _money_hits(rep)
    assert not hits, hits[:5]


def test_exports_have_no_currency():
    import docx
    from pypdf import PdfReader
    rep = ReportEngine().build_report(_project(), list(_project().scenarios.keys()), True)
    for mode in ("executive", "comprehensive"):
        d = docx.Document(io.BytesIO(ReportExporter.to_docx(rep, mode=mode)))
        lines = [p.text for p in d.paragraphs] + [c.text for t in d.tables for r in t.rows for c in r.cells]
        bad = [l[:120] for l in lines if MONEY.search(l)]
        assert not bad, (mode, bad[:5])
        pdf = [l for pg in PdfReader(io.BytesIO(ReportExporter.to_pdf(rep, mode=mode))).pages
               for l in (pg.extract_text() or "").split("\n")]
        bad = [l[:120] for l in pdf if MONEY.search(l)]
        assert not bad, (mode, bad[:5])
        if mode == "comprehensive":
            assert any("Bill of Quantities" in l for l in lines) and any("Bill of Quantities" in l for l in pdf)


def test_report_qa_expects_boq_not_cost():
    from core.qa.qa_engine import validate_report
    rep = ReportEngine().build_report(_project(), list(_project().scenarios.keys()), True)
    qa = validate_report(rep)
    msgs = [f.message for f in qa.findings]
    assert not any("Cost" in m for m in msgs), msgs
    rep.boq_tables = {}
    assert any("Bill of quantities is empty" in f.message for f in validate_report(rep).findings)


def test_stress_engine_gives_no_capital_range():
    import inspect
    from apps.wastewater_app import waterpoint_engine, waterpoint_mabr, waterpoint_mob, waterpoint_nereda
    for mod in (waterpoint_engine, waterpoint_mabr, waterpoint_mob, waterpoint_nereda):
        assert "capex_estimate and costs_enabled()" in inspect.getsource(mod), mod.__name__


def test_pages_render_without_currency():
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        print("     (streamlit not installed: page rendering not checked)")
        return
    import logging
    logging.disable(logging.CRITICAL)
    # Currency figures only. The advisory layers still use qualitative cost language
    # ("low CAPEX", "lifecycle cost", "TOTEX") with no figures; that wording is not gated here.
    dollars = re.compile(r"\$|\bAUD\b")

    def texts(at):
        import pandas as pd
        out = []
        def walk(node):
            for attr in ("value", "label", "body", "help", "options"):
                v = getattr(node, attr, None)
                if isinstance(v, str): out.append(v)
                elif isinstance(v, (list, tuple)): out.extend(str(x) for x in v)
                elif isinstance(v, pd.DataFrame): out.append(v.to_csv())
            kids = getattr(node, "children", None)
            for c in (kids.values() if isinstance(kids, dict) else []):
                walk(c)
        walk(at.main); walk(at.sidebar)
        return out

    for page in ("page_04_results", "page_05_comparison", "page_11_decision", "page_12_scoring",
                 "page_06_report", "page_09_assumptions", "page_10_sensitivity", "page_02_inputs",
                 "page_04c_biosolids"):
        os.environ["WP_PAGE"] = page
        at = AppTest.from_file(str(ROOT / "tests/support/page_harness.py"), default_timeout=240)
        at.run()
        assert not at.exception, (page, [str(e.value)[:200] for e in at.exception])
        tx = texts(at)
        bad = [l[:120] for t in tx for l in str(t).split("\n") if dollars.search(l)]
        assert not bad, (page, bad[:4])
        if page == "page_04_results":
            assert "📋 Bill of Quantities" in [t.label for t in at.tabs]
            assert any("Process air blowers" in t for t in tx), "BoQ lines not rendered"
            assert any("Download BoQ" in str(getattr(b, "label", "")) for b in at.get("download_button"))
    logging.disable(logging.NOTSET)


def test_costing_code_still_works_when_switched_on():
    set_costs_enabled(True)
    try:
        res = ScoringEngine().score(_scenarios(), weight_profile=WeightProfile.BALANCED,
                                    compliance_map={s.scenario_name: "Compliant" for s in _scenarios()})
        assert "lcc" in res.weights and "capex" in res.weights and "energy" not in res.weights
        d = evaluate_scenario(_scenarios(), WastewaterInputs(design_flow_mld=10.0))
        assert "lifecycle cost" in d.selection_basis.lower() or "LCC" in d.selection_basis or "compliant" in d.selection_basis.lower()
        rep = ReportEngine().build_report(_project(), list(_project().scenarios.keys()), True)
        assert rep.cost_table and rep.cost_table["rows"] and not rep.boq_tables
        assert all(s.cost_result.capex_total > 0 for s in _scenarios())
    finally:
        set_costs_enabled(None)
    assert not costs_enabled()


if __name__ == "__main__":
    tests = [(k, v) for k, v in globals().items() if k.startswith("test_") and callable(v)]
    failed = 0
    for name, t in tests:
        try:
            t(); print(f"  ✅ {name}")
        except Exception as e:                                   # noqa: BLE001
            failed += 1; print(f"  ❌ {name}: {e!r}"[:600])
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
