"""
UI navigation and page-integrity checks for the suite launcher.

Covers the faults found in the December 2026 UI review:
  - every WaterPoint page module compiles and, if it has render(), is reachable
    from the launcher menu
  - the launcher does not force the sidebar closed
  - AquaPoint technology cards use a real container, not a raw <div> wrapper
  - the BioPoint ITS upgrade list does not depend on a missing attribute
"""
import ast
import pathlib
import py_compile
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MAIN = (ROOT / "apps" / "main_app.py").read_text()
WW_PAGES = ROOT / "apps" / "wastewater_app" / "pages"


def _has_render(path):
    tree = ast.parse(path.read_text())
    return any(isinstance(n, ast.FunctionDef) and n.name == "render" for n in tree.body)


def test_all_page_modules_compile():
    for app in ("wastewater_app", "drinking_water_app", "biosolids_app", "prw_app"):
        d = ROOT / "apps" / app
        if not d.exists():
            continue
        for f in sorted(d.rglob("*.py")):
            py_compile.compile(str(f), doraise=True)


def test_every_waterpoint_page_is_in_the_launcher_menu():
    missing = []
    for f in sorted(WW_PAGES.glob("page_*.py")):
        if not _has_render(f):
            continue
        key = f.stem[len("page_"):]
        if f'"{key}"' not in MAIN or f"import {f.stem}" not in MAIN:
            missing.append(f.stem)
    assert not missing, f"pages with render() not routed by the launcher: {missing}"


def test_launcher_menu_keys_all_have_a_route():
    block = MAIN[MAIN.index('elif _active == "wastewater"'):]
    menu = block[block.index("PAGES = {"):block.index("}", block.index("PAGES = {"))]
    keys = re.findall(r':\s*"([0-9][0-9a-z_]+)"', menu)
    assert len(keys) >= 19, keys
    for k in keys:
        assert f'page_key == "{k}"' in block, f"menu entry {k} has no route"


def test_sidebar_is_not_forced_closed():
    assert 'initial_sidebar_state="collapsed"' not in MAIN
    assert 'initial_sidebar_state="auto"' in MAIN


def test_aquapoint_technology_cards_use_a_container():
    src = (ROOT / "apps" / "drinking_water_app" / "pages" / "page_03_technology_selection.py").read_text()
    assert "st.container(border=True)" in src
    assert "#111d2b" not in src and "#0d1e30" not in src
    assert 'st.markdown("</div>", unsafe_allow_html=True)' not in src


def test_biopoint_its_upgrade_list_survives_missing_flowsheet_name():
    from apps.biosolids_app.engine.its_classification import ITSClassificationResult
    c = ITSClassificationResult(system_name="Pyrolysis", pathway_type="pyrolysis")
    assert not hasattr(c, "flowsheet_name")
    src = (ROOT / "apps" / "biosolids_app" / "pages" / "page_04_pathways.py").read_text()
    assert "c.flowsheet_name" not in src


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn(); print(f"  PASS {fn.__name__}")
        except Exception as e:  # noqa: BLE001
            failed += 1; print(f"  FAIL {fn.__name__}: {e}")
    print(f"{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
