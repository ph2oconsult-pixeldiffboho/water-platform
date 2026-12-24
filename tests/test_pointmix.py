"""PointMix in AquaPoint: the hydraulic and mixing toolkit carried as a self-contained page."""
import json
import math
import re
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apps.drinking_water_app.pointmix import HTML_PATH, MODULES, load_html

HTML = load_html()
BASELINE = json.loads((ROOT / "tests/data/pointmix_baseline.json").read_text(encoding="utf-8"))["readouts"]


def test_file_is_present_and_named_pointmix():
    assert HTML_PATH.exists() and len(HTML) > 150_000
    assert re.search(r"<title>PointMix[^<]*</title>", HTML)
    assert "PointOS" not in HTML


def test_no_plant_names_in_the_toolkit():
    for name in ("healesville", "crosby", "east bank", "eastbank"):
        assert name not in HTML.lower(), name


def test_all_nineteen_modules_are_in_the_navigation():
    tabs = re.findall(r'<button[^>]*data-t="([a-z0-9]+)"', HTML)
    assert tabs == [k for k, _ in MODULES] and len(tabs) == 19
    for key in ("cov", "pdose", "chan", "jet", "weir"):
        assert key in tabs


def test_file_is_self_contained():
    links = set(re.findall(r"https?://[^\"' )<]+", HTML))
    assert links <= {"http://www.w3.org/2000/svg"}, links          # no CDN, fonts or trackers
    assert "<script src=" not in HTML and "@import" not in HTML


def _cor(key):
    m = re.search(key + r":\{A:([\d.eE+-]+),a:([\d.eE+-]+),b:([\d.eE+-]+),c:([\d.eE+-]+)", HTML)
    assert m, key
    return [float(x) for x in m.groups()]


def test_pipe_mixer_correlations_are_carried_unchanged():
    assert _cor("km1") == [0.96, -0.1, 0.03, -1.9]                 # Kenics
    assert _cor("hev1") == [31.5, -0.2, -0.15, -1.7]               # HEV
    assert _cor("smv") == [0.3, -0.02, -0.01, -1.6]                # SMV
    A, a, b, c = _cor("km1")
    assert abs(A * 5.09e5 ** a * 60 ** b * 2 ** c - 0.0782) < 0.001


def test_channel_and_weir_correlations_reproduce_reference_values():
    m = re.search(r"p225:\s*\{A:([\d.]+),\s*d:([\d.-]+),\s*a:([\d.-]+),\s*b:([\d.-]+),\s*c:([\d.-]+)", HTML)
    A, d, a, b, c = (float(x) for x in m.groups())
    assert (A, d, a, b, c) == (48.0, -0.2, -1.1, 0.7, -0.2)
    assert abs(A * 1 ** d * 49990 ** a * 1000 ** b * 2 ** c - 0.0357) < 0.0002      # Eq 10.3, in range
    assert "7.1e4" in HTML and "CH_AMIN=350" in HTML                                # fitted-range limits kept
    assert "0.023·α^0.15·Δh^-0.24" in HTML
    assert abs(0.023 * 1000 ** 0.15 * 0.175 ** -0.24 - 0.0985) < 0.0002


def test_registered_as_an_aquapoint_page():
    try:
        import streamlit  # noqa: F401
    except Exception:
        print("     (streamlit not installed: registration not checked)")
        return
    from apps.drinking_water_app.app import PAGES
    assert PAGES["pointmix"]["label"] == "PointMix" and callable(PAGES["pointmix"]["render"])
    assert PAGES["pointmix"]["number"] == 12
    assert PAGES["residuals_balance"]["number"] == max(p["number"] for p in PAGES.values())      # added after PointMix
    assert "filter_comparator" in PAGES


def test_page_renders():
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        print("     (streamlit not installed: page rendering not checked)")
        return
    import logging
    logging.disable(logging.CRITICAL)
    try:
        at = AppTest.from_file(str(ROOT / "tests/support/pointmix_harness.py"), default_timeout=60)
        at.run()
        assert not at.exception, [str(e.value)[:200] for e in at.exception]
        assert any("PointMix" in str(m.value) for m in at.markdown)
        assert any(getattr(b, "label", "").startswith("⬇ Download PointMix") for b in at.get("download_button"))
    finally:
        logging.disable(logging.NOTSET)


def test_calculations_match_the_baseline_in_a_browser():
    """Loads the page headlessly, opens every module and compares all default readouts."""
    import os
    chrome = next((p for p in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser")
                   if os.path.exists(p)), None)
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        sync_playwright = None
    if not sync_playwright or not chrome:
        print("     (no headless browser available: calculations not re-run)")
        return
    js = ("()=>{const o={};document.querySelectorAll('[id]').forEach(e=>{const id=e.id;"
          "if(/^ro-|-ro-|^ro_/.test(id)||e.classList.contains('statusbar')||/status$/.test(id))"
          "o[id]=(e.innerText||'').trim();});return o}")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=chrome, args=["--no-sandbox"])
        pg = b.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto("file://" + str(HTML_PATH))
        pg.wait_for_timeout(600)
        for key, _ in MODULES:
            pg.click(f'#nav button[data-t="{key}"]')
            pg.wait_for_timeout(60)
        got = pg.evaluate(js)
        b.close()
    assert not errors, errors
    assert len(got) == len(BASELINE) > 100
    diff = {k: (BASELINE[k], got.get(k)) for k in BASELINE if BASELINE[k] != got.get(k)}
    assert not diff, list(diff.items())[:3]
    assert got["ch-ro-cov"] == "0.0115"                           # channel mixer held at the validated limit


if __name__ == "__main__":
    tests = [(k, v) for k, v in globals().items() if k.startswith("test_") and callable(v)]
    failed = 0
    for name, t in tests:
        try:
            t(); print(f"  ✅ {name}")
        except Exception as e:                                   # noqa: BLE001
            failed += 1; print(f"  ❌ {name}: {e!r}"[:500])
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
