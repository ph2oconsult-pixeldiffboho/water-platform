"""
Red team review of the road test fixes. One test for each correction asked for.

RT-01  The recommended plant is the plant in the comparison table, the PDF and the
       exported workbook. Checked on the exported files, against an independent sum.
RT-02  One SBR fill ratio criterion in the sizing module, the stress test, platform
       QA, the remediation, the report and the BoQ.
RT-03  Every weight profile applies the same compliance and feasibility gates.
RT-04  Decision scores are shown to one decimal place; a close result is co-shortlisted.
RT-05  A BioPoint pathway below its practical scale is never unconditionally preferred;
       the minimums are editable and documented.
RT-06  No chlorine protozoa credit; UV virus credit on its validation basis.
RT-07  (this file) the exported PDF and Excel quantities are read back and compared
       with the recommended scenario itself.
"""
import inspect
import io
import logging
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from core.costing.cost_mode import set_costs_enabled

_CACHE = {}


def costs_off(fn):
    """These checks describe the default, cost-free outputs: pin the switch off while they run."""
    import functools

    @functools.wraps(fn)
    def run(*a, **k):
        set_costs_enabled(False)
        try:
            return fn(*a, **k)
        finally:
            set_costs_enabled(None)
    return run


def _wp():
    """Project, report, PDF text and workbook for the reference town, built once."""
    if _CACHE:
        return _CACHE
    from tests.support.sample_project import make_project
    from core.reporting.report_engine import ReportEngine
    from core.reporting.report_exporter import ReportExporter
    from core.boq import boq_for_scenario, boqs_to_xlsx
    from pypdf import PdfReader
    import openpyxl
    project = make_project()
    report = ReportEngine().build_report(project, list(project.scenarios.keys()), True)
    mode = [p.default for n, p in inspect.signature(ReportExporter.to_pdf).parameters.items() if n == "mode"]
    pdf = ReportExporter.to_pdf(report, mode=mode[0]) if mode else ReportExporter.to_pdf(report)
    text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(pdf)).pages)
    everything = list(project.scenarios.values()) + list(report.fixed_scenarios or [])
    pref = next(s for s in everything if s.scenario_name == report.scoring_result.preferred.scenario_name)
    with tempfile.TemporaryDirectory() as d:
        path = boqs_to_xlsx([boq_for_scenario(pref)], os.path.join(d, "boq.xlsx"))
        wb = openpyxl.load_workbook(path)
        rows = [r for ws in wb.worksheets for r in ws.iter_rows(values_only=True)]
    _CACHE.update(project=project, report=report, text=text, flat=re.sub(r"\s+", " ", text),
                  pref=pref, rows=rows, everything=everything)
    return _CACHE


def _xlsx_qty(rows, label):
    for r in rows:
        cells = [c for c in r if c is not None]
        for i, c in enumerate(cells):
            if isinstance(c, str) and c.strip() == label:
                return next(x for x in cells[i + 1:] if isinstance(x, (int, float)))
    raise AssertionError(f"'{label}' not in workbook")


def _pdf_boq_block(flat, name):
    """The PDF's bill of quantities text for one option: from its table heading to the next option's."""
    body = flat[flat.index("6. Bill of Quantities"):]
    head = " Ref Description Quantity Unit B PROCESS TANKAGE"
    i = body.index(" " + name + head)
    nxt = re.search(r"t DS/yr [^|]{2,60}?" + re.escape(head), body[i + len(name) + len(head):])
    return body[i: i + len(name) + len(head) + nxt.start()] if nxt else body[i:]


# ── RT-01 ────────────────────────────────────────────────────────────────────

@costs_off
def test_rt01_recommended_plant_is_the_plant_measured():
    from core.engineering.hydraulic_stress import run_all_hydraulic_stress, SBR_WORKING_FRACTION
    c = _wp()
    pref, report = c["pref"], c["report"]
    base = next(s for s in c["project"].scenarios.values() if s.scenario_name == "AGS")
    tp = pref.domain_specific_outputs["technology_performance"]["granular_sludge"]
    tp0 = base.domain_specific_outputs["technology_performance"]["granular_sludge"]
    assert pref.scenario_name == "AGS + 4th Reactor" and pref.quantities_recalculated

    # the recommended scenario itself is a four-reactor plant that passes
    n, each = tp["n_reactors"], tp0["vol_per_reactor_m3"]
    assert n == 4 and tp0["n_reactors"] == 3
    expected_volume = n * tp0["reactor_volume_m3"] / tp0["n_reactors"]            # same reactor size, one more
    assert abs(tp["reactor_volume_m3"] - expected_volume) <= 1.0, (tp["reactor_volume_m3"], expected_volume)
    assert abs(tp["reactor_volume_m3"] / tp0["reactor_volume_m3"] - 4 / 3) < 0.01
    # fill ratio from first principles: fill at average flow over the exchangeable volume
    avg_m3h = 10.0 * 1000 / 24
    fill_ratio = avg_m3h * (tp["cycle_time_hours"] / n) / (tp["reactor_volume_m3"] / n * SBR_WORKING_FRACTION)
    assert abs(fill_ratio - 0.75) < 0.01 and abs(tp["peak_fill_ratio"] - 0.75) < 0.01
    hs = run_all_hydraulic_stress([pref])[pref.scenario_name]
    assert hs.overall_status == "PASS", [(k.name, k.status) for k in hs.checks]
    assert pref.treatment_pathway.technology_parameters["granular_sludge"]["n_reactors"] == 4

    # exported workbook: the quantities of the recommended plant, not of the plant it replaced
    rows = c["rows"]
    assert abs(_xlsx_qty(rows, "AGS SBR reactor tankage") - expected_volume) <= 1.0
    assert abs(_xlsx_qty(rows, "AGS SBR reactor tankage: plan area") - expected_volume / 4.5) <= 1.0
    assert _xlsx_qty(rows, "Decanter mechanisms") == 4 and _xlsx_qty(rows, "SBR automation + controls") == 4
    assert any(isinstance(x, str) and x.startswith("4 reactors, each") for r in rows for x in r if x)
    from core.boq import boq_for_scenario
    b1, b0 = boq_for_scenario(pref), boq_for_scenario(base)
    for label in ("AGS SBR reactor tankage: wall concrete", "AGS SBR reactor tankage: base slab concrete",
                  "AGS SBR reactor tankage: wall formwork", "AGS SBR reactor tankage: reinforcement",
                  "AGS SBR reactor tankage: bulk excavation", "Total structural concrete"):
        assert b1.find(label).quantity > b0.find(label).quantity * 1.05, label
    assert abs(_xlsx_qty(rows, "Total structural concrete, all structures")
               - b1.find("Total structural concrete").quantity) < 0.6
    # four equal tanks: slab concrete is 4/3 of three equal tanks
    assert abs(b1.find("AGS SBR reactor tankage: base slab concrete").quantity
               / b0.find("AGS SBR reactor tankage: base slab concrete").quantity - 4 / 3) < 0.01
    # balance tank holds the peak inflow while no reactor fills: 3/4 of a cycle at peak
    assert abs(_xlsx_qty(rows, "Flow balance tank") - 1.5 * avg_m3h * tp["cycle_time_hours"] * 3 / 4) <= 1.0
    assert not any("unmodified configuration" in w for w in b1.warnings)
    assert "Modified from AGS" in b1.process_assumptions[0]

    # exported PDF: comparison and design tables, and the BoQ section, carry the same plant
    flat = c["flat"]
    vol = tp["reactor_volume_m3"]                       # within 1 m³ of the independent sum above
    assert f"{vol:,.0f} m3" in flat, "design table lacks the recommended reactor volume"
    assert f"Reactor: {vol:.0f} m³ | Footprint: {tp['footprint_m2']:.0f} m² | 4 reactors" in flat, "process flow diagram"
    row = next(r for r in report.comparison_table if r["Criterion"].startswith("Reactor Volume"))
    assert row[pref.scenario_name] == f"{vol:.0f}" and row["AGS"] == f"{tp0['reactor_volume_m3']:.0f}"
    block = _pdf_boq_block(flat, pref.scenario_name)
    assert re.search(rf"AGS SBR reactor tankage\s+{vol:,.0f}\s+m3", block), block[:400]
    assert re.search(r"Decanter mechanisms\s+4\s+units", block) and re.search(r"SBR automation \+ controls\s+4\s+units", block)
    assert pref.scenario_name in report.scenario_design_data
    assert report.scenario_design_data[pref.scenario_name]["tech_performance"]["granular_sludge"]["n_reactors"] == 4
    assert pref.scenario_name in report.boq_tables


@costs_off
def test_rt01_single_option_export_leads_with_the_modified_plant():
    from core.boq import boqs_for_export
    c = _wp()
    base = next(s for s in c["project"].scenarios.values() if s.scenario_name == "AGS")
    boqs, rem = boqs_for_export(base)
    assert rem is not None and [b.title for b in boqs] == ["AGS + 4th Reactor", "AGS"]
    assert boqs[0].find("Decanter mechanisms").quantity == 4
    mbr = next(s for s in c["project"].scenarios.values() if s.scenario_name == "MBR")
    boqs2, rem2 = boqs_for_export(mbr)
    assert rem2 is None and len(boqs2) == 1
    # a fix the process model cannot recalculate is declared on the bill, not hidden
    from core.engineering import remediation as R
    mod = R._build_modified_scenario(base, "AGS + something", 0.0, 0.0)
    assert R._recalculate_modified(mod, base, "granular_sludge", {"no_such_parameter": 1}, "Add something.") is False
    from core.boq import boq_for_scenario
    assert "unmodified configuration" in boq_for_scenario(mod).warnings[0]


# ── RT-02 ────────────────────────────────────────────────────────────────────

@costs_off
def test_rt02_one_sbr_fill_criterion():
    from core.engineering import hydraulic_stress as H
    from core.decision.platform_qa import run_platform_qa
    assert (H.SBR_FILL_RATIO_WARN, H.SBR_FILL_RATIO_FAIL) == (0.85, 0.95)
    for ratio, want in ((0.75, "PASS"), (0.85, "PASS"), (0.86, "WARNING"), (0.949, "WARNING"), (0.95, "FAIL"), (1.0, "FAIL")):
        assert H.sbr_fill_status(ratio) == want, (ratio, H.sbr_fill_status(ratio))
    c = _wp()
    base = next(s for s in c["project"].scenarios.values() if s.scenario_name == "AGS")
    report, pref = c["report"], c["pref"]
    hs = report.hydraulic_stress["AGS"]
    check = next(k for k in hs.checks if k.name == "SBR Fill Ratio")
    assert check.status == "FAIL" and "limit of 0.95" in check.note and "> 1.0" not in check.note
    # the sizing module describes the same ratio in the same words
    from core.boq import boq_for_scenario
    for s, verdict in ((base, "at or above the limit of 0.95"), (pref, "within the limit of 0.85")):
        notes = " ".join(boq_for_scenario(s).process_assumptions)
        assert f"fill ratio {s.domain_specific_outputs['technology_performance']['granular_sludge']['peak_fill_ratio']:.2f} is {verdict}" in notes, notes[:600]
        assert "adequate" not in notes.lower().split("fill ratio")[1][:120]
    # platform QA and the remediation use it too
    rem = report.remediation_results[0]
    assert rem.hydraulic_status_after == "PASS" and "limit 0.85" in rem.hydraulic_note_after
    for src in ("core/decision/platform_qa.py", "core/engineering/remediation.py",
                "domains/wastewater/technologies/granular_sludge.py", "core/engineering/hydraulic_stress.py"):
        code = (ROOT / src).read_text()
        assert "≥ 1.0" not in code.replace("≥ 1.0 →", "") or src.endswith("remediation.py"), src
        assert "fill_ratio <= 1.0" not in code and "< 0.90" not in code, src
    flat = c["flat"]
    assert "fill ratio at peak 1.00 > 1.0" not in flat and "= 1.00 ≥ 1.0" not in flat
    assert "1.00 is at or above the limit of 0.95" in flat


# ── RT-03 ────────────────────────────────────────────────────────────────────

@costs_off
def test_rt03_every_profile_applies_the_same_gates():
    from core.decision.scoring_engine import ScoringEngine, WeightProfile
    from core.engineering.feasibility_status import score_with_feasibility
    c = _wp()
    report = c["report"]
    scs = list(c["project"].scenarios.values())
    failing = {"BNR", "MABR", "AGS"}             # two miss effluent targets, one fails the peak flow check
    assert report.hydraulic_stress["AGS"].overall_status == "FAIL"
    seen = set()
    for profile in WeightProfile:
        try:
            res = score_with_feasibility(ScoringEngine(), scs, profile, report.hydraulic_stress,
                                         report.remediation_results, report.feasibility_statuses)
        except Exception:
            continue                              # profiles that need extra inputs (custom, brownfield)
        seen.add(profile)
        eligible = {o.scenario_name for o in res.scored_options if o.is_eligible}
        assert not (eligible & failing), (profile, eligible)
        assert res.preferred.scenario_name not in failing and res.preferred.rank == 1
        assert f"({res.preferred.total_score:.1f}/100)" in res.recommendation
        ags = next(o for o in res.scored_options if o.scenario_name == "AGS")
        assert "Carried forward as AGS + 4th Reactor" in ags.excluded_reason
    assert {WeightProfile.BALANCED, WeightProfile.LOW_CARBON} <= seen
    low = report.carbon_pathway_result
    assert low.preferred.scenario_name not in failing
    assert {o.scenario_name for o in low.scored_options if o.is_eligible} == \
           {o.scenario_name for o in report.scoring_result.scored_options if o.is_eligible}
    m = re.search(r"Low-carbon profile: (.+?) \(\d", c["flat"])
    assert m and m.group(1).strip() == low.preferred.scenario_name, m and m.group(1)


# ── RT-04 ────────────────────────────────────────────────────────────────────

@costs_off
def test_rt04_scores_to_one_decimal_and_close_results_co_shortlisted():
    c = _wp()
    sr, flat = c["report"].scoring_result, c["flat"]
    p, r = sr.preferred, sr.runner_up
    assert f"{p.scenario_name} ({p.total_score:.1f}/100)" in flat and f"{r.scenario_name} ({r.total_score:.1f}/100)" in flat
    # no decision score without its decimal (complexity ratings are whole numbers by design)
    whole = [m for m in re.findall(r".{45}\(\d{1,3}/100\)", flat) if "complexity" not in m]
    assert not whole, whole[:3]
    gap = p.total_score - r.total_score
    assert sr.close_decision and gap <= sr.close_decision_threshold
    assert f"DECISION SUMMARY — {p.scenario_name} AND {r.scenario_name} CO-SHORTLISTED" in flat
    assert f"Leading option {p.scenario_name} Co-shortlisted {r.scenario_name}" in flat
    assert f"Preferred option: {p.scenario_name}" not in flat and "RECOMMENDED Preferred option" not in flat
    assert "are co-shortlisted" in sr.recommendation and "neither is preferred on score" in sr.recommendation
    assert f"gap is {gap:.1f} points (threshold {sr.close_decision_threshold:.1f})" in flat


# ── RT-05 ────────────────────────────────────────────────────────────────────

def _bp(ds, **assets):
    app = str(ROOT / "apps" / "biosolids_app")
    if app not in sys.path:
        sys.path.insert(0, app)
    from engine.input_schema import BioPointV1Inputs, FeedstockInputsV2, AssetInputs, StrategicInputs
    from engine.biopoint_v1_runner import run_biopoint_v1
    return run_biopoint_v1(BioPointV1Inputs(
        feedstock=FeedstockInputsV2(dry_solids_tpd=ds, dewatered_ds_percent=20.0, volatile_solids_percent=70.0,
                                    gross_calorific_value_mj_per_kg_ds=12.0, pfas_present="unknown"),
        assets=AssetInputs(average_transport_distance_km=50.0, **assets),
        strategic=StrategicInputs(regulatory_pressure="moderate", optimisation_priority="balanced")))


@costs_off
def test_rt05_below_scale_is_never_unconditionally_preferred():
    for ds in (0.5, 1.0, 1.5, 1.9, 2.0, 3.0, 4.9, 5.0, 10.0, 29.0, 30.0, 49.0, 60.0):
        for ad in (False, True):
            r = _bp(ds, anaerobic_digestion_present=ad)
            for f in r["flowsheets"]:
                if not f.scale_fit.at_scale:
                    assert f.decision_status != "Preferred", (ds, ad, f.name)
                if f.scale_fit.not_recommended:
                    assert f.decision_status == "Not recommended", (ds, ad, f.name)
            lead = min(r["flowsheets"], key=lambda f: f.rank)
            head = r["board_output"].headline_statement
            assert head.startswith("Preferred pathway is") == (lead.decision_status == "Preferred"), (ds, ad, head[:80])
    # greenfield town: digestion leads on conditions, by a margin that is not a preference
    r = _bp(1.5, anaerobic_digestion_present=False)
    lead = min(r["flowsheets"], key=lambda f: f.rank)
    assert lead.pathway_type == "AD" and lead.decision_status == "Viable but conditional"
    head = r["board_output"].headline_statement
    assert head.startswith("Leading pathway, on conditions, is") and "not a compelling preference" in head
    assert "below the practical minimum of 2 t/d" in head


@costs_off
def test_rt05_scale_minimums_are_editable_and_documented():
    app = str(ROOT / "apps" / "biosolids_app")
    if app not in sys.path:
        sys.path.insert(0, app)
    from engine import scale_fit as S
    assert {k: v[0] for k, v in S.MINIMUM_SCALE_BASIS.items()} == {
        "baseline": 0.0, "drying_only": 2.0, "decentralised": 2.0, "AD": 2.0, "HTC": 5.0, "HTC_sidestream": 5.0,
        "pyrolysis": 5.0, "centralised": 5.0, "gasification": 30.0, "incineration": 50.0, "thp_incineration": 50.0}
    assert all(len(v[1]) > 15 for v in S.MINIMUM_SCALE_BASIS.values())
    # the graduated treatment
    assert S.assess_scale("HTC", 5.0).at_scale and S.assess_scale("HTC", 2.5).status == "Below practical scale"
    assert S.assess_scale("HTC", 2.4).not_recommended and S.assess_scale("HTC", 4.0).multiplier == 0.8
    by = lambda r: {f.pathway_type: f for f in r["flowsheets"]}
    # override: HTC allowed at 1 t/d
    r = by(_bp(1.5, anaerobic_digestion_present=False, practical_minimum_scale_tds_d={"HTC": 1.0, "HTC_sidestream": 1.0}))
    assert r["HTC_sidestream"].scale_fit.at_scale and r["HTC_sidestream"].scale_fit.minimum_tds_d == 1.0
    # existing digestion is assessed at scale; a new one at this size is not
    assert by(_bp(1.5, anaerobic_digestion_present=True))["AD"].scale_fit.at_scale
    assert not by(_bp(1.5, anaerobic_digestion_present=False))["AD"].scale_fit.at_scale
    # imported or co-digestion feed counts towards scale
    r = by(_bp(1.5, anaerobic_digestion_present=False, imported_feed_for_scale_tds_d=4.0))
    assert r["HTC"].scale_fit.at_scale and r["AD"].scale_fit.at_scale and "imported" in r["HTC"].scale_fit.note
    # waste heat covering half the dryer heat halves the drying minimum
    dry = by(_bp(1.5, anaerobic_digestion_present=False))["drying_only"]
    need = dry.drying_calc.drying_energy_actual_kwh_per_day
    assert not dry.scale_fit.at_scale and need > 0
    warm = by(_bp(1.5, anaerobic_digestion_present=False, waste_heat_available_kwh_per_day=need * 0.6))["drying_only"]
    assert warm.scale_fit.at_scale and warm.scale_fit.minimum_tds_d == 1.0
    # the Inputs page offers the minimums and the imported feed
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "biopoint_harness.py"), default_timeout=300)
    at.session_state["bp_page_mod"] = "page_01_inputs"
    at.run()
    assert not at.exception, [str(e.value)[:200] for e in at.exception]
    labels = [n.label for n in at.number_input]
    assert "Imported or co-digestion feed (t dry solids/d)" in labels
    for want, default in (("Anaerobic digestion (t dry solids/d)", 2.0), ("HTC (t dry solids/d)", 5.0),
                          ("Gasification (t dry solids/d)", 30.0), ("Incineration (t dry solids/d)", 50.0)):
        assert next(n for n in at.number_input if n.label == want).value == default, want


# ── RT-06 ────────────────────────────────────────────────────────────────────

@costs_off
def test_rt06_disinfection_credits_on_their_validation_basis():
    from apps.prw_app.engine import constants as k
    from apps.prw_app.engine.reasoning import EffluentInputs, run_reasoning_engine
    from apps.prw_app.pages.page_07_report import _build_report
    assert k.BARRIER_CREDITS["Cl₂ disinfection"][0] == 0.0          # no chlorine credit for Cryptosporidium
    assert k.BARRIER_CREDITS["UV (40 mJ/cm²)"] == (3.0, 4.0, 0.5)    # virus credit is set by adenovirus
    assert k.LRV_REQUIRED["C"]["protozoa"] == 3.0                   # the target was not lowered to fit the train
    r = run_reasoning_engine(EffluentInputs(effluent_type="bnr", product_flow_mld=5.0, peak_factor=1.2, nh3=1.0,
                                            no3=8.0, tss_med=10.0, tss_p95=20.0, tss_p99=30.0))
    c = r.classes["C"]
    by = {b["barrier"]: b for b in c.lrv_barriers}
    assert by["Cl₂ disinfection"]["protozoa"] == 0.0 and by["UV (40 mJ/cm²)"]["virus"] == 0.5
    # coagulation 1.0 + UV 3.0 + chlorine 0.0 - event penalty 0.5
    assert c.lrv_achieved["protozoa"] == 3.5 and c.lrv_achieved["virus"] == 5.0 and c.feasible
    for cls, cr in r.classes.items():
        assert cr.feasible and all(v >= 0 for v in cr.lrv_margin.values()), (cls, cr.lrv_margin)
        assert sum(b["protozoa"] for b in cr.lrv_barriers if "Cl" in b["barrier"]) == 0.0
    text = _build_report(r)
    assert "3.5" in text and "UV (40 mJ/cm²)" in text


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
