"""
AquaPoint can be checked by someone who did not build it.

1. The values register in docs/ is the one the engine produces now.
2. The worked example in the basis of calculation is the one the engine produces now, and
   its hand calculations agree with the engine's results.
3. Every file and function the basis of calculation names exists.
4. The in-app manual shows both documents from the files and names the current options.
5. No plant or client name is held in either document or anywhere in the AquaPoint code.
"""
import logging
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from apps.drinking_water_app.engine import basis_register as B

APP = ROOT / "apps" / "drinking_water_app"


def test_register_is_the_one_the_engine_produces():
    assert B.REGISTER_PATH.exists(), "run: python3 -m apps.drinking_water_app.engine.basis_register --write"
    assert B.REGISTER_PATH.read_text() == B.render(), "values register is out of date: regenerate it"
    secs = B.sections()
    assert len(secs) == 9 and sum(len(r) for _t, _w, r in secs) > 350
    kinds = {r[3].split(":")[0].split(" (")[0].split(" sizing")[0] for _t, _w, rows in secs for r in rows}
    assert kinds == {"guideline", "stoichiometry", "standard", "planning value", "score", "weight"}


def test_register_reads_the_engine_not_a_copy():
    from apps.drinking_water_app.engine import calculations as C
    from apps.drinking_water_app.engine.reasoning import scorer as S, lrv as L
    text = B.render()
    assert f"| Removal by daf: turbidity_ntu | {C.REMOVAL_EFFICACY['daf']['turbidity_ntu']:g} |" in text
    assert f"| Filtered water turbidity target the filtration credit depends on | {L.ADWG_FILTERED_TURBIDITY_NTU:g} |" in text
    # a change in the engine shows in the register
    old = S.DAF_BUILDING_FOOTPRINT_PENALTY
    try:
        S.DAF_BUILDING_FOOTPRINT_PENALTY = 3
        assert "| DAF building footprint penalty | 3 |" in B.render()
    finally:
        S.DAF_BUILDING_FOOTPRINT_PENALTY = old
    assert f"| DAF building footprint penalty | {old} |" in B.render()
    # the weights the scorer uses are the ones registered
    assert abs(sum(S.TIER2_WEIGHTS.values()) - 1) < 1e-9 and abs(sum(S.TIER3_WEIGHTS.values()) - 1) < 1e-9
    assert abs(sum(S.TIER4_WEIGHTS.values()) - 1) < 1e-9 and abs(sum(S.OVERALL_WEIGHTS.values()) - 1) < 1e-9


def test_worked_example_is_current_and_its_hand_calculations_agree():
    doc = B.BASIS_PATH.read_text()
    assert B.basis_with_example(doc) == doc, "worked example is out of date: regenerate it"
    ex = B.worked_example()
    # each hand calculation against the engine value printed beside it
    turb = re.search(r"leaving ([\d.]+)\. Engine: ([\d.]+) NTU", ex)
    assert abs(float(turb.group(1)) - float(turb.group(2))) < 0.005
    terms = [float(x) for x in re.findall(r"= ([\d.]+)[;.]", ex.split("**Solids produced.**")[1].split("Sum, engine")[0])]
    total = float(re.search(r"Sum, engine: ([\d.]+) mg/L", ex).group(1))
    assert len(terms) == 7 and abs(sum(terms) - total) < 0.02
    carry = re.search(r"= ([\d.]+)\. Engine: ([\d.]+) mg/L\.", ex.split("**Solids reaching the filters.**")[1])
    assert abs(float(carry.group(1)) - float(carry.group(2))) < 0.01
    mn = ex.split("**Manganese")[1]
    parts = [float(x) for x in re.findall(r"= ([\d.]+)[;.]", mn.split("Engine:")[0])]
    assert abs(sum(parts) - float(re.search(r"Engine: ([\d.]+) ug/L", mn).group(1))) < 0.02
    energy = ex.split("**Energy.**")[1]
    assert abs(sum(float(x) for x in energy.split("=")[0].split("+")) - float(re.search(r"= ([\d.]+) kWh/ML", energy).group(1))) < 0.01
    score = ex.split("**Train score.**")[1]
    weighted = sum(float(a) * float(b) for a, b in re.findall(r"([\d.]+) x (0\.\d+)", score))
    assert abs(weighted - float(re.search(r"Engine: ([\d.]+) of 100", score).group(1))) < 0.2


def test_everything_the_basis_names_exists():
    doc = B.BASIS_PATH.read_text()
    for path in set(re.findall(r"`((?:engine|filter_comparator)/[\w/]+\.py)`", doc)):
        assert (APP / path).exists(), path
    for path in ("core/costing/cost_mode.py", "run_tests.py", "tests/test_aquapoint_basis.py"):
        assert path in doc and (ROOT / path).exists(), path
    from apps.drinking_water_app.engine import calculations as C
    from apps.drinking_water_app.engine.reasoning import engine as E
    for fn in ("run_full_analysis", "screen_technology_feasibility", "assess_treatment_performance", "manganese_removal",
               "manganese_ladder", "calculate_chemical_use", "calculate_energy", "assess_environmental", "assess_risk",
               "calculate_mca_score"):
        assert f"`{fn}" in doc and callable(getattr(C, fn)), fn
    assert "run_reasoning_engine" in doc and callable(E.run_reasoning_engine)
    assert "aquapoint_values_register.md" in doc
    for heading in ("## 1. How to check AquaPoint yourself", "## 5. What can and cannot be relied on", "### Known limits",
                    "### Where values come from", "## 6. Worked example"):
        assert heading in doc, heading
    assert "**Uncalibrated.**" in doc


def test_manual_shows_the_documents_and_the_current_options():
    src = (APP / "pages" / "page_08_manual.py").read_text()
    assert "BASIS_PATH.read_text()" in src and "REGISTER_PATH.read_text()" in src        # shown from the files, not copied
    assert "11 archetypes (A–K)" in src and "9 archetypes (A–I)" not in src
    for word in ("DAFF (flotation over filtration)", "Densadeg", "Actiflo", "ADWG health-based targets basis",
                 "### Residuals system", "capped at 10% of the raw water flow", "Only DAF and Densadeg sludge goes straight to the sludge tank",
                 "Piling, ground improvement and anti-flotation measures are not included", "not a structural design"):
        assert word in src, word
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=300)
    at.session_state["ap_page"] = "manual"
    at.run()
    assert not at.exception, [str(e.value)[:300] for e in at.exception]
    shown = " ".join(m.value for m in at.markdown)
    assert "AquaPoint basis of calculation" in shown and "AquaPoint values register" in shown and "Worked example" in shown


def test_no_plant_or_client_names_in_the_documents():
    names = ("wurdee", "barwon", "capalaba", "seqwater", "north pine", "kilcoy", "winneke", "prospect", "united utilities",
             "healesville", "mt crosby", "east bank", "rosedale")
    for path in (B.BASIS_PATH, B.REGISTER_PATH):
        low = path.read_text().lower()
        assert not [n for n in names if n in low], path.name


def test_no_plant_or_client_names_in_the_aquapoint_code():
    names = ("wurdee", "barwon", "capalaba", "seqwater", "north pine", "kilcoy", "winneke", "prospect ", "prospect:", "pptp",
             "united utilities", "healesville", "mt crosby", "east bank", "rosedale", "wyaralong", "sjhjv", "acciona",
             "broken hill")
    found = []
    for path in sorted(list(APP.rglob("*.py")) + list(APP.rglob("*.md"))):
        low = path.read_text().lower()
        found += [(str(path.relative_to(APP)), n.strip()) for n in names if n in low]
    assert not found, found
    # the values those comments sat beside are unchanged
    from apps.drinking_water_app.engine.constants import CHEMICAL_DOSES_mg_L as D
    assert (D["kmno4"]["low"], D["kmno4"]["typical"], D["kmno4"]["high"]) == (0.5, 1.5, 4.0)
    assert (D["polydadmac"]["low"], D["polydadmac"]["typical"], D["polydadmac"]["high"]) == (0.5, 1.5, 3.0)
    assert (D["ferric_chloride"]["concentration_pct"], D["ferric_chloride"]["density_t_m3"]) == (42, 1.49)


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn(); print(f"  PASS  {name}")
        except Exception as e:                       # noqa: BLE001
            failed += 1; print(f"  FAIL  {name}: {type(e).__name__}: {str(e)[:600]}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
