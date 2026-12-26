"""
AquaPoint: filter capacity, PACl, ADWG source categories and filtration credits.

1. The train analysis checks whether the filters can deliver the flow on the raw water
   given, and a train that cannot is flagged and not scored as if it could.
2. PACl is a coagulant choice, dosed and measured as Al2O3.
3. The ADWG source water category sets the required log reductions.
4. With a category set, filtration, chlorine and UV are credited on the ADWG
   health-based targets basis, filtration as one process with its clarification.
5. The filtration credit is conditional on filtered water at 0.2 NTU; manganese is checked
   against the health and the aesthetic guideline; taste and odour is a contingency where
   cyanobacteria are confirmed.
"""
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from core.costing.cost_mode import set_costs_enabled
from apps.drinking_water_app.engine import run_full_analysis
from apps.drinking_water_app.engine.reasoning import SourceWaterInputs, run_reasoning_engine
from apps.drinking_water_app.engine.reasoning import lrv as L
from apps.drinking_water_app.engine.solids import coagulation_solids_mg_l, SolidsBasis
from apps.drinking_water_app.engine.filter_capacity import assess_filter_capacity, CapacityBasis
from apps.drinking_water_app.engine.constants import CHEMICAL_DOSES_mg_L

GOOD = {"turbidity_ntu": 2.0, "toc_mg_l": 3.0, "tds_mg_l": 120, "hardness_mg_l": 40, "iron_mg_l": 0.05,
        "manganese_mg_l": 0.01, "colour_hu": 5, "algal_cells_ml": 0}
POOR = {"turbidity_ntu": 10.0, "toc_mg_l": 8.0, "tds_mg_l": 120, "hardness_mg_l": 40, "iron_mg_l": 1.0,
        "manganese_mg_l": 0.15, "colour_hu": 30, "algal_cells_ml": 60000}
DIRECT = ["coagulation_flocculation", "rapid_gravity_filtration", "chlorination", "sludge_thickening"]
WITH_DAF = ["coagulation_flocculation", "daf", "rapid_gravity_filtration", "uv_disinfection", "chlorination", "sludge_thickening"]
# an existing direct filtration plant: 12 filters, one wash at a time
FILTERS = {"number": 12, "area_m2": 60.0, "media": [{"media": "anthracite", "depth_m": 0.7, "d_mm": 1.5},
                                                    {"media": "sand", "depth_m": 0.3, "d_mm": 0.7}],
           "backwashes_per_day": 36, "backwash_volume_m3": 250, "available_head_m": 1.5}


def _run(train, sw, flow=80.0, coagulant="pacl", **extra):
    inp = {"plant_type": "conventional", "flow_ML_d": flow, "peak_factor": 1.0, "source_water": dict(sw),
           "selected_technologies": list(train), "coagulant": coagulant, "project_name": "t"}
    inp.update(extra)
    set_costs_enabled(None)
    return inp, run_full_analysis(dict(inp))


# ── 1. filter capacity ───────────────────────────────────────────────────────

def test_capacity_falls_with_raw_water_quality():
    _, good = _run(DIRECT, GOOD, existing_filters=FILTERS)
    _, poor = _run(DIRECT, POOR, existing_filters=FILTERS)
    cg, cp = good["filter_capacity"], poor["filter_capacity"]
    assert cg["status"] == "adequate" and cg["demand_met_pct"] > 90, cg["summary"]
    assert cp["status"] == "output limited" and cp["demand_met_pct"] < 75, cp["summary"]
    assert cp["run_h"] < cg["run_h"] and cp["solids_to_filters_mg_l"] > 2 * cg["solids_to_filters_mg_l"]
    assert cp["backwashes_needed_per_day"] > cp["backwash_capacity_per_day"] == 36
    assert cp["filters"] == {"source": "existing filters as described", "number": 12, "area_m2": 60.0,
                             "media": FILTERS["media"]}
    # the limited output is the wash system's doing: independent arithmetic from the run length
    rate = 80.0 * 1000 / 24 / (12 * 60.0)
    gross = 36 * cp["run_h"] * rate * 60.0 / 1000.0
    assert abs(cp["net_output_ML_d"] - (gross - 36 * 250 / 1000.0)) < 1.5, (cp["net_output_ML_d"], gross)
    assert "Filters limit output" in cp["summary"] and cp["calibrated"] is False


def test_limited_train_is_flagged_and_not_scored_as_if_it_delivered():
    _, poor = _run(DIRECT, POOR, existing_filters=FILTERS)
    m, cap = poor["mca"], poor["filter_capacity"]
    assert m["demand_met_pct"] == cap["demand_met_pct"] < 100
    assert abs(m["total_score"] - m["score_before_capacity"] * cap["demand_met_pct"] / 100.0) < 0.06
    assert m["score_before_capacity"] > 80 and m["total_score"] < 0.75 * m["score_before_capacity"] and "Score scaled" in m["capacity_note"]
    assert any("Filters limit output" in f for f in poor["risk"]["water_quality_risk_flags"])
    _, good = _run(DIRECT, GOOD, existing_filters=FILTERS)
    assert good["mca"]["total_score"] == good["mca"]["score_before_capacity"] and "capacity_note" not in good["mca"]


def test_clarification_ahead_of_the_filters_restores_capacity():
    _, direct = _run(DIRECT, POOR, existing_filters=FILTERS)
    _, daf = _run(WITH_DAF, POOR, existing_filters=FILTERS)
    c = daf["filter_capacity"]
    assert c["clarifier"] == "daf" and c["share_to_filters"] == CapacityBasis().clarifier_carryover["daf"]
    assert abs(c["solids_to_filters_mg_l"] - c["solids_total_mg_l"] * 0.08) < 0.02
    assert c["status"] == "adequate" and c["run_h"] > 5 * direct["filter_capacity"]["run_h"]
    assert daf["mca"]["total_score"] > direct["mca"]["total_score"]
    # a new plant: the filters the bill of quantities sizes are the ones checked
    _, new = _run(WITH_DAF, POOR)
    f = new["filter_capacity"]["filters"]
    assert f["source"] == "sized by the bill of quantities"
    assert abs(f["number"] * f["area_m2"] - new["boq"].find("Rapid gravity filters: filtering area installed").quantity) < 1.0
    # no granular filters, no check
    _, memb = _run(["coagulation_flocculation", "mf_uf", "chlorination"], GOOD)
    assert memb["filter_capacity"] is None


def test_solids_formula_is_shared_with_the_bill_of_quantities():
    _, res = _run(DIRECT, POOR)
    chems = res["chemical_use"]["chemicals"]
    total, parts = coagulation_solids_mg_l(POOR, chems)
    b = SolidsBasis()
    expected = (b.solids_per_ntu * 10 + b.solids_per_hu * 30 + b.pacl_factor * chems["pacl"]["dose_mg_L"]
                + chems["polymer"]["dose_mg_L"] + 1.91 * 1.0 + 1.58 * 0.15 + 60000 * 100e-6)
    assert abs(total - expected) < 0.02 and set(parts) == {"Turbidity", "Colour", "Coagulant", "Polymer", "Iron", "Manganese", "Algae"}
    assert res["filter_capacity"]["solids_total_mg_l"] == total
    assert f"{total:.1f} mg/L of solids" in res["boq"].find("Dry solids in sludge").basis
    assert abs(res["boq"].find("Dry solids in sludge").quantity - total * 80.0 * 0.365) < 0.5


# ── 2. PACl ──────────────────────────────────────────────────────────────────

def test_pacl_is_a_coagulant():
    c = CHEMICAL_DOSES_mg_L["pacl"]
    assert (c["low"], c["typical"], c["high"], c["concentration_pct"]) == (1, 5, 15, 23) and "Al₂O₃" in c["label"]
    _, res = _run(DIRECT, GOOD)
    chems = res["chemical_use"]["chemicals"]
    dose = round((0.2 + 0.05 * GOOD["colour_hu"]) / 0.529, 1)   # follows colour: 0.45 mg/L as Al, as Al2O3, to 0.1 mg/L
    assert "pacl" in chems and "alum" not in chems and chems["pacl"]["dose_mg_L"] == dose == 0.9
    assert abs(chems["pacl"]["annual_kg_pure"] - dose * 80.0 * 365) < 1
    assert abs(chems["pacl"]["annual_m3_commercial"] - dose * 80.0 * 365 / 0.23 / 1340) < 1
    assert res["boq"].find("Polyaluminium Chloride") is not None
    assert res["environmental"]["annual_chemical_CO2_tonnes"] > 0
    # turbid water keeps the fixed typical dose with its 30% step as a floor, as for alum
    _, turbid = _run(DIRECT, dict(GOOD, turbidity_ntu=30, toc_mg_l=9))
    assert abs(turbid["chemical_use"]["chemicals"]["pacl"]["dose_mg_L"] - 6.5) < 0.01
    src = (ROOT / "apps/drinking_water_app/pages/page_01_project_setup.py").read_text()
    assert '"pacl":' in src and "Polyaluminium Chloride — PACl" in src


# ── 3. ADWG source categories ────────────────────────────────────────────────

def test_adwg_category_sets_required_log_reductions():
    assert L.ADWG_SOURCE_CATEGORY_LRV == {
        1: {"protozoa": 0.0, "virus": 0.0, "bacteria": 4.0}, 2: {"protozoa": 3.0, "virus": 4.0, "bacteria": 4.0},
        3: {"protozoa": 4.0, "virus": 5.0, "bacteria": 5.0}, 4: {"protozoa": 5.0, "virus": 6.0, "bacteria": 6.0}}
    for cat, req in L.ADWG_SOURCE_CATEGORY_LRV.items():
        r = run_reasoning_engine(SourceWaterInputs(adwg_source_category=cat, catchment_risk="very_high"))
        assert r.required_lrv == req, (cat, r.required_lrv)                # the category governs, not the preset
        assert all(v.framework == "adwg" for v in r.lrv_by_archetype.values())
    # not set: the presets apply as before
    r0 = run_reasoning_engine(SourceWaterInputs(catchment_risk="high"))
    assert r0.required_lrv == L.DEFAULT_LRV_TARGETS["potable_moderate_risk"]
    assert all(v.framework == "aquapoint" for v in r0.lrv_by_archetype.values())
    # an explicit target still overrules the category
    r1 = run_reasoning_engine(SourceWaterInputs(adwg_source_category=3, pathogen_lrv_required_protozoa=4.5))
    assert r1.required_lrv == {"protozoa": 4.5, "virus": 5.0, "bacteria": 5.0}
    # a Category 3 source no longer fails every option on a 7 log virus target
    r3 = run_reasoning_engine(SourceWaterInputs(adwg_source_category=3))
    assert any(s.tier1_pass and s.overall_score > 0 for s in r3.scores)


# ── 4. ADWG process credits ──────────────────────────────────────────────────

def _credit(barriers, monitoring="individual_online", cat=3):
    r = L.calculate_lrv(barriers, dict(L.ADWG_SOURCE_CATEGORY_LRV[cat]), framework="adwg", filter_monitoring=monitoring)
    return L.lrv_summary(r, cat)


def test_filtration_is_credited_as_one_process():
    direct = _credit(["coagulation_flocculation", "rapid_gravity_filtration", "chlorination"])
    assert direct["credited_high"] == {"protozoa": 3.5, "bacteria": 5.0, "virus": 5.0} == direct["credited_low"]
    assert not direct["meets"] and "shortfall 0.5 log" in direct["shortfalls"][0] and "Protozoa" in direct["shortfalls"][0]
    conv = _credit(["coagulation_flocculation", "sedimentation", "rapid_gravity_filtration", "chlorination"])
    assert conv["credited_high"] == {"protozoa": 4.0, "bacteria": 6.0, "virus": 6.0} and conv["meets"]
    by = {b["barrier"]: b for b in conv["barriers"]}
    assert by["Sedimentation"]["protozoa"] == (0.0, 0.0) and by["Rapid Gravity Filtration"]["protozoa"] == (4.0, 4.0)
    assert "one process" in by["Sedimentation"]["basis"]
    daf = _credit(["coagulation_flocculation", "daf", "rapid_gravity_filtration", "chlorination"])
    assert daf["credited_high"] == conv["credited_high"]
    # monitoring by combined filtrate or grab sample earns less
    assert _credit(["coagulation_flocculation", "rapid_gravity_filtration", "chlorination"], "combined_or_grab")["credited_high"]["protozoa"] == 2.0
    assert _credit(["coagulation_flocculation", "sedimentation", "rapid_gravity_filtration", "chlorination"], "combined_or_grab")["credited_high"]["protozoa"] == 2.5
    # filtration without coagulation earns nothing
    assert _credit(["rapid_gravity_filtration", "chlorination"])["credited_high"]["protozoa"] == 0.0


def test_uv_and_chlorine_credits_and_the_train_result():
    uv = _credit(["coagulation_flocculation", "rapid_gravity_filtration", "uv_disinfection", "chlorination"])
    assert uv["credited_high"] == {"protozoa": 7.5, "bacteria": 9.0, "virus": 5.5} and uv["meets"]
    assert _credit(["chlorination"])["credited_high"] == {"protozoa": 0.0, "bacteria": 4.0, "virus": 4.0}
    assert _credit(["mf_uf"])["credited_high"] == {"protozoa": 4.0, "bacteria": 4.0, "virus": 0.0}
    # Category 4 needs more than conventional filtration and chlorine
    assert not _credit(["coagulation_flocculation", "sedimentation", "rapid_gravity_filtration", "chlorination"], cat=4)["meets"]
    # the full analysis carries it, and a shortfall is a compliance failure
    _, res = _run(DIRECT, GOOD, adwg_source_category=3)
    assert res["lrv"]["credited_high"]["protozoa"] == 3.5 and not res["lrv"]["meets"]
    assert res["regulatory"]["overall_compliant"] is False
    assert any("shortfall 0.5 log" in f for f in res["risk"]["water_quality_risk_flags"])
    _, ok = _run(WITH_DAF, GOOD, adwg_source_category=3)
    assert ok["lrv"]["meets"] and ok["regulatory"]["overall_compliant"] is True
    _, none = _run(DIRECT, GOOD)
    assert none["lrv"] is None
    # AquaPoint's own ranges are unchanged when no category is given
    plain = L.calculate_lrv(["coagulation_flocculation", "rapid_gravity_filtration", "chlorination"], {"protozoa": 4.0})
    assert plain.framework == "aquapoint" and plain.total_credited_high["protozoa"] == 2.5


def test_report_and_pages_carry_capacity_and_targets():
    from apps.drinking_water_app.pages.page_05_report import _build_report_text
    inp, res = _run(DIRECT, POOR, existing_filters=FILTERS, adwg_source_category=3)
    text = _build_report_text(inp, res)
    assert "**Filter capacity:** Filters limit output" in text and "Score scaled" in text
    assert "Health-based targets (Category 3: poor protection)" in text and "| **Required** | 4 | 5 | 5 |" in text
    import ast
    for page, needles in (("page_01_project_setup.py", ("ADWG source water category", "existing_filters", "filter_turbidity_monitoring")),
                          ("page_04_results.py", ("_render_capacity_and_lrv", '"adwg_source_category"', '"existing_filters"')),
                          ("page_06_treatment_philosophy.py", ("adwg_source_category=",))):
        src = (ROOT / "apps/drinking_water_app/pages" / page).read_text()
        ast.parse(src)
        assert all(n in src for n in needles), page
    from streamlit.testing.v1 import AppTest
    for page in ("project_setup", "results"):
        at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=300)
        at.session_state["ap_page"] = page
        at.session_state["coagulant"] = "pacl"
        at.session_state["adwg_source_category"] = 3
        at.session_state["existing_filters"] = dict(FILTERS)
        at.session_state["flow_ML_d"] = 80.0
        at.session_state["source_water"] = dict(POOR)
        at.run()
        assert not at.exception, (page, [str(e.value)[:300] for e in at.exception])
        if page == "project_setup":
            assert any(s.label == "ADWG source water category" for s in at.selectbox)
            assert any(n.label == "Backwashes possible per day" for n in at.number_input)
        else:
            shown = " ".join(x.value for x in list(at.error) + list(at.success) + list(at.warning))
            assert "Filter capacity." in shown and "Health-based targets, Category 3" in shown, shown[:400]


# ── 5. conditions the results now carry ──────────────────────────────────────

def _res(*a, **k):
    return _run(*a, **k)[1]

def test_filtration_credit_is_conditional_on_filtered_turbidity():
    assert L.ADWG_FILTERED_TURBIDITY_NTU == 0.2
    good = _res(DIRECT, GOOD, adwg_source_category=3)
    assert good["treatment_performance"]["filtered_turbidity_ntu"] <= 0.2 and good["lrv"]["condition"] is None
    poor = _res(DIRECT, POOR, adwg_source_category=3)
    cond = poor["lrv"]["condition"]
    assert poor["treatment_performance"]["filtered_turbidity_ntu"] > 0.2 and cond
    # the credit stands, with the condition and what follows if it is not met
    assert poor["lrv"]["credited_high"]["protozoa"] == 3.5
    assert (cond["full_credit_protozoa"], cond["reduced_credit_protozoa"]) == (3.5, 0.0)
    assert cond["credited_if_not_met"]["protozoa"] == 0.0 and cond["meets_if_not_met"] is False
    assert "0.2 NTU target" in cond["message"] and "not supported" in cond["message"] and "falls short" in cond["message"]
    assert (L.ADWG_FILTERED_TURBIDITY_CRITICAL_NTU, cond["critical_limit_ntu"], cond["above_critical_limit"]) == (0.5, 0.5, False)
    worse = _res(DIRECT, dict(POOR, turbidity_ntu=20.0), adwg_source_category=3)["lrv"]["condition"]
    assert worse["above_critical_limit"] is True and "0.5 NTU critical limit" in worse["message"]
    assert cond["message"] in poor["regulatory"]["issues"] and cond["message"] in poor["risk"]["water_quality_risk_flags"]
    # with UV the train still meets its protozoa target without the filtration credit, and says so
    uv = _res(DIRECT[:2] + ["uv_disinfection", "chlorination"], POOR, adwg_source_category=2)
    assert uv["lrv"]["condition"]["meets_if_not_met"] is True and "still meets its targets without it" in uv["lrv"]["condition"]["message"]
    assert uv["lrv"]["condition"]["credited_if_not_met"] == {"protozoa": 4.0, "bacteria": 8.0, "virus": 4.5}
    # clarification ahead of the filters brings the filtered water inside 0.2 NTU
    assert _res(WITH_DAF, POOR, adwg_source_category=3)["lrv"]["condition"] is None
    # the 0.2 NTU target applies under combined or grab monitoring as well
    grab = _res(DIRECT, POOR, adwg_source_category=3, filter_turbidity_monitoring="combined_or_grab")["lrv"]["condition"]
    assert grab and grab["full_credit_protozoa"] == 2.0


def test_no_process_unit_is_given_more_than_four_log():
    assert L.MAX_LRV_PER_PROCESS == 4.0
    for barrier, cred in L.LRV_BARRIER_CREDITS.items():
        for pathogen in ("protozoa", "virus", "bacteria"):
            if pathogen in cred:
                assert cred[pathogen][1] <= L.MAX_LRV_PER_PROCESS, (barrier, pathogen, cred[pathogen][:2])
    for proc, val in L.ADWG_PROCESS_CREDITS.items():
        for credit in (val.values() if isinstance(val, dict) else [val]):
            assert max(credit) <= L.MAX_LRV_PER_PROCESS, proc
    assert L.LRV_BARRIER_CREDITS["daff"]["protozoa"][:2] == (3.0, 4.0)
    # the direct filtration credits, as published
    assert L.ADWG_PROCESS_CREDITS["direct_filtration"] == {"individual_online": (3.5, 1.0, 1.0), "combined_or_grab": (2.0, 1.0, 1.0)}
    assert L.ADWG_PROCESS_CREDITS["conventional_filtration"] == {"individual_online": (4.0, 2.0, 2.0), "combined_or_grab": (2.5, 2.0, 2.0)}
    direct = _res(DIRECT, GOOD, adwg_source_category=3)["lrv"]
    assert "rolling 30 days" in next(x["basis"] for x in direct["barriers"] if x["barrier"] == "Rapid Gravity Filtration")
    assert "rolling 30 days" in (ROOT / "apps/drinking_water_app/pages/page_01_project_setup.py").read_text()


def test_manganese_health_and_aesthetic_guidelines():
    from apps.drinking_water_app.engine.constants import ADWG_GUIDELINES
    assert ADWG_GUIDELINES["manganese_mg_l"]["limit"] == 0.1 and ADWG_GUIDELINES["manganese_mg_l"]["type"] == "health"
    assert ADWG_GUIDELINES["manganese_mg_l"]["aesthetic_limit"] == 0.05
    r = _res(WITH_DAF, POOR)
    mn = r["treatment_performance"]["compliance"]["manganese_mg_l"]
    assert 0.05 < mn["predicted"] <= 0.1 and mn["compliant"] is True and mn["aesthetic_compliant"] is False
    note = r["treatment_performance"]["advisories"][0]
    assert "aesthetic guideline of 0.05 mg/L" in note and "no manganese oxidation step" in note
    assert note in r["regulatory"]["issues"] and note in r["risk"]["water_quality_risk_flags"]
    # an oxidation step ahead of the filters brings it inside the aesthetic guideline
    ox = _res(["kmno4_pre_oxidation"] + WITH_DAF, POOR)
    assert ox["treatment_performance"]["compliance"]["manganese_mg_l"]["aesthetic_compliant"] is True
    assert ox["treatment_performance"]["advisories"] == []
    assert _res(WITH_DAF, GOOD)["treatment_performance"]["advisories"] == []


def test_manganese_target_ladder():
    from apps.drinking_water_app.engine.constants import MANGANESE_TARGET_LADDER_UG_L
    from apps.drinking_water_app.engine.calculations import manganese_ladder
    assert [r[0] for r in MANGANESE_TARGET_LADDER_UG_L] == [100.0, 50.0, 20.0, 10.0, 0.4]
    # default target is the aesthetic guideline: results as before
    r = _res(WITH_DAF, POOR)
    lad = r["treatment_performance"]["manganese_ladder"]
    assert lad["target_ug_l"] == 50.0 and lad["meets_target"] is False
    assert abs(lad["predicted_ug_l"] - 1000 * 0.15 * 0.45) < 0.01
    assert [x["met"] for x in lad["rungs"]] == [True, False, False, False, False]
    assert lad["lowest_rung_met"]["key"] == "health" and lad["next_rung"]["key"] == "aesthetic"
    assert len(r["treatment_performance"]["advisories"]) == 1                    # the aesthetic advisory only
    # a lower target chosen: inside the guidelines is no longer enough
    mid = dict(POOR, manganese_mg_l=0.06)
    assert _res(WITH_DAF, mid)["treatment_performance"]["advisories"] == []      # 27 ug/L: inside 50
    low = _res(WITH_DAF, mid, manganese_target_ug_l=10.0)["treatment_performance"]
    assert low["manganese_ladder"]["meets_target"] is False and low["manganese_ladder"]["target_label"].startswith("Control of deposition")
    assert "above the target of 10 ug/L" in low["advisories"][0] and "no manganese oxidation step" in low["advisories"][0]
    ox = _res(["kmno4_pre_oxidation"] + WITH_DAF, mid, manganese_target_ug_l=10.0)["treatment_performance"]
    assert ox["manganese_ladder"]["meets_target"] is True and ox["advisories"] == []
    # 0.4 ug/L is never shown as met without an oxidation step, however low the prediction
    assert manganese_ladder(0.0002, ["rapid_gravity_filtration"], 0.4)["meets_target"] is False
    assert manganese_ladder(0.0002, ["pre_filter_chlorination", "rapid_gravity_filtration"], 0.4)["meets_target"] is True
    assert "ICP-MS" in lad["note"]
    for page, text in (("page_01_project_setup.py", "manganese_target_ug_l"), ("page_04_results.py", "_render_manganese_ladder"),
                       ("page_05_report.py", "manganese_ladder")):
        assert text in (ROOT / "apps/drinking_water_app/pages" / page).read_text(), page
    from streamlit.testing.v1 import AppTest
    for page in ("project_setup", "results", "report"):
        at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=300)
        at.session_state["ap_page"] = page
        at.session_state["manganese_target_ug_l"] = 10.0
        at.run()
        assert not at.exception, (page, [str(e.value)[:300] for e in at.exception])


def test_manganese_on_coated_media_holds_a_floor():
    from apps.drinking_water_app.engine.constants import MANGANESE_COATED_MEDIA as CM
    from apps.drinking_water_app.engine.calculations import assess_treatment_performance as perf
    assert (CM["floor_ug_l"], CM["min_free_chlorine_mg_l"], CM["min_prefilter_ph"], CM["min_ebct_min"]) == (1.0, 0.25, 6.9, 5.5)
    coated = ["coagulation_flocculation", "sedimentation", "pre_filter_chlorination", "rapid_gravity_filtration", "chlorination"]
    plain = [x for x in coated if x != "pre_filter_chlorination"]
    mn = lambda r: r["manganese_ladder"]["predicted_ug_l"]
    # the floor does not move with the raw load; without chlorine ahead of the filters removal is a fraction
    floors = [mn(perf(dict(POOR, manganese_mg_l=raw), coated)) for raw in (0.04, 0.11, 0.67, 1.4)]
    assert floors == [1.0, 1.0, 1.0, 1.0]
    fractions = [mn(perf(dict(POOR, manganese_mg_l=raw), plain)) for raw in (0.04, 0.11, 0.67, 1.4)]
    assert fractions == sorted(fractions) and fractions[-1] > 100 * fractions[0] / 4 and fractions[0] > 10
    assert mn(perf(dict(POOR, manganese_mg_l=0.0005), coated)) < 1.0             # never above what came in
    r = perf(dict(POOR, manganese_mg_l=0.67), coated)
    rem = r["manganese_removal"]
    assert rem["mode"] == "coated media" and rem["conditions_checked"] is False and "assumed met" in rem["note"]
    assert r["advisories"] == [] and r["manganese_ladder"]["lowest_rung_met"]["limit_ug_l"] == 10.0   # not 0.4
    ok = perf(dict(POOR, manganese_mg_l=0.67), coated,
              manganese_operating={"filtered_free_chlorine_min_mg_l": 0.4, "prefilter_ph_min": 7.1, "ebct_min": 7.0})
    assert ok["manganese_removal"]["conditions_checked"] is True and mn(ok) == 1.0
    # an operating minimum below its limit: upset, the floor is not held
    for bad, word in (({"filtered_free_chlorine_min_mg_l": 0.05}, "free chlorine"), ({"prefilter_ph_min": 6.2}, "pH ahead"),
                      ({"ebct_min": 3.0}, "contact time")):
        up = perf(dict(POOR, manganese_mg_l=0.67), coated, manganese_operating=bad)
        assert up["manganese_removal"]["mode"] == "coated media, upset" and word in up["manganese_removal"]["failed"][0]
        assert mn(up) == up["manganese_removal"]["fixed_fraction_ug_l"] > 50
        assert "brief minimums" in up["advisories"][0]
    # a biological filter downstream rules the mechanism out
    assert perf(dict(POOR, manganese_mg_l=0.67), coated[:4] + ["bac", "chlorination"])["manganese_removal"]["mode"] == "fixed fractions"
    # dissolved share given: particulate manganese goes with the turbidity
    all_dissolved = perf(dict(POOR, manganese_mg_l=0.67), plain)
    mostly_particulate = perf(dict(POOR, manganese_mg_l=0.67, manganese_soluble_mg_l=0.08), plain)
    assert mn(mostly_particulate) < 0.25 * mn(all_dissolved)
    assert "manganese_soluble_mg_l" not in mostly_particulate["predicted_quality"]
    assert "particulate manganese removed with the turbidity" in mostly_particulate["manganese_removal"]["note"]
    assert "taken as dissolved" in all_dissolved["manganese_removal"]["note"]
    assert mn(perf(dict(POOR, manganese_mg_l=0.67, manganese_soluble_mg_l=-1.0), plain)) == mn(all_dissolved)
    # dissolved raw water manganese is always asked for where it is not entered
    asked = all_dissolved["manganese_removal"]
    assert asked["dissolved_share_needed"] is True and "taken as all dissolved" in asked["data_request"]
    assert "overstated" in asked["data_request"]
    assert asked["data_request"] in all_dissolved["advisories"][0]
    assert mostly_particulate["manganese_removal"]["dissolved_share_needed"] is False
    assert "data_request" not in mostly_particulate["manganese_removal"]
    assert perf(dict(POOR, manganese_mg_l=0.005), plain)["manganese_removal"]["dissolved_share_needed"] is True    # at any level
    assert r["manganese_removal"]["dissolved_share_needed"] is True             # with the coated media floor too
    assert "load the media" in r["manganese_removal"]["data_request"] and "overstated" not in r["manganese_removal"]["data_request"]
    assert perf(dict(POOR, manganese_mg_l=0.0), plain)["manganese_removal"]["dissolved_share_needed"] is False     # none to split
    src02 = (ROOT / "apps/drinking_water_app/pages/page_02_source_water.py").read_text()
    assert src02.index('if param_key == "manganese_mg_l"') < src02.index("for param_key, param_meta in left_params")   # beside the total
    assert "manganese_soluble_mg_l" in (ROOT / "apps/drinking_water_app/pages/page_02_source_water.py").read_text()
    # through the full analysis and the pages
    full = _res(coated + ["sludge_thickening"], dict(POOR, manganese_mg_l=0.67), manganese_operating={"filtered_free_chlorine_min_mg_l": 0.1})
    assert full["treatment_performance"]["manganese_removal"]["mode"] == "coated media, upset"
    for page, text in (("page_01_project_setup.py", "manganese_operating"), ("page_02_source_water.py", "manganese_soluble_mg_l"),
                       ("page_04_results.py", "manganese_removal"), ("page_05_report.py", "manganese_removal")):
        assert text in (ROOT / "apps/drinking_water_app/pages" / page).read_text(), page
    from streamlit.testing.v1 import AppTest
    for page in ("project_setup", "source_water", "results", "report"):
        at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=300)
        at.session_state["ap_page"] = page
        at.session_state["manganese_operating"] = {"filtered_free_chlorine_min_mg_l": 0.1, "prefilter_ph_min": 7.0, "ebct_min": 6.0}
        at.run()
        assert not at.exception, (page, [str(e.value)[:300] for e in at.exception])


def test_taste_and_odour_is_a_contingency_where_cyanobacteria_are_confirmed():
    bloom = dict(source_type="reservoir", turbidity_median_ntu=3.0, turbidity_p95_ntu=6.0, turbidity_p99_ntu=10.0,
                 algae_risk="confirmed_bloom", cyanobacteria_confirmed=True, algal_cells_per_ml=50_000.0)
    r = run_reasoning_engine(SourceWaterInputs(**bloom))
    assert "taste_odour" not in r.contaminant_modules and list(r.contingency_modules) == ["taste_odour"]
    assert r.contingency_modules["taste_odour"].contaminant_summary.startswith("CONTINGENCY, not a confirmed problem")
    assert any("PAC dosing as an event response" in w for w in r.key_warnings)
    # a contingency does not enter the residuals assessment or the scores
    ticked = run_reasoning_engine(SourceWaterInputs(**dict(bloom, mib_geosmin_issue=True)))
    assert "taste_odour" in ticked.contaminant_modules and ticked.contingency_modules == {}
    score = lambda out, k: next(s for s in out.scores if s.archetype_key == k)
    assert score(ticked, "D").residuals_burden <= score(r, "D").residuals_burden
    plain = run_reasoning_engine(SourceWaterInputs(source_type="reservoir"))
    assert plain.contingency_modules == {}
    src = (ROOT / "apps/drinking_water_app/pages/page_06_treatment_philosophy.py").read_text()
    assert "contingency_modules" in src and "Module (contingency)" in src
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=300)
    at.session_state["ap_page"] = "treatment_philosophy"
    at.run()
    assert not at.exception, [str(e.value)[:300] for e in at.exception]


def test_filter_check_and_residuals_share_one_wash_schedule():
    """The filter check and the residuals balance use the same washes, delivery is never negative, and the
    share of demand met keeps its precision."""
    from apps.drinking_water_app.engine.calculations import run_full_analysis
    from apps.drinking_water_app.engine.filter_capacity import _filters_from_basis, CapacityBasis
    from apps.drinking_water_app.engine.boq import DWBasis
    ef = _filters_from_basis(50.0, 1.0, DWBasis(), CapacityBasis())
    ef = {k: ef[k] for k in ("number", "area_m2", "media", "backwash_volume_m3", "available_head_m")}
    base = {"turbidity_ntu": 5, "toc_mg_l": 5, "tds_mg_l": 300, "hardness_mg_l": 150, "iron_mg_l": 0.1,
            "manganese_mg_l": 0.02, "colour_hu": 10, "algal_cells_ml": 500}
    def run(clar, flow, **sw):
        techs = ["screening", "coagulation_flocculation"] + ([clar] if clar else []) + [
            "rapid_gravity_filtration", "uv_disinfection", "chlorination", "sludge_thickening"]
        return run_full_analysis({"plant_type": "conventional", "flow_ML_d": flow, "source_water": dict(base, **sw),
                                  "selected_technologies": techs, "coagulant": "alum", "peak_factor": 1.0,
                                  "existing_filters": dict(ef)})
    r = run("sedimentation", 50.0)
    c, q = r["filter_capacity"], r["residuals_balance"]["requirement"]
    # runs to breakthrough are longer than 72 hours, so they are ended on time: 5 filters, 2 whole washes a day
    assert c["run_h"] > 72 and c["scheduled_run_h"] == 72.0 and c["backwashes_needed_per_day"] == 2.0
    assert abs(c["wash_water_ML_d"] * 1000.0 - q["wash_water_kl_d"]) < 0.06     # one wash volume; the ML/d figure is kept to 0.1 kL
    assert c["throughput_lost_ML_d"] < 0.5 and abs(c["gross_filtered_ML_d"] + c["throughput_lost_ML_d"] - 50.0) < 1e-3
    # an extra wash never adds delivery: either side of the step from 3 to 4 washes a day
    from apps.drinking_water_app.engine.filter_capacity import assess_filter_capacity
    def cap_at(ntu):
        return run("sedimentation", 50.0, turbidity_ntu=ntu, colour_hu=25, algal_cells_ml=200000)["filter_capacity"]
    lo, hi = cap_at(20.25), cap_at(20.30)
    assert hi["backwashes_taken_per_day"] >= lo["backwashes_taken_per_day"]
    assert hi["net_output_ML_d"] <= lo["net_output_ML_d"] + 1e-9 and hi["gross_filtered_ML_d"] <= lo["gross_filtered_ML_d"] + 1e-9
    for x in (lo, hi):                                           # the flow filtered never exceeds the hours in service
        w = x["backwashes_taken_per_day"]
        assert x["gross_filtered_ML_d"] <= 50.0 * (1 - w * 0.5 / 120.0) + 1e-3
    # values that cannot describe working filters are refused, and nothing is credited or sent to residuals
    def with_filters(**change):
        techs = ["screening", "coagulation_flocculation", "sedimentation", "rapid_gravity_filtration", "uv_disinfection", "chlorination", "sludge_thickening"]
        return run_full_analysis({"plant_type": "conventional", "flow_ML_d": 50.0, "source_water": dict(base), "selected_technologies": techs,
                                  "coagulant": "alum", "peak_factor": 1.0, "existing_filters": dict(ef, **change)})
    for change in ({"backwashes_per_day": 0}, {"available_head_m": 0}, {"backwash_volume_m3": 0}, {"backwashes_per_day": 0.9}):
        bad_in = with_filters(**change)
        assert bad_in["filter_capacity"]["status"] == "not assessed" and bad_in["filter_capacity"]["net_output_ML_d"] is None, change
        assert bad_in["residuals_balance"] is None, change
    # a wash system that can do 1.8 washes a day does one whole wash: stated, taken and sent to residuals alike
    part = with_filters(backwashes_per_day=1.8)
    pc = part["filter_capacity"]
    assert pc["status"] == "output limited" and pc["backwashes_taken_per_day"] == 1.0
    assert part["residuals_balance"]["case"]["washes_per_day"] == 1 and "capacity of 1" in pc["summary"]
    assert abs(c["wash_water_ML_d"] - 2 * ef["backwash_volume_m3"] / 1000.0) < 1e-3
    assert abs(c["washwater_pct"] - 100.0 * c["wash_water_ML_d"] / c["gross_filtered_ML_d"]) < 0.01
    # filter-hours close, and the two half-hour washes come off the flow filtered: 50 x 119/120, less the wash water
    h = c["filter_hours"]
    assert h["total"] == 120.0 and abs(h["filtering"] + h["washing"] + h["waiting"] - 120.0) < 1e-6 and h["washing"] == 1.0
    assert abs(c["gross_filtered_ML_d"] - 50.0 * 119.0 / 120.0) < 1e-3
    assert abs(c["net_output_ML_d"] - (50.0 * 119.0 / 120.0 - c["wash_water_ML_d"])) < 1e-3 and abs(c["net_output_ML_d"] - 49.0517) < 1e-3
    # a storm on direct filtration: washing would take more than the filters pass; delivery is zero, not negative
    def storm(volume):                                           # a storm on direct filtration, with a given wash volume
        techs = ["screening", "coagulation_flocculation", "rapid_gravity_filtration", "uv_disinfection", "chlorination", "sludge_thickening"]
        return run_full_analysis({"plant_type": "conventional", "flow_ML_d": 60.0, "source_water": dict(base, turbidity_ntu=300, colour_hu=100),
                                  "selected_technologies": techs, "coagulant": "alum", "peak_factor": 1.0,
                                  "existing_filters": dict(ef, backwash_volume_m3=volume)})
    bad = storm(600.0)["filter_capacity"]
    assert bad["status"] == "output limited" and bad["net_output_ML_d"] == 0.0 and bad["wash_shortfall_ML_d"] > 0
    assert bad["demand_met_ratio"] == 0.0 and "-" not in bad["summary"].split("ML/d")[0]
    assert storm(600.0)["residuals_balance"]["duty_feasible"] is False
    # the wash volume is the two-stage wash: 4 min at 6 m/h with air, then a 6.5 min rinse at 34 m/h
    assert abs(DWBasis().rgf_wash_volume_m3_per_m2() - (6.0 * 4 + 34.0 * 6.5) / 60.0) < 1e-9
    assert abs(ef["backwash_volume_m3"] - ef["area_m2"] * DWBasis().rgf_wash_volume_m3_per_m2()) < 1e-6
    # direct filtration runs on the pilot-fitted set with solids on its loading basis; clarified trains do not
    df = run(None, 50.0)["filter_capacity"]
    assert "pilot-fitted" in df["filter_model_basis"] and "illustrative" in c["filter_model_basis"]
    # loading basis: 1.1 mg/L per NTU, 0.2 per Hazen, 2.9 per mg of metal (alum is 9.09% Al), plus iron, manganese and algae as mass
    alum = df["solids_breakdown_mg_l"]["Coagulant"] / 0.44
    want = 1.1 * 5 + 0.2 * 10 + 2.9 * alum * 0.0909 + sum(v for k, v in df["solids_breakdown_mg_l"].items() if k in ("Iron", "Manganese", "Algae", "Polymer"))
    assert abs(df["filter_model_solids_mg_l"] - want) < 0.02 and df["filter_model_solids_mg_l"] < df["solids_to_filters_mg_l"]
    # at 10 Hazen the dose is 7.7 mg/L of alum, and the run ends on breakthrough at about 40 h
    assert df["run_limit"] == "breakthrough" and 35 < df["scheduled_run_h"] < 48 and df["filter_model_note"] is None
    coloured = run(None, 50.0, colour_hu=25)["filter_capacity"]   # more colour, more coagulant, a shorter run on headloss
    assert coloured["run_limit"] == "headloss" and 12 < coloured["scheduled_run_h"] < 20
    assert "outside" in run(None, 50.0, colour_hu=100)["filter_capacity"]["filter_model_note"]
    assert abs(c["filter_model_solids_mg_l"] - c["solids_to_filters_mg_l"]) < 0.01
    # short runs: what is not filtered is reported apart from what washing takes, and the three add up
    short = run(None, 40.0, turbidity_ntu=50, colour_hu=50)["filter_capacity"]
    assert short["throughput_lost_ML_d"] > 1.0 and "filter-hours a day go to washing" in short["summary"]
    assert abs(short["gross_filtered_ML_d"] + short["throughput_lost_ML_d"] - 40.0) < 1e-3
    assert abs(short["gross_filtered_ML_d"] - short["wash_water_ML_d"] - short["net_output_ML_d"] + short["wash_shortfall_ML_d"]) < 1e-3
    # at the cap the return is written to two decimals, so 10.04% is not shown as 10.0% above 10%
    edge_ret = run_full_analysis({"plant_type": "conventional", "flow_ML_d": 50.0, "coagulant": "alum", "peak_factor": 1.0,
        "source_water": dict(base, turbidity_ntu=20, colour_hu=100, algal_cells_ml=200000),
        "selected_technologies": ["screening", "coagulation_flocculation", "actiflo", "rapid_gravity_filtration", "uv_disinfection", "chlorination", "sludge_thickening"],
        "existing_filters": dict(ef, backwash_volume_m3=203.64)})["residuals_balance"]   # a wash volume that lands the return at 10.04%
    assert edge_ret["requirement"]["return_over_cap"] and "10.0% of raw water" not in edge_ret["summary"] and "10.0" in edge_ret["summary"]
    # the share of demand met is kept unrounded for decisions
    edge = run("sedimentation", 40.0, turbidity_ntu=50, colour_hu=5)["filter_capacity"]
    assert abs(edge["demand_met_ratio"] - edge["net_output_ML_d"] / 40.0) < 2e-4 and edge["demand_met_pct"] == round(100 * edge["demand_met_ratio"], 1)
    assert edge["filtration_rate_one_out_m_h"] > edge["filtration_rate_m_h"]


def test_coagulant_dose_and_removal_follow_colour():
    from apps.drinking_water_app.engine.constants import COAGULATION_OF_COLOUR as K
    from apps.drinking_water_app.engine.calculations import (assess_treatment_performance, calculate_chemical_use,
                                                             coagulant_dose_for_colour)
    assert (K["base_al_mg_l"], K["al_mg_l_per_hazen"], K["residual_colour_hu"], K["residual_colour_per_hazen"]) == (0.2, 0.05, 2.0, 0.02)
    assert (K["toc_removal_base"], K["toc_removal_per_hazen_per_mg"], K["toc_removal_max"]) == (0.30, 0.05, 0.85)
    train = ["coagulation_flocculation", "sedimentation", "rapid_gravity_filtration"]
    def dose(coag, colour, ntu):
        return calculate_chemical_use(50.0, train, {"turbidity_ntu": ntu, "colour_hu": colour, "toc_mg_l": 5}, coag)["chemicals"][coag]["dose_mg_L"]
    # 20 Hazen: 1.2 mg/L as aluminium, which is 13.2 mg/L of alum; about 1.1 to 1.3 mg/L Al per 20 Hazen
    assert dose("alum", 20, 2) == 13.2 and dose("alum", 5, 2) == 5.0 and dose("alum", 30, 2) == 18.7
    assert dose("ferric_chloride", 20, 2) == round(1.2 * 2.07 / 0.344, 1) == 7.2    # the same moles of metal
    assert dose("alum", 5, 2) < dose("alum", 25, 2) < dose("alum", 50, 2) < dose("alum", 100, 2) <= 80
    # turbid water: the fixed typical dose is the floor, reached at 20 NTU, with the 30% step above
    assert dose("alum", 5, 20) == 25 and dose("alum", 5, 100) == 32.5 and dose("alum", 5, 12.5) == 12.5
    assert dose("alum", 100, 100) > 32.5                                            # colour governs where it asks for more
    assert coagulant_dose_for_colour("polymer", 20, 2, 0.5)["dose"] == 0.5          # other chemicals are untouched
    # colour after coagulation and filtration: a low residual whatever the raw colour
    def treated(colour, toc, techs=train):
        return assess_treatment_performance({"turbidity_ntu": 2, "colour_hu": colour, "toc_mg_l": toc}, techs)["predicted_quality"]
    for colour in (7, 28, 130):
        assert abs(treated(colour, 5)["colour_hu"] - round(2.0 + 0.02 * colour, 1)) < 0.051
    assert treated(130, 12)["colour_hu"] < 15                                       # inside the aesthetic guideline
    # without a filter the stepped removal on raw colour still applies
    assert abs(treated(30, 5, ["coagulation_flocculation", "sedimentation"])["colour_hu"] - 9.0) < 0.051
    # organic carbon: removal rises with colour per mg of carbon, to a ceiling; never worse than the fixed fractions
    assert abs(treated(28, 3.7)["toc_mg_l"] - 3.7 * (1 - (0.30 + 0.05 * 28 / 3.7))) < 0.01          # about 68%
    assert abs(treated(130, 12)["toc_mg_l"] - 12 * (1 - (0.30 + 0.05 * 130 / 12))) < 0.01           # about 84%
    assert abs(treated(200, 5)["toc_mg_l"] - 5 * 0.15) < 0.01                                        # ceiling of 85%
    fixed = 5 * 0.75 * 0.85 * 0.90
    assert abs(treated(5, 5)["toc_mg_l"] - fixed) < 0.01                                             # low colour per mg: unchanged
    with_carbon = treated(28, 3.7, train + ["ozonation", "bac"])["toc_mg_l"]
    assert abs(with_carbon - treated(28, 3.7)["toc_mg_l"] * 0.9 * 0.6) < 0.01                        # later steps still act


def test_flow_redistribution_and_one_filter_out():
    """Redistribution and n-1 are separate operating modes; fixed rate stays the default and the baseline."""
    from apps.drinking_water_app.engine.calculations import run_full_analysis
    from apps.drinking_water_app.engine.filter_capacity import _filters_from_basis, CapacityBasis
    from apps.drinking_water_app.engine.boq import DWBasis
    ef = _filters_from_basis(50.0, 1.0, DWBasis(), CapacityBasis())
    area = ef["area_m2"]
    ef = {k: ef[k] for k in ("number", "area_m2", "media", "backwash_volume_m3", "available_head_m")}
    base = {"turbidity_ntu": 5, "toc_mg_l": 5, "tds_mg_l": 300, "hardness_mg_l": 150, "iron_mg_l": 0.1,
            "manganese_mg_l": 0.02, "colour_hu": 10, "algal_cells_ml": 500}
    def run(flow, mode=None, clar="sedimentation", **sw):
        techs = ["screening", "coagulation_flocculation"] + ([clar] if clar else []) + [
            "rapid_gravity_filtration", "uv_disinfection", "chlorination", "sludge_thickening"]
        i = {"plant_type": "conventional", "flow_ML_d": flow, "source_water": dict(base, **sw), "selected_technologies": techs,
             "coagulant": "alum", "peak_factor": 1.0, "existing_filters": dict(ef)}
        if mode:
            i["filter_operating_mode"] = mode
        return run_full_analysis(i)
    # hydraulic acceptance: m/h with five, four and three filters in service, on the unrounded area
    want = {30: (3.84, 4.80, 6.40), 40: (5.12, 6.40, 8.53), 50: (6.40, 8.00, 10.67), 60: (7.68, 9.60, 12.80)}
    for flow, rates in want.items():
        h = run(float(flow))["filter_capacity"]["hydraulic_rates_m_h"]
        assert tuple(round(h[k], 2) for k in ("all_in_service", "one_out", "two_out")) == rates, (flow, h)
    # fixed rate is the default and is unchanged
    fx = run(50.0)["filter_capacity"]
    assert fx["mode"] == "fixed_rate" and abs(fx["net_output_ML_d"] - 49.0517) < 1e-3 and "fixed_rate_reference" not in fx
    assert CapacityBasis().operating_mode == "fixed_rate" and CapacityBasis().max_continuous_rate_m_h == 8.0 and CapacityBasis().max_temporary_rate_m_h == 10.0
    # redistribution at 50 ML/d: four filters carry the flow at 8.0 m/h during a wash, so nothing is lost to washing time
    rd_all = run(50.0, "redistribution")
    rd = rd_all["filter_capacity"]
    assert rd["mode"] == "redistribution" and rd["filtration_rate_m_h"] == 6.4 and rd["filtration_rate_during_wash_m_h"] == 8.0
    assert abs(rd["gross_filtered_ML_d"] - 50.0) < 1e-6 and abs(rd["net_output_ML_d"] - (50.0 - rd["wash_water_ML_d"])) < 1e-3
    assert rd["net_output_ML_d"] > fx["net_output_ML_d"] and abs(rd["fixed_rate_reference"]["net_output_ML_d"] - fx["net_output_ML_d"]) < 1e-9
    assert rd["backwashes_taken_per_day"] >= fx["backwashes_taken_per_day"] and not rd["rate_flags"]
    assert rd_all["residuals_balance"]["case"]["washes_per_day"] == int(rd["backwashes_taken_per_day"])
    h = rd["filter_hours"]
    assert abs(h["filtering"] + h["washing"] + h["waiting"] + h["unavailable"] - h["total"]) < 1e-6
    # one filter out at 50 ML/d: four at 8.0 m/h all day is exactly the continuous limit; a wash would need 10.67 and gets 10
    n1 = run(50.0, "n_minus_1")["filter_capacity"]
    assert n1["filters_available"] == 4 and n1["filtration_rate_m_h"] == 8.0 and n1["filtration_rate_during_wash_m_h"] == 10.0
    assert n1["status"] == "rate limited" and 0 < n1["throughput_lost_ML_d"] < 0.5 and any("temporary limit" in x for x in n1["rate_flags"])
    assert n1["filter_hours"]["unavailable"] == 24.0
    # one filter out at 60 ML/d: four filters at 8 m/h cannot pass more than 4 x area x 8 x 24
    n6 = run(60.0, "n_minus_1")["filter_capacity"]
    assert n6["gross_filtered_ML_d"] <= 4 * area * 8.0 * 24.0 / 1000.0 + 1e-6 and n6["status"] == "rate limited"
    assert any("continuous limit" in x for x in n6["rate_flags"]) and n6["demand_met_ratio"] < 0.85
    # a higher rate shortens the run and adds washes; the solids a bed holds at the end of its run do not change
    dirty_fx = run(50.0, None, turbidity_ntu=50, colour_hu=25)["filter_capacity"]
    dirty_rd = run(50.0, "redistribution", turbidity_ntu=50, colour_hu=25)["filter_capacity"]
    dirty_n1 = run(50.0, "n_minus_1", turbidity_ntu=50, colour_hu=25)["filter_capacity"]
    assert dirty_n1["scheduled_run_h"] < dirty_rd["scheduled_run_h"] < dirty_fx["scheduled_run_h"]
    assert abs(dirty_rd["solids_held_kg_m2"] - dirty_fx["solids_held_kg_m2"]) < 0.02 and abs(dirty_n1["solids_held_kg_m2"] - dirty_fx["solids_held_kg_m2"]) < 0.02
    assert dirty_n1["clean_bed_m"] > dirty_n1["clean_bed_at_design_rate_m"]
    for c in (dirty_rd, dirty_n1):                               # mean rate x filtering hours x area is the flow filtered
        assert abs(c["mean_rate_m_h"] * c["filter_hours"]["filtering"] * area / 1000.0 - c["gross_filtered_ML_d"]) < 0.01
    odd = run(50.0, "something else")
    assert odd["filter_capacity"]["status"] == "not assessed" and odd["filter_capacity"]["net_output_ML_d"] is None
    assert odd["residuals_balance"] is None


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
