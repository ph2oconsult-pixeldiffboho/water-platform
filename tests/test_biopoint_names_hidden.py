"""
BioPoint keeps its project basis in the code, and shows no non-public name on a screen or in a report.

The engine's calibration records, constants and their comments still name the plants they come
from: that is deliberate, and it is what lets the basis be traced. What reaches a user is text
held in string literals, and no string literal in the BioPoint app names the non-public plant,
its owner, the consultant or the vendor memo's document number. Public sources stay named.
"""
import ast
import logging
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

APP = ROOT / "apps" / "biosolids_app"
for _p in (str(ROOT), str(APP)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
HIDDEN = re.compile(r"\bETP\b|Melbourne|Eastern Treatment|Rosedale|\bDTRLE\b|Aurecon|10590-ZME")
PAGES = ("page_01_inputs", "page_07_mad", "page_11_report", "page_12_separate", "page_13_strategy")


def _strings(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.lineno, node.value


def test_no_displayed_text_names_a_non_public_plant_or_client():
    found = [(str(p.relative_to(APP)), line, HIDDEN.search(text).group(0))
             for p in sorted(APP.rglob("*.py")) for line, text in _strings(p) if HIDDEN.search(text)]
    assert not found, found[:20]


def test_the_basis_is_still_in_the_code_and_unchanged():
    from apps.biosolids_app.engine import biopoint_v2_spine as S
    # presets keep their code names and their figures; only the label a user sees has changed
    assert S.ETP["name"].startswith("Plant A") and (S.ETP["PS_tds"], S.ETP["WAS_tds"], S.ETP["digester_vol_m3"]) == (120.7, 98.8, 64000.0)
    assert S.ROSEDALE["name"].startswith("Plant B") and (S.ROSEDALE["PS_tds"], S.ROSEDALE["WAS_tds"]) == (15.1, 7.6)
    assert S.MANGERE["name"].startswith("Mangere")                                   # public: named
    src = (APP / "engine" / "biopoint_v2_spine.py").read_text()
    assert "ETP_CAL" in src and "ETP_THP_2015" in src                                # calibration records keep their names


def test_public_sources_stay_named():
    text = " ".join(t for p in sorted((APP / "engine").glob("*.py")) for _l, t in _strings(p))
    for name in ("Mangere", "Ozwater", "Antwerp", "Cambi"):
        assert name in text, name


def test_pages_render_without_the_names():
    from streamlit.testing.v1 import AppTest
    for mod in PAGES:
        at = AppTest.from_file(str(ROOT / "tests" / "support" / "biopoint_harness.py"), default_timeout=300)
        at.session_state["bp_page_mod"] = mod
        at.run()
        assert not at.exception, (mod, [str(e.value)[:300] for e in at.exception])
        shown = []
        for kind in ("markdown", "caption", "info", "warning", "error", "success", "title", "header", "subheader", "text"):
            shown += [str(getattr(el, "value", "")) for el in getattr(at, kind, [])]
        for kind in ("selectbox", "radio", "multiselect"):
            for el in getattr(at, kind, []):
                shown += [str(el.label)] + [str(o) for o in getattr(el, "options", [])]
        hit = [s[:120] for s in shown if HIDDEN.search(s)]
        assert not hit, (mod, hit[:5])


def test_generated_report_carries_no_hidden_name():
    import io
    from streamlit.testing.v1 import AppTest
    from pypdf import PdfReader
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "biopoint_harness.py"), default_timeout=600)
    at.session_state["bp_page_mod"] = "page_07_mad"; at.run()
    [b for b in at.button if "Run" in b.label][0].click().run()
    at.session_state["bp_page_mod"] = "page_09_compare"; at.run()
    [b for b in at.button if "Run Comparison" in b.label][0].click().run()
    at.session_state["bp_page_mod"] = "page_11_report"; at.run()
    [b for b in at.button if "Generate Tier 1" in b.label][0].click().run()
    assert not at.exception, [str(e.value)[:300] for e in at.exception]
    text = " ".join(" ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(bytes(at.session_state["t1_report_pdf"]))).pages).split())
    assert len(text) > 5000
    hit = sorted({m.group(0) for m in HIDDEN.finditer(text)})
    assert not hit, hit


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn(); print(f"  PASS  {name}")
        except Exception as e:                       # noqa: BLE001
            failed += 1; print(f"  FAIL  {name}: {type(e).__name__}: {str(e)[:700]}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
