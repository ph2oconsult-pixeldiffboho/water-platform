"""
Cost wording is removed from displayed advisory text when costs are switched off.
The filter works at the point of display (apps/ui/cost_wording.py); layer logic is untouched.
"""
import ast
import glob
import logging
import os
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.costing.cost_mode import set_costs_enabled
from apps.ui.cost_wording import scrub_text, scrubbed, COST, KEEP, _scrub_value


def test_cost_sentences_are_dropped_and_the_rest_kept():
    s = scrub_text("Recovery efficiency determines whole-of-life cost. Confirm magnetite PSD with supplier.")
    assert s == "Confirm magnetite PSD with supplier."
    assert scrub_text("This is the lowest-cost pathway to biological capacity increase.") == ""
    assert scrub_text("Conduct TOTEX comparison: Tier 1 vs Tier 2.") == ""
    assert scrub_text("MBR consumes more energy. This is a material OPEX penalty for energy-sensitive plants.") \
        == "MBR consumes more energy."


def test_mixed_phrases_keep_the_engineering_content():
    assert scrub_text("Risk: Low CAPEX — baffle installation within existing tank volume.") \
        == "Risk: Baffle installation within existing tank volume."
    assert scrub_text("⚠️ High CAPEX: full civil decommissioning required.") == "⚠️ Full civil decommissioning required."
    assert scrub_text("Risk: Low to moderate CAPEX. Minimal OPEX — no chemical input, low energy increment.") \
        == "Risk: No chemical input, low energy increment."
    assert scrub_text("Option A — Lower CAPEX (staged intensification only)") == "Option A — Staged intensification only"
    assert scrub_text("Low — reduced footprint / lower civil CAPEX") == "Low — reduced footprint"
    assert scrub_text("If spare capacity > 15%: IFAS replaces MABR (lower CAPEX).") == "If spare capacity > 15%: IFAS replaces MABR."
    assert scrub_text("other approaches may be more cost-effective.") == "other approaches may be more practical."


def test_labels_and_segments():
    assert scrub_text("CAPEX class: Medium · Disruption: Medium · Timeline: 3–7 years") == "Disruption: Medium · Timeline: 3–7 years"
    assert scrub_text("Est. cost: Low (laboratory analysis) · Time to result: 1–3 months") == "Time to result: 1–3 months"
    assert scrub_text("Mit: Include carbon dose sensitivity in TOTEX analysis. Budget for dosing infrastructure") \
        == "Mit: Budget for dosing infrastructure"
    assert scrub_text("Energy / OPEX") == "Energy"
    assert scrub_text("🔬 Low-Cost Stabilisation Options — 2 identified") == "🔬 Stabilisation Options — 2 identified"
    assert scrub_text("**🟢 Financial**") == "" and scrub_text("CAPEX") == ""
    md = "| A | B |\n|---|---|\n| Footprint | small |\n| CAPEX | low |"
    assert scrub_text(md) == "| A | B |\n|---|---|\n| Footprint | small |"


def test_planning_language_and_waterpoint_statements_are_kept():
    for keep in ("Defer capital works until the bottleneck is confirmed.",
                 "Before committing to major capital upgrades, confirm the constraint.",
                 "Capital and operating cost are not assessed here. Price the bill of quantities for each option.",
                 "WaterPoint does not estimate cost.",
                 "Highest weighted score on non-cost criteria",
                 "Energy price exposure",
                 "Total aeration saving vs BNR: 21%",
                 "Nitrification is marginal at 10°C."):
        assert scrub_text(keep) == keep, keep


def test_tables_lose_cost_columns_and_rows():
    import pandas as pd
    df = pd.DataFrame({"Option": ["A", "B"], "CAPEX class": ["Low", "High"], "Risk": ["Low", "Low CAPEX — proven"]})
    out = _scrub_value(df)
    assert list(out.columns) == ["Option", "Risk"] and out["Risk"].tolist() == ["Low", "Proven"]
    rows = _scrub_value([{"Dimension": "Footprint", "A": "small"}, {"Dimension": "OPEX", "A": "low"}])
    assert rows == [{"Dimension": "Footprint", "A": "small"}]


def test_filter_is_off_when_costs_are_on():
    import types
    fake = types.SimpleNamespace()
    set_costs_enabled(True)
    try:
        assert scrub_text("Low CAPEX — simple retrofit.") == "Low CAPEX — simple retrofit."
        assert scrubbed(fake) is fake
    finally:
        set_costs_enabled(None)
    assert scrubbed(fake) is not fake


def test_every_advisory_string_comes_out_clean():
    """No cost wording survives the filter for any string literal in the advisory layers."""
    checked = 0
    for f in sorted(glob.glob(str(ROOT / "apps/wastewater_app/*.py"))):
        for n in ast.walk(ast.parse(open(f).read())):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and COST.search(n.value) and not KEEP.search(n.value):
                out = scrub_text(n.value)
                checked += 1
                assert not (COST.search(out) and not KEEP.search(out)), (Path(f).name, n.value[:100], out[:100])
    assert checked > 150


def test_pages_show_no_cost_wording():
    try:
        from streamlit.testing.v1 import AppTest
        import pandas as pd
    except Exception:
        print("     (streamlit not installed: page rendering not checked)")
        return
    logging.disable(logging.CRITICAL)
    allowed = ("owner's costs",)            # the bill of quantities' own list of items not quantified

    def texts(at):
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
        walk(at.main)
        return out

    try:
        for page in ("page_04_results", "page_05_comparison", "page_11_decision", "page_12_scoring",
                     "page_03_treatment_selection"):
            for active in ("0", "2"):
                os.environ["WP_PAGE"], os.environ["WP_ACTIVE"] = page, active
                at = AppTest.from_file(str(ROOT / "tests/support/page_harness.py"), default_timeout=240)
                at.run()
                assert not at.exception, (page, [str(e.value)[:200] for e in at.exception])
                tx = texts(at)
                assert len(tx) > 50, (page, len(tx))          # the page still has its content
                bad = [l[:140] for t in tx for l in str(t).split("\n")
                       if COST.search(l) and not KEEP.search(l) and not any(a in l for a in allowed)]
                assert not bad, (page, active, bad[:4])
                if page == "page_04_results":
                    joined = "\n".join(tx)
                    assert "Affordability" not in joined and "Financial" not in joined
                    assert "Stabilisation Options" in joined or "Risk" in joined
    finally:
        logging.disable(logging.NOTSET)
        os.environ.pop("WP_ACTIVE", None)


if __name__ == "__main__":
    tests = [(k, v) for k, v in globals().items() if k.startswith("test_") and callable(v)]
    failed = 0
    for name, t in tests:
        try:
            t(); print(f"  ✅ {name}")
        except Exception as e:                                   # noqa: BLE001
            failed += 1; print(f"  ❌ {name}: {e!r}"[:700])
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
