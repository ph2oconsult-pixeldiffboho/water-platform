"""
Road test findings: one test for each of the ten issues the four-module road test found.

 1. WaterPoint: one answer on the preferred option (ranking, decision and report agree).
 2. WaterPoint: MABR and BNR secondary clarifiers are sized on the same basis.
 3. WaterPoint: the runner-up note reads as a sentence.
 4. AquaPoint: the preferred archetype is the top-scoring one.
 5. AquaPoint: no ozone and bromide warning where no ozone archetype is in play.
 6. AquaPoint: the MCA score separates trains.
 7. AquaPoint: report section numbers are continuous.
 8. BioPoint: the ranking depends on scale.
 9. BioPoint: gasification leaves ash.
10. PurePoint: the Class C train meets Class C, and a failing train is flagged on its BoQ.
"""
import logging
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from core.costing.cost_mode import set_costs_enabled


# ── WaterPoint ───────────────────────────────────────────────────────────────

def _wp_project():
    from tests.support.sample_project import make_project
    return make_project()


def test_01_waterpoint_one_answer():
    from core.decision.scoring_engine import ScoringEngine, WeightProfile
    from core.decision.compliance import compliance_map_for
    from core.reporting.report_engine import ReportEngine
    from domains.wastewater.decision_engine import evaluate_scenario
    from domains.wastewater.input_model import WastewaterInputs
    set_costs_enabled(None)
    project = _wp_project()
    scs = list(project.scenarios.values())
    cmap = compliance_map_for(scs)
    failing = {n for n, s in cmap.items() if s == "Non-compliant"}
    assert failing == {"BNR", "MABR"}, failing

    # a ranking asked for without a compliance map still excludes failing options
    bare = ScoringEngine().score(scs, weight_profile=WeightProfile.BALANCED)
    assert bare.preferred.scenario_name not in failing
    assert {o.scenario_name for o in bare.excluded} == failing

    decision = evaluate_scenario(scs, WastewaterInputs(design_flow_mld=10.0))
    assert set(decision.non_viable) == failing

    report = ReportEngine().build_report(project, list(project.scenarios.keys()), True)
    sr = report.scoring_result
    pref = sr.preferred.scenario_name
    # The report prefers a plant that passes on its own account: it is not mapped back
    # to the option it was modified from. tests/test_red_team_review.py checks its
    # quantities in the exported PDF and workbook.
    pref_scenario = next(s for s in scs + list(report.fixed_scenarios or []) if s.scenario_name == pref)
    assert pref_scenario.compliance_status == "Compliant"
    assert pref_scenario.treatment_pathway.technology_sequence[0] == decision.recommended_tech
    assert pref not in failing
    # failing options keep the compliance reason
    for o in sr.scored_options:
        if o.scenario_name in failing:
            assert not o.is_eligible and "Non-compliant" in o.excluded_reason, o.excluded_reason
    # the statement quotes the same scores as the table
    assert pref in sr.recommendation and f"({sr.preferred.total_score:.1f}/100)" in sr.recommendation
    assert "score identically" not in sr.recommendation
    # the first step of the pathway does not name a failing option
    step1 = report.decision_pathway[0]["outcome"]
    assert not any(f"Preferred: {n} " in step1 for n in failing), step1


def test_02_waterpoint_mabr_clarifier_basis():
    project = _wp_project()
    tp = {s.scenario_name: list(s.domain_specific_outputs["technology_performance"].values())[0]
          for s in project.scenarios.values()}
    bnr, mabr = tp["BNR"], tp["MABR"]
    assert abs(bnr["clarifier_area_m2"] - mabr["clarifier_area_m2"]) <= 1, (bnr["clarifier_area_m2"], mabr["clarifier_area_m2"])
    assert bnr["n_clarifiers"] == mabr["n_clarifiers"]
    # and both follow the input peak factor
    from tests.support.sample_project import make_project
    tp2 = {s.scenario_name: list(s.domain_specific_outputs["technology_performance"].values())[0]
           for s in make_project(peak_flow_factor=3.0).scenarios.values()}
    assert tp2["MABR"]["clarifier_area_m2"] > mabr["clarifier_area_m2"] * 1.9


def test_03_waterpoint_runner_up_note_reads():
    src_e = (ROOT / "core/reporting/report_engine.py").read_text()
    src_x = (ROOT / "core/reporting/report_exporter.py").read_text()
    assert "Runner-up preferred where" in src_x and "Runner-up preferred when" not in src_x
    assert '"preferred where higher compliance' not in src_e and '"preferred where lowest operational' not in src_e
    from core.reporting.report_engine import ReportEngine
    project = _wp_project()
    report = ReportEngine().build_report(project, list(project.scenarios.keys()), True)
    note = (report.decision_summary or {}).get("runner_up_note", "")
    assert note and not note.lower().startswith("preferred"), note


# ── AquaPoint ────────────────────────────────────────────────────────────────

def _reason(**kw):
    from apps.drinking_water_app.engine.reasoning import SourceWaterInputs, run_reasoning_engine
    return run_reasoning_engine(SourceWaterInputs(**kw))


def test_04_aquapoint_preferred_is_top_scorer():
    for kw in ({}, {"turbidity_p95_ntu": 80, "turbidity_median_ntu": 10}, {"turbidity_p95_ntu": 300, "turbidity_median_ntu": 20},
               {"algae_risk": "moderate"}, {"toc_median_mg_l": 10}):
        r = _reason(**kw)
        if not r.archetype_selection.recommendation_is_default:
            continue
        top = next(s for s in r.scores if s.tier1_pass)
        pref = next(s for s in r.scores if s.archetype_key == r.preferred_archetype_key)
        assert pref.overall_score == top.overall_score, (kw, r.preferred_archetype_key, top.archetype_key)
        assert r.preferred_archetype_label in r.executive_summary
    # DAF no longer scores the same whatever the solids load
    d = lambda r: next(s.overall_score for s in r.scores if s.archetype_key == "D")
    assert d(_reason(turbidity_p95_ntu=300, turbidity_median_ntu=20)) < d(_reason()) < d(_reason(algae_risk="moderate"))
    assert _reason().preferred_archetype_key == "B"
    assert _reason(algae_risk="moderate").preferred_archetype_key == "D"
    assert _reason(turbidity_p95_ntu=300, turbidity_median_ntu=20).preferred_archetype_key == "B"


def test_05_aquapoint_bromide_warning_needs_ozone():
    r = _reason()
    assert not any(a.key == "G" for a in r.archetype_selection.viable_archetypes)
    assert not any("BROMIDE" in w.upper() for w in r.key_warnings), r.key_warnings
    r2 = _reason(toc_median_mg_l=10)
    assert any(a.key == "G" for a in r2.archetype_selection.viable_archetypes)
    assert any("BROMIDE" in w.upper() for w in r2.key_warnings)


SW = {"turbidity_ntu": 5, "toc_mg_l": 5, "tds_mg_l": 300, "hardness_mg_l": 150, "iron_mg_l": 0.1, "manganese_mg_l": 0.02,
      "colour_hu": 15, "algal_cells_ml": 0}
CONV = ["screening", "coagulation_flocculation", "sedimentation", "rapid_gravity_filtration", "uv_disinfection", "chlorination",
        "sludge_thickening"]
MEMB = ["screening", "coagulation_flocculation", "mf_uf", "ro", "uv_disinfection", "chlorination", "brine_management"]


def _analyse(train, plant_type):
    from apps.drinking_water_app.engine import run_full_analysis
    return run_full_analysis({"plant_type": plant_type, "flow_ML_d": 10.0, "peak_factor": 1.5, "source_water": dict(SW),
                              "selected_technologies": list(train), "coagulant": "alum", "project_name": "t"})


def test_06_aquapoint_mca_separates_trains():
    from apps.drinking_water_app.engine.calculations import _log_scale_score
    set_costs_enabled(None)
    conv, memb = _analyse(CONV, "conventional")["mca"], _analyse(MEMB, "membrane")["mca"]
    assert conv["total_score"] < 95, conv
    assert conv["total_score"] - memb["total_score"] >= 8, (conv["total_score"], memb["total_score"])
    assert conv["scores"]["energy"] - memb["scores"]["energy"] >= 20
    assert memb["scores"]["water_quality"] >= conv["scores"]["water_quality"]     # more margin below the guidelines
    assert _log_scale_score(50, 50, 4000) == 100 and _log_scale_score(4000, 50, 4000) == 0
    assert 40 < _log_scale_score(447, 50, 4000) < 60                              # geometric midpoint scores 50


def test_07_aquapoint_report_numbering_continuous():
    from apps.drinking_water_app.pages.page_05_report import _build_report_text
    inp = {"plant_type": "conventional", "flow_ML_d": 10.0, "peak_factor": 1.5, "source_water": dict(SW),
           "selected_technologies": list(CONV), "coagulant": "alum", "project_name": "t"}
    from apps.drinking_water_app.engine import run_full_analysis
    for on in (None, True):
        set_costs_enabled(on)
        try:
            text = _build_report_text(inp, run_full_analysis(dict(inp)))
        finally:
            set_costs_enabled(None)
        nums = [int(m) for m in re.findall(r"^## (\d+)\. ", text, re.M)]
        assert nums == list(range(1, len(nums) + 1)), nums


# ── BioPoint ─────────────────────────────────────────────────────────────────

def _bp(ds, ad=True, vs=70.0):
    app = str(ROOT / "apps" / "biosolids_app")
    if app not in sys.path:
        sys.path.insert(0, app)
    from engine.input_schema import BioPointV1Inputs, FeedstockInputsV2, AssetInputs, StrategicInputs
    from engine.biopoint_v1_runner import run_biopoint_v1
    return run_biopoint_v1(BioPointV1Inputs(
        feedstock=FeedstockInputsV2(dry_solids_tpd=ds, dewatered_ds_percent=20.0, volatile_solids_percent=vs,
                                    gross_calorific_value_mj_per_kg_ds=12.0, pfas_present="unknown"),
        assets=AssetInputs(anaerobic_digestion_present=ad, average_transport_distance_km=50.0),
        strategic=StrategicInputs(regulatory_pressure="moderate", optimisation_priority="balanced")))


def test_08_biopoint_ranking_depends_on_scale():
    set_costs_enabled(None)
    small, mid, large = _bp(1.5, ad=False), _bp(10.0), _bp(60.0)
    by = lambda r: {f.pathway_type: f for f in r["flowsheets"]}
    s, m, l = by(small), by(mid), by(large)
    assert {t: f.score for t, f in s.items()} != {t: f.score for t, f in m.items()}
    # HTC is not offered at town scale, and is at regional scale
    assert s["HTC_sidestream"].decision_status == "Not recommended" and s["HTC_sidestream"].scale_fit.not_recommended
    assert m["HTC_sidestream"].scale_fit.at_scale and m["HTC_sidestream"].rank == 1
    lead = min(small["flowsheets"], key=lambda f: f.rank)
    assert lead.decision_status != "Not recommended" and not lead.scale_fit.not_recommended
    assert small["board_output"].recommended_pathway == lead.name
    # incineration needs a large works
    assert s["incineration"].decision_status == m["incineration"].decision_status == "Not recommended"
    assert l["incineration"].scale_fit.at_scale and l["incineration"].score > m["incineration"].score
    assert any("SCALE" in w for w in small["warnings"]) and not any("SCALE" in w for w in large["warnings"])
    # nothing ruled out for scale ranks above a pathway that is not
    ranks = sorted(small["flowsheets"], key=lambda f: f.rank)
    flags = [f.scale_fit.not_recommended for f in ranks]
    assert flags == sorted(flags)


def test_09_biopoint_gasification_leaves_ash():
    r = _bp(10.0)
    g = next(f for f in r["flowsheets"] if f.pathway_type == "gasification")
    mb = g.mass_balance
    assert mb.residual_wet_mass_tpd >= 3.0 - 1e-6, mb.residual_wet_mass_tpd       # 30% ash in 10 t/d
    assert mb.total_mass_reduction_pct < 100
    # ash is conserved in every pathway, whatever the volatile fraction
    for vs in (55.0, 70.0, 80.0):
        for f in _bp(10.0, vs=vs)["flowsheets"]:
            assert f.mass_balance.residual_ds_tpd >= 10.0 * (1 - vs / 100) - 1e-6, (vs, f.name, f.mass_balance.residual_ds_tpd)
    src = (ROOT / "apps/biosolids_app/engine/inevitability.py").read_text()
    assert "of 9 pathways" not in src


# ── PurePoint ────────────────────────────────────────────────────────────────

def test_10_purepoint_class_c_meets_class_c():
    from apps.prw_app.engine.reasoning import EffluentInputs, run_reasoning_engine
    from apps.prw_app.engine import constants as k
    r = run_reasoning_engine(EffluentInputs(effluent_type="bnr", product_flow_mld=5.0, peak_factor=1.2, nh3=1.0, no3=8.0,
                                            tss_med=10.0, tss_p95=20.0, tss_p99=30.0))
    c = r.classes["C"]
    assert c.feasible and all(v >= 0 for v in c.lrv_margin.values()), c.lrv_margin
    assert any("UV" in s for s in c.train["steps"])
    assert c.boq.find("UV") is not None
    assert not any("ozone" in w.lower() for w in c.warnings), c.warnings
    assert not any("does not meet" in w for w in c.boq.warnings)
    assert any("ozone" in w.lower() for w in r.classes["A"].warnings)
    # every standard train meets its own class on a clean effluent
    clean = run_reasoning_engine(EffluentInputs(effluent_type="bnr"))
    # a train that fails is flagged on its bill of quantities
    saved = dict(k.LRV_REQUIRED["C"])
    try:
        k.LRV_REQUIRED["C"]["protozoa"] = 9.0
        bad = run_reasoning_engine(EffluentInputs(effluent_type="bnr")).classes["C"]
        assert not bad.feasible and bad.boq.warnings and "does not meet the Class C" in bad.boq.warnings[0]
        assert "protozoa" in bad.boq.warnings[0]
    finally:
        k.LRV_REQUIRED["C"].update(saved)
    assert clean.classes["C"].feasible


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn(); print(f"  PASS  {name}")
        except Exception as e:                       # noqa: BLE001
            failed += 1; print(f"  FAIL  {name}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
