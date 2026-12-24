"""
AquaPoint clarifier options: DAF, DAFF, Densadeg and Actiflo.

1. Densadeg and Actiflo are two separate options, in the source water reasoning and in the
   treatment train, each with its own bill of quantities.
2. Inside 200,000 algal cells/mL they score level with DAF on algae, and the preferred
   option on an algae water is the highest scorer. Above it only flotation remains.
3. DAF is housed: its building is in the bill of quantities and counts against it on footprint.
4. DAFF (flotation over filtration) is a fourth option: DAF's algae performance in one
   structure that is both clarifier and filter, sized by the filter rate, housed, and
   coupled, with its own bill of quantities, log reduction credit and capacity check.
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
        assert r.archetype_selection.recommendation_candidates == ["D", "K", "C", "J"]
        top = max(s.overall_score for s in (d, c, j, _score(r, "K")))
        assert _score(r, r.preferred_archetype_key).overall_score == top
        assert "DAF, DAFF, Densadeg and Actiflo all remove the cells" in r.preferred_archetype_rationale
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


def test_above_the_range_only_flotation_remains():
    r = _reason(algal_cells_per_ml=250_000.0, **BLOOM)
    excluded = {a.key: a.exclusion_reasons for a in r.archetype_selection.excluded_archetypes}
    assert "C" in excluded and "J" in excluded and "200,000 cells/mL" in excluded["C"][0]
    assert r.archetype_selection.recommendation_candidates == ["D", "K"]
    assert r.preferred_archetype_key in ("D", "K")
    assert "Archetype K" in excluded["C"][0]
    assert "above the 200,000 cells/mL range" in r.preferred_archetype_rationale
    for key in ("densadeg", "actiflo"):
        res = _train(key, dict(SW, algal_cells_ml=250_000))
        assert res["feasibility"][key]["feasible"] is False
    assert _train("daf", dict(SW, algal_cells_ml=250_000))["feasibility"]["daf"]["feasible"] is True
    assert _daff_train(dict(SW, algal_cells_ml=250_000))["feasibility"]["daff"]["feasible"] is True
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
    assert any(i.description.startswith("Buildings other than a DAF or DAFF building") for i in boq.section("G"))
    # footprint: one point off for the building, against the same class for the other two
    r = _reason(algal_cells_per_ml=50_000.0, **BLOOM)
    assert SC.DAF_BUILDING_FOOTPRINT_PENALTY == 1
    assert _score(r, "D").footprint == _score(r, "C").footprint - 1 == _score(r, "J").footprint - 1
    assert any("Must be housed" in w for w in ARCHETYPES["D"]["weaknesses"])
    assert any("no building" in s for s in ARCHETYPES["C"]["strengths"] + ARCHETYPES["J"]["strengths"])


# ── 4. DAFF ──────────────────────────────────────────────────────────────────

def _daff_train(sw=SW, flow=50.0, extra=()):
    set_costs_enabled(None)
    return run_full_analysis({"plant_type": "conventional", "flow_ML_d": flow, "peak_factor": 1.0, "source_water": dict(sw),
                              "selected_technologies": ["coagulation_flocculation", "daff", *extra,
                                                        "uv_disinfection", "chlorination", "sludge_thickening"],
                              "coagulant": "alum", "project_name": "daff", "adwg_source_category": 3})


def test_daff_is_a_fourth_option_scored_from_daf():
    assert ARCHETYPES["K"]["label"] == "DAFF (Flotation over Filtration)"
    assert L.ARCHETYPE_DEFAULT_BARRIERS["K"] == ["coagulation_flocculation", "daff", "chlorination", "uv_disinfection"]
    for table in (SC.VARIABILITY_ROBUSTNESS, SC.EVENT_RESPONSE, SC.BARRIER_REDUNDANCY, SC.CAPEX_SCORES,
                  SC.EXPANDABILITY_SCORES, SC.DELIVERY_RISK_SCORES):
        assert "K" in table
    calm = _reason(algal_cells_per_ml=50_000.0, **BLOOM)
    d, k = _score(calm, "D"), _score(calm, "K")
    assert k.tier1_pass
    # the same flotation: DAF's algae scores, residuals, energy and chemicals
    assert (k.variability_robustness, k.event_response) == (d.variability_robustness, d.event_response) == (8, 8)
    assert (k.residuals_burden, k.energy_demand, k.chemical_demand) == (d.residuals_burden, d.energy_demand, d.chemical_demand)
    # coupled: one point less barrier redundancy. One structure: no footprint penalty for the building.
    assert k.barrier_redundancy == d.barrier_redundancy - 1
    assert k.footprint == d.footprint + SC.DAFF_COMBINED_STRUCTURE_CREDIT
    assert abs(k.overall_score - d.overall_score) <= 0.2
    # no buffer between flotation and the bed: one point further down than DAF on a turbidity event
    turbid = _reason(algal_cells_per_ml=50_000.0, **dict(BLOOM, turbidity_p95_ntu=80.0, turbidity_p99_ntu=150.0))
    dt, kt = _score(turbid, "D"), _score(turbid, "K")
    assert kt.variability_robustness == dt.variability_robustness and kt.event_response == dt.event_response - 1
    assert kt.overall_score < dt.overall_score
    k_aa = next(a for a in turbid.archetype_selection.viable_archetypes if a.key == "K")
    assert any("Nothing sits between flotation and the filter bed" in f for f in k_aa.flags)
    assert not any("DAFFF" in t for t in k_aa.flags + k_aa.inclusion_rationale)
    # retrofit: only into open gravity filter cells
    retro = _reason(algal_cells_per_ml=50_000.0, is_retrofit=True, **BLOOM)
    k_re = next(a for a in retro.archetype_selection.viable_archetypes if a.key == "K")
    assert any("cannot use pressure filters" in f for f in k_re.flags)
    assert any("not for pressure filters" in w for w in ARCHETYPES["K"]["weaknesses"])


def test_daff_train_is_clarifier_and_filter_in_one():
    b = DWBasis()
    assert "daff" in TECHNOLOGIES and "daff" in TECHNOLOGY_RISK
    res, daf = _daff_train(), _train("daf")
    assert res["feasibility"]["daff"]["feasible"] is True
    out = lambda r, k: r["treatment_performance"]["predicted_quality"][k]
    # DAF and its filters in series, in one unit
    for k in ("algal_cells_ml", "turbidity_ntu", "toc_mg_l"):
        assert abs(out(res, k) - out(daf, k)) <= 0.02 * max(out(daf, k), 1e-9) + 1e-9, k
    e = lambda r: r["energy"]["specific_energy_kWh_ML"]["typical"]
    assert abs(e(res) - e(daf)) < 0.5
    # ADWG: conventional filtration credited once, on the DAFF cell
    lrv = res["lrv"]
    assert lrv["meets"] is True
    assert lrv["credited_high"] == daf["lrv"]["credited_high"]
    assert any(x["barrier"] == "DAFF" and x["protozoa"] == (4.0, 4.0) for x in lrv["barriers"])
    # the cells are the filters in the capacity check, with the recycle through the bed
    cap = res["filter_capacity"]
    assert cap["clarifier"] == "daff" and cap["status"] in ("adequate", "washwater high", "output limited")
    qh = 50.0 * 1000 / 24
    area_req = qh * (1 + b.daf_recycle_fraction) / b.daff_rate_m_h
    n = max(b.rgf_min_filters, math.ceil(area_req / b.rgf_max_cell_m2) + 1)
    cell = area_req / (n - 1)
    assert cap["filters"]["number"] == n and abs(cap["filters"]["area_m2"] - cell) < 0.1
    assert abs(cap["filtration_rate_m_h"] - qh * (1 + b.daf_recycle_fraction) / (n * cell)) < 0.01
    assert "DAFF cell" in cap["summary"]
    # bill of quantities: one set of cells, no separate DAF cells or filter boxes, a building over all of it
    boq = res["boq"]
    assert abs(boq.find("DAFF cells: flotation and filtering area installed").quantity - n * cell) < 0.1
    assert boq.find("DAF cells: surface area") is None and boq.find("Rapid gravity filters: filtering area installed") is None
    assert boq.find("Recycle nozzle headers").quantity == n and boq.find("Float removal weirs").quantity == n
    assert boq.find("Air saturators") and boq.find("Filter media: anthracite, first fill")
    floor = n * cell * b.daf_building_area_factor
    assert abs(boq.find("DAFF building: floor area").quantity - floor) < 0.1
    assert abs(boq.find("DAFF building: structural steel frame").quantity - floor * 0.045) < 0.01
    assert any("DAFF is housed in a building over all the cells" in t for t in boq.process_assumptions)
    # less plan area than DAF cells plus separate filters
    daf_boq = daf["boq"]
    separate = (daf_boq.find("Rapid gravity filters: filtering area installed").quantity
                + daf_boq.find("DAF cells: surface area").quantity)
    assert n * cell < separate
    # a second filter stage is flagged and takes no second credit
    two = _daff_train(extra=("rapid_gravity_filtration",))
    assert any("DAFF is its own filter" in f for f in two["feasibility"]["daff"]["flags"])
    assert two["lrv"]["credited_high"] == lrv["credited_high"]


def test_pages_offer_both_options():
    import ast
    for page in ("page_03_technology_selection.py", "page_04b_pfd.py"):
        src = (ROOT / "apps/drinking_water_app/pages" / page).read_text()
        ast.parse(src)
        assert '"densadeg"' in src and '"actiflo"' in src and '"J":' in src, page
        assert '"daff"' in src and '"K":' in src, page
    from streamlit.testing.v1 import AppTest
    for page in ("technology_selection", "treatment_philosophy", "results"):
        at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=300)
        at.session_state["ap_page"] = page
        for train in (["coagulation_flocculation", "densadeg", "rapid_gravity_filtration",
                       "uv_disinfection", "chlorination", "sludge_thickening"],
                      ["coagulation_flocculation", "daff", "uv_disinfection", "chlorination", "sludge_thickening"]):
            at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=300)
            at.session_state["ap_page"] = page
            at.session_state["selected_technologies"] = train
            at.run()
            assert not at.exception, (page, train[1], [str(e.value)[:300] for e in at.exception])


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
