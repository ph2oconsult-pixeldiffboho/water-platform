"""
WaterPoint decides on primary clarifiers itself.

For BNR and MABR + BNR the engine sizes the option with and without primary
clarifiers and includes them only where every condition holds: digestion on
site, plant large enough, no extra supplemental carbon, effluent not affected,
net energy lower. The user can overrule it either way.
"""
import ast
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from core.project.project_model import DomainType
from core.assumptions.assumptions_manager import AssumptionsManager
from domains.wastewater.domain_interface import WastewaterDomainInterface
from domains.wastewater.input_model import WastewaterInputs
from domains.wastewater import primary_clarifier_decision as pcd

CODES = ("bnr", "mabr_bnr")
WEAK_N = dict(influent_tkn_mg_l=30.0, influent_nh4_mg_l=20.0)       # carbon-rich sewage: primaries need no methanol


def _run(code, params=None, assumptions=None, **inputs):
    a = AssumptionsManager().load_defaults(DomainType.WASTEWATER)
    a.engineering_assumptions.update(assumptions or {})
    inputs.setdefault("design_flow_mld", 10.0)
    calc = WastewaterDomainInterface(a).run_scenario(WastewaterInputs(**inputs), [code], {code: params or {}})
    return calc.technology_results[code]


def _decision(t):
    return t.performance.additional["primary_clarifier_decision"]


def _check(t, name):
    return next(c for c in _decision(t)["checks"] if c["name"] == name)


def test_engine_includes_primaries_when_every_condition_holds():
    for code in CODES:
        t = _run(code, anaerobic_digestion_available=True, **WEAK_N)
        d = _decision(t)
        assert d["mode"] == "auto" and d["decided_by"] == "engine" and d["include"] is True, (code, d["summary"])
        assert [c["name"] for c in d["checks"]] == ["Sludge route", "Scale", "Carbon", "Effluent", "Energy"]
        assert all(c["passed"] for c in d["checks"])
        assert t.performance.additional["include_primary_clarifier"] is True
        without, with_pc = d["figures"]["without"], d["figures"]["with"]
        # the plant returned is the plant with primaries: its own figures, not a label
        assert t.performance.reactor_volume_m3 == with_pc["reactor_volume_m3"] < without["reactor_volume_m3"] * 0.7
        assert round(t.energy.net_kwh_day) == with_pc["net_energy_kwh_day"] < without["net_energy_kwh_day"]
        assert t.energy.generation_kwh_day > 0 and t.performance.additional["primary_clarifier_area_m2" if code == "bnr" else "clarifier_area_m2"] > 0
        assert "included by the engine" in d["summary"]
        assert any("included by the engine" in n for n in t.notes.assumptions)


def test_engine_leaves_primaries_out_and_says_which_condition_failed():
    cases = (
        ("Sludge route", dict(**WEAK_N), "No anaerobic digestion on site"),
        ("Scale", dict(design_flow_mld=3.0, anaerobic_digestion_available=True, **WEAK_N), "3 ML/d against a minimum of 5 ML/d"),
        ("Carbon", dict(anaerobic_digestion_available=True), "kg/d methanol with primaries against"),
    )
    for code in CODES:
        for name, inputs, text in cases:
            t = _run(code, **inputs)
            d = _decision(t)
            assert d["include"] is False and d["decided_by"] == "engine", (code, name)
            assert _check(t, name)["passed"] is False and text in d["summary"], (code, name, d["summary"])
            assert not t.performance.additional["include_primary_clarifier"] and t.energy.generation_kwh_day == 0
            assert t.performance.reactor_volume_m3 == d["figures"]["without"]["reactor_volume_m3"]
    # effluent: strong sewage, where primaries push BNR total nitrogen over its target
    t = _run("bnr", anaerobic_digestion_available=True, influent_bod_mg_l=350.0)
    assert _decision(t)["include"] is False and _check(t, "Effluent")["passed"] is False
    assert "TN" in _check(t, "Effluent")["detail"] and "target 10" in _check(t, "Effluent")["detail"]
    assert t.performance.effluent_tn_mg_l <= 10.0


def test_defaults_are_unchanged_by_the_engine_decision():
    # default inputs: no digestion, so the engine leaves primaries out, as before
    for code in CODES:
        auto = _run(code)
        off = _run(code, {"primary_clarifier_mode": "exclude"})
        assert _decision(auto)["include"] is False and _decision(off)["decided_by"] == "user"
        assert auto.performance.reactor_volume_m3 == off.performance.reactor_volume_m3
        assert auto.energy.net_kwh_day == off.energy.net_kwh_day


def test_user_can_overrule_the_engine_either_way():
    for code in CODES:
        # engine would include, user leaves out
        t = _run(code, {"primary_clarifier_mode": "exclude"}, anaerobic_digestion_available=True, **WEAK_N)
        d = _decision(t)
        assert (d["include"], d["decided_by"], d["mode"]) == (False, "user", "exclude") and not d["checks"]
        # engine would leave out, user includes: both the new mode and the old tick-box
        for params in ({"primary_clarifier_mode": "include"}, {"include_primary_clarifier": True}):
            t = _run(code, params)
            d = _decision(t)
            assert (d["include"], d["decided_by"], d["mode"]) == (True, "user", "include"), (code, params)
            assert t.performance.additional["include_primary_clarifier"] is True
    assert pcd.resolve_mode(type("X", (), {"include_primary_clarifier": False, "primary_clarifier_mode": "nonsense"})()) == "auto"


def test_no_energy_credit_without_digestion():
    for code in CODES:
        no_ad = _run(code, {"primary_clarifier_mode": "include"})
        ad = _run(code, {"primary_clarifier_mode": "include"}, anaerobic_digestion_available=True)
        assert no_ad.energy.generation_kwh_day == 0 and ad.energy.generation_kwh_day > 0
        assert any("without anaerobic digestion" in w for w in no_ad.notes.warnings)
        assert any("Digester and CHP capacity" in n and "not sized" in n for n in ad.notes.limitations)
        assert no_ad.performance.reactor_volume_m3 == ad.performance.reactor_volume_m3


def test_primary_clarifier_follows_the_input_peak_factor():
    areas = {pf: _run("bnr", {"primary_clarifier_mode": "include"}, peak_flow_factor=pf)
             .performance.additional["primary_clarifier_area_m2"] for pf in (1.5, 3.0)}
    assert abs(areas[1.5] - 10000 * 1.5 / 24 / 1.5) <= 1 and abs(areas[3.0] - 2 * areas[1.5]) <= 1, areas
    assert "flow * 2.5 / 24.0" not in (ROOT / "domains/wastewater/technologies/bnr.py").read_text()


def test_thresholds_are_editable_assumptions():
    inputs = dict(design_flow_mld=3.0, anaerobic_digestion_available=True, **WEAK_N)
    assert _decision(_run("bnr", **inputs))["include"] is False
    assert _decision(_run("bnr", assumptions={"primary_clarifier_min_flow_mld": 2.0}, **inputs))["include"] is True
    carbon = dict(anaerobic_digestion_available=True)
    assert _decision(_run("bnr", **carbon))["include"] is False
    assert _decision(_run("bnr", assumptions={"primary_clarifier_methanol_tolerance_kg_d": 500.0}, **carbon))["include"] is True


def test_decision_reaches_the_scenario_the_boq_and_the_pages():
    from tests.support.sample_project import make_project
    from core.boq import boq_for_scenario
    project = make_project(techs=(("bnr", "BNR"), ("mabr_bnr", "MABR")), anaerobic_digestion_available=True, **WEAK_N)
    for s in project.scenarios.values():
        code = s.treatment_pathway.technology_sequence[0]
        d = s.domain_specific_outputs["technology_performance"][code]["primary_clarifier_decision"]
        assert d["include"] is True and len(d["checks"]) == 5
        boq = boq_for_scenario(s)
        assert boq.find("Primary clarifier") is not None, s.scenario_name
        assert any("included by the engine" in n for n in boq.process_assumptions)
    plain = make_project(techs=(("bnr", "BNR"),))
    s = next(iter(plain.scenarios.values()))
    assert boq_for_scenario(s).find("Primary clarifier") is None
    for page, needles in (("page_03_treatment_selection.py", ("Engine decides", "primary_clarifier_mode")),
                          ("page_02_inputs.py", ("Anaerobic digestion on site", "anaerobic_digestion_available")),
                          ("page_04_results.py", ("How the engine decided on primary clarifiers",))):
        src = (ROOT / "apps/wastewater_app/pages" / page).read_text()
        ast.parse(src)
        assert all(n in src for n in needles), page
    assert "Include primary clarifier (with AD + CHP energy credit)" not in \
        (ROOT / "apps/wastewater_app/pages/page_03_treatment_selection.py").read_text()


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
