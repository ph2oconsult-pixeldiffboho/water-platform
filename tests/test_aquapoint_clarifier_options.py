"""
AquaPoint clarifier options: DAF, Densadeg and Actiflo.

1. Densadeg and Actiflo are two separate options, in the source water reasoning and in the
   treatment train, each with its own bill of quantities.
2. Inside 200,000 algal cells/mL they score level with DAF on algae, and the preferred
   option on an algae water is the highest scorer of the three. Above it only DAF remains.
3. DAF is housed: its building is in the bill of quantities and counts against it on footprint.
"""
import logging
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from core.costing.cost_mode import set_costs_enabled
from apps.drinking_water_app.engine import run_full_analysis
from apps.drinking_water_app.engine.boq import DWBasis
from apps.drinking_water_app.engine.constants import TECHNOLOGIES, TECHNOLOGY_RISK
from apps.drinking_water_app.engine.reasoning import SourceWaterInputs, run_reasoning_engine, ARCHETYPES
from apps.drinking_water_app.engine.reasoning import scorer as SC
from apps.drinking_water_app.engine.reasoning import lrv as L

BLOOM = dict(source_type="reservoir", turbidity_median_ntu=3.0, turbidity_p95_ntu=6.0, turbidity_p99_ntu=10.0,
             algae_risk="confirmed_bloom", cyanobacteria_confirmed=True)
SW = {"turbidity_ntu": 8.0, "toc_mg_l": 6.0, "tds_mg_l": 150, "hardness_mg_l": 60, "iron_mg_l": 0.5,
      "manganese_mg_l": 0.05, "colour_hu": 20, "algal_cells_ml": 50000}


def _reason(**kw):
    return run_reasoning_engine(SourceWaterInputs(**kw))


def _score(r, key):
    return next(s for s in r.scores if s.archetype_key == key)


def _train(clarifier, sw=SW, flow=50.0):
    set_costs_enabled(None)
    return run_full_analysis({"plant_type": "conventional", "flow_ML_d": flow, "peak_factor": 1.0, "source_water": dict(sw),
                              "selected_technologies": ["coagulation_flocculation", clarifier, "rapid_gravity_filtration",
                                                        "uv_disinfection", "chlorination", "sludge_thickening"],
                              "coagulant": "alum", "project_name": clarifier, "adwg_source_category": 3})


# ── 1. two separate options ──────────────────────────────────────────────────

def test_densadeg_and_actiflo_are_separate_options():
    assert ARCHETYPES["C"]["label"] == "Densadeg Clarification + Filtration"
    assert ARCHETYPES["J"]["label"] == "Actiflo Clarification + Filtration"
    assert not any("Densadeg / Actiflo" in a["label"] for a in ARCHETYPES.values())
    r = _reason()
    keys = [a.key for a in r.archetype_selection.viable_archetypes]
    assert "C" in keys and "J" in keys
    assert L.ARCHETYPE_DEFAULT_BARRIERS["C"][1] == "densadeg" and L.ARCHETYPE_DEFAULT_BARRIERS["J"][1] == "actiflo"
    for table in (SC.VARIABILITY_ROBUSTNESS, SC.EVENT_RESPONSE, SC.BARRIER_REDUNDANCY, SC.CAPEX_SCORES,
                  SC.EXPANDABILITY_SCORES, SC.DELIVERY_RISK_SCORES):
        assert "J" in table and "C" in table
    # only Densadeg softens
    hard = _reason(hardness_median_mg_l=350.0)
    excluded = {a.key: a.exclusion_reasons for a in hard.archetype_selection.excluded_archetypes}
    assert "J" in excluded and "not suitable" in excluded["J"][0] and "C" not in excluded
    c = next(a for a in hard.archetype_selection.viable_archetypes if a.key == "C")
    assert any("SOFTENING MODE" in t for t in c.inclusion_rationale)
    # the retrofit rule chooses between the two, not a merged option
    retro = _reason(is_retrofit=True)
    assert retro.archetype_selection.recommendation_candidates == ["C", "J"]
    assert retro.preferred_archetype_key in ("C", "J") and "score level" in retro.preferred_archetype_rationale


def test_both_are_train_technologies_with_their_own_quantities():
    for key in ("densadeg", "actiflo"):
        assert key in TECHNOLOGIES and key in TECHNOLOGY_RISK and "200,000 cells/mL" in TECHNOLOGIES[key]["description"]
    b = DWBasis()
    qh = 50.0 * 1000 / 24
    den, act = _train("densadeg"), _train("actiflo")
    d, a = den["boq"], act["boq"]
    assert abs(d.find("Densadeg: lamella settling area").quantity - qh / b.densadeg_rise_m_h) < 0.1
    assert abs(a.find("Ballasted clarifier: settling area").quantity - qh / b.actiflo_rise_m_h) < 0.1
    assert d.find("Sludge recirculation pumps") and d.find("Reactor turbines") and d.find("Hydrocyclones") is None
    assert a.find("Hydrocyclones") and a.find("Microsand, first fill") and a.find("Powdered activated carbon") is None
    assert d.find("DAF building: floor area") is None and a.find("DAF building: floor area") is None
    for res, key in ((den, "densadeg"), (act, "actiflo")):
        chems = res["chemical_use"]["chemicals"]
        assert "polymer" in chems and "alum" in chems                       # both need polymer
        assert res["feasibility"][key]["feasible"] is True
        assert res["filter_capacity"]["clarifier"] == key and res["filter_capacity"]["status"] == "adequate"
        assert res["lrv"]["credited_high"]["protozoa"] == 8.0 and res["lrv"]["meets"]   # conventional filtration 4 + UV 4
    # Actiflo cannot be paired with softening
    set_costs_enabled(None)
    soft = run_full_analysis({"plant_type": "conventional", "flow_ML_d": 50.0, "peak_factor": 1.0, "source_water": dict(SW),
                              "selected_technologies": ["coagulation_flocculation", "chemical_softening", "actiflo",
                                                        "rapid_gravity_filtration", "chlorination"], "coagulant": "alum"})
    assert soft["feasibility"]["actiflo"]["feasible"] is False


# ── 2. level with DAF on algae up to 200,000 cells/mL ────────────────────────

def test_level_with_daf_on_algae_inside_the_range():
    assert SC.HIGH_RATE_CLARIFIER_ALGAE_LIMIT == 200_000
    for cells in (0.0, 50_000.0, 140_000.0, 200_000.0):
        r = _reason(algal_cells_per_ml=cells, **BLOOM)
        d, c, j = _score(r, "D"), _score(r, "C"), _score(r, "J")
        for s in (c, j):
            assert (s.variability_robustness, s.event_response) == (d.variability_robustness, d.event_response) == (8, 8), cells
        # what is left between them is not algae: barrier count, residuals, footprint and delivery
        assert c.overall_score == j.overall_score and abs(d.overall_score - c.overall_score) <= 0.2, (cells, d.overall_score, c.overall_score)
        assert abs(c.tier2_score - (d.tier2_score - 0.25 * (d.barrier_redundancy - c.barrier_redundancy))) < 0.06
        # the algae module adds no float stream to a settling clarifier
        assert c.residuals_burden == d.residuals_burden
        assert r.archetype_selection.recommendation_candidates == ["D", "C", "J"]
        top = max(s.overall_score for s in (d, c, j))
        assert _score(r, r.preferred_archetype_key).overall_score == top
        assert "DAF, Densadeg and Actiflo all remove the cells" in r.preferred_archetype_rationale
        assert "B" in [a.key for a in r.archetype_selection.excluded_archetypes]          # conventional settling is not level
    # the same removal in the train analysis
    daf, den, act = _train("daf"), _train("densadeg"), _train("actiflo")
    out = lambda res: res["treatment_performance"]["predicted_quality"]["algal_cells_ml"]
    assert out(daf) == out(den) == out(act) < 0.02 * SW["algal_cells_ml"]


def test_turbidity_tips_the_choice_away_from_daf():
    calm = _reason(algal_cells_per_ml=50_000.0, **BLOOM)
    turbid = _reason(algal_cells_per_ml=50_000.0, **dict(BLOOM, turbidity_p95_ntu=120.0, turbidity_p99_ntu=300.0))
    assert _score(turbid, "D").overall_score < _score(calm, "D").overall_score
    assert _score(turbid, "C").overall_score == _score(calm, "C").overall_score
    assert turbid.preferred_archetype_key in ("C", "J")


def test_above_the_range_only_daf_remains():
    r = _reason(algal_cells_per_ml=250_000.0, **BLOOM)
    excluded = {a.key: a.exclusion_reasons for a in r.archetype_selection.excluded_archetypes}
    assert "C" in excluded and "J" in excluded and "200,000 cells/mL" in excluded["C"][0]
    assert r.preferred_archetype_key == "D" and r.archetype_selection.recommendation_candidates == []
    assert "above the 200,000 cells/mL range" in r.preferred_archetype_rationale
    for key in ("densadeg", "actiflo"):
        res = _train(key, dict(SW, algal_cells_ml=250_000))
        assert res["feasibility"][key]["feasible"] is False
    assert _train("daf", dict(SW, algal_cells_ml=250_000))["feasibility"]["daf"]["feasible"] is True
    # no algae: their own values, unchanged from the option they replace
    plain = _reason()
    assert (_score(plain, "C").variability_robustness, _score(plain, "C").event_response) == (7, 7)
    assert _score(plain, "C").overall_score == _score(plain, "J").overall_score


# ── 3. the DAF building ──────────────────────────────────────────────────────

def test_daf_building_is_measured_and_counts_on_footprint():
    b = DWBasis()
    res = _train("daf")
    boq = res["boq"]
    qh = 50.0 * 1000 / 24
    area = qh * (1 + b.daf_recycle_fraction) / b.daf_loading_m_h
    n = max(2, math.ceil(area / 100.0) + 1)
    cells_plan = area / (n - 1) * n
    floor = cells_plan * b.daf_building_area_factor
    side = math.sqrt(floor / 2.0)
    assert abs(boq.find("DAF building: floor area").quantity - floor) < 0.1
    assert abs(boq.find("DAF building: roof").quantity - floor) < 0.1
    assert abs(boq.find("DAF building: wall cladding").quantity - 6 * side * b.daf_building_eaves_m) < 0.1
    assert abs(boq.find("DAF building: structural steel frame").quantity - floor * 0.045) < 0.01
    assert boq.find("DAF building ventilation system") and boq.find("DAF building overhead crane")
    assert any("DAF is housed in a building" in t for t in boq.process_assumptions)
    assert any(i.description.startswith("Buildings other than a DAF building") for i in boq.section("G"))
    # footprint: one point off for the building, against the same class for the other two
    r = _reason(algal_cells_per_ml=50_000.0, **BLOOM)
    assert SC.DAF_BUILDING_FOOTPRINT_PENALTY == 1
    assert _score(r, "D").footprint == _score(r, "C").footprint - 1 == _score(r, "J").footprint - 1
    assert any("Must be housed" in w for w in ARCHETYPES["D"]["weaknesses"])
    assert any("no building" in s for s in ARCHETYPES["C"]["strengths"] + ARCHETYPES["J"]["strengths"])


def test_pages_offer_both_options():
    import ast
    for page in ("page_03_technology_selection.py", "page_04b_pfd.py"):
        src = (ROOT / "apps/drinking_water_app/pages" / page).read_text()
        ast.parse(src)
        assert '"densadeg"' in src and '"actiflo"' in src and '"J":' in src, page
    from streamlit.testing.v1 import AppTest
    for page in ("technology_selection", "treatment_philosophy", "results"):
        at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=300)
        at.session_state["ap_page"] = page
        at.session_state["selected_technologies"] = ["coagulation_flocculation", "densadeg", "rapid_gravity_filtration",
                                                     "uv_disinfection", "chlorination", "sludge_thickening"]
        at.run()
        assert not at.exception, (page, [str(e.value)[:300] for e in at.exception])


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
