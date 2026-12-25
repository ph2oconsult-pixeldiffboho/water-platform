#!/usr/bin/env python3
"""
run_tests.py — Full platform test suite runner (no pytest required).

Usage:
    python3 run_tests.py              # all tests
    python3 run_tests.py --fast       # smoke tests only (skips benchmarks)
    python3 run_tests.py --benchmark  # benchmark suite only

Exit code 0 = all pass, 1 = any failure.
"""
import sys, subprocess, argparse
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

def _run_file(path):
    r = subprocess.run(
        [sys.executable, str(path)],
        capture_output=True, text=True, cwd=str(ROOT)
    )
    lines = [l.strip() for l in (r.stdout + r.stderr).splitlines() if l.strip()]
    summary = next(
        (l for l in reversed(lines) if any(x in l for x in
            ["passed", "PASS", "FAIL", "failed", "Error"])),
        lines[-1] if lines else "(no output)"
    )
    return r.returncode == 0, summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fast",      action="store_true", help="Skip benchmarks")
    parser.add_argument("--benchmark", action="store_true", help="Benchmark suite only")
    args = parser.parse_args()

    print()
    print("=" * 70)
    print("  WATER UTILITY PLANNING PLATFORM — FULL TEST SUITE")
    print("=" * 70)

    # (path, label, skip_when_fast)
    test_files = [
        (ROOT / "tests/core/test_costing_engine.py",
         "Costing engine (12 tests)", False),
        (ROOT / "tests/core/test_carbon_engine.py",
         "Carbon engine (7 tests)", False),
        (ROOT / "tests/domains/wastewater/test_engineering_calculations.py",
         "Engineering calculations (30 tests)", False),
        (ROOT / "tests/domains/wastewater/test_bnr_mbr.py",
         "BNR + MBR technology (16 tests)", False),
        (ROOT / "tests/test_integrated_mbr.py",
         "Integrated MBR option, Designer municipal basis (10 tests)", False),
        (ROOT / "tests/test_costs_off.py",
         "Costs switched off: non-cost ranking, BoQ in report and pages, no currency (9 tests)", False),
        (ROOT / "tests/test_filter_solids_forward.py",
         "AquaPoint Filter Comparator: forward run length from the solids capture model, aligned with version 3.1 (16 tests)", False),
        (ROOT / "tests/test_pointmix.py",
         "AquaPoint PointMix: hydraulic and mixing toolkit page (9 tests)", False),
        (ROOT / "tests/test_ui_navigation.py",
         "Suite launcher: every WaterPoint page routed, sidebar not forced closed (6 tests)", False),
        (ROOT / "tests/test_aquapoint_costs_off.py",
         "AquaPoint costs off: non-cost scoring, quantities, no currency on pages (9 tests)", False),
        (ROOT / "tests/test_aquapoint_boq.py",
         "AquaPoint bill of quantities: unit sizing, residuals units from the selected system, electrical, civil, filter gallery and controls, allowances for work not measured, sections by wall height or as entered, carbon contact time, ozone ahead of biological carbon, exports (20 tests)", False),
        (ROOT / "tests/test_biopoint_costs_off.py",
         "BioPoint costs off: non-cost ranking, quantities, no currency on pages or in reports (10 tests)", False),
        (ROOT / "tests/test_road_test_findings.py",
         "Road test findings: one answer per module, consistent sizing basis, scale, ash, Class C (10 tests)", False),
        (ROOT / "tests/test_red_team_review.py",
         "Red team review: recommended plant in the exported PDF and workbook, one hydraulic criterion, gated profiles, scale, credits (8 tests)", False),
        (ROOT / "tests/test_primary_clarifier_decision.py",
         "WaterPoint decides on primary clarifiers: five conditions, user overrule, no credit without digestion (8 tests)", False),
        (ROOT / "tests/test_aquapoint_capacity_hbt.py",
         "AquaPoint: filter capacity check, PACl, ADWG source categories and process credits, credit and manganese conditions, manganese target ladder and coated media (15 tests)", False),
        (ROOT / "tests/test_aquapoint_residuals_balance.py",
         "AquaPoint residuals: system selected to match the main process, separate wash water and sludge, one return capped at 10%, direct dewatering above 2%, centrifuges, zero discharge sizing (10 tests)", False),
        (ROOT / "tests/test_aquapoint_basis.py",
         "AquaPoint basis of calculation: values register and worked example generated from the engine; no plant names (7 tests)", False),
        (ROOT / "tests/test_aquapoint_clarifier_options.py",
         "AquaPoint clarifiers: Densadeg and Actiflo separate, level with DAF on algae to 200,000 cells/mL, DAF building, DAFF as a fourth option (9 tests)", False),
        (ROOT / "tests/test_biopoint_names_hidden.py",
         "BioPoint shows no non-public plant, client or document name on screens or in reports (5 tests)", False),
        (ROOT / "tests/test_biopoint_no_prices.py",
         "BioPoint decisions rest on quantities only: no result depends on a price input (11 tests)", False),
        (ROOT / "tests/test_biopoint_boq.py",
         "BioPoint bill of quantities: pathways, digestion configurations, sidestream sizing, Tier 1 report (15 tests)", False),
        (ROOT / "tests/test_purepoint_boq.py",
         "PurePoint bill of quantities per reuse class: train sizing on a reuse basis (10 tests)", False),
        (ROOT / "tests/test_boq_standard.py",
         "One BoQ standard across the suite: sections, exports, basis, no currency (8 tests)", False),
        (ROOT / "tests/test_cost_wording.py",
         "Cost wording removed from displayed advisory text (8 tests)", False),
        (ROOT / "tests/test_boq.py",
         "Bill of quantities output: unpriced process, mechanical, electrical, civil and operating quantities (15 tests)", False),
        (ROOT / "tests/domains/wastewater/test_scope1_methodology.py",
         "Scope 1 N₂O methodology fixes — Whitepaper Rev 14 (17 checks)", False),
        (ROOT / "tests/domains/wastewater/test_decision_engine.py",
         "Decision engine — hierarchy, fields, two-pathway, consistency (81 tests)", False),
        (ROOT / "tests/integration/test_wastewater_full_run.py",
         "Full pipeline integration (8 tests)", False),
        (ROOT / "tests/core/test_qa_engine.py",
         "QA engine — model, input, cost, sludge, energy, report (30 tests)", False),
        (ROOT / "tests/domains/wastewater/test_benchmark_scenarios.py",
         "Legacy benchmark scenarios (57 checks)", True),
        (ROOT / "tests/benchmark/run_benchmarks.py",
         "Benchmark regression suite (282 checks)", True),
        (ROOT / "tests/test_decision_intelligence.py",
         "Decision Intelligence Layer (5 tests)", False),
        (ROOT / "tests/test_biosolids_dil.py",
         "BioPoint Decision Intelligence Layer (4 tests)", False),
        (ROOT / "tests/test_aquapoint_dil.py",
         "AquaPoint Decision Intelligence Layer (5 tests)", False),
        (ROOT / "apps/biosolids_app/tests/test_mad.py",
         "BioPoint anaerobic digestion (MAD) engine (93 checks)", False),
        (ROOT / "apps/biosolids_app/tests/test_carbon_ghg.py",
         "BioPoint carbon / GHG engine (136 checks)", False),
        (ROOT / "tests/test_purepoint_engine.py",
         "PurePoint reasoning engine (17 tests)", False),
        (ROOT / "tests/test_solids_feed_follows_plant.py",
         "WaterPoint digestion and thermal feed follows the plant (4 tests)", False),
        (ROOT / "tests/test_mabr_decision_layer.py",
         "MABR Decision Layer (6 tests)", False),
        (ROOT / "tests/test_mabr_stress_scaling.py",
         "MABR stress engine — load-based membrane utilisation (8 tests)", False),
        (ROOT / "tests/test_mabr_clarifier_loading.py",
         "MABR stress engine — clarifier loading, SVI flux limit, inDENSE (20 tests)", False),
        (ROOT / "tests/test_nitrification_srt.py",
         "Nitrification sludge-age check (9 tests)", False),
        (ROOT / "tests/test_breakpoint_calibration.py",
         "Clarifier, sludge-age link, kinetics range, denitrification balance (8 tests)", False),
        (ROOT / "tests/test_intensification_factors.py",
         "Intensification factors — InDENSE 1.3× / IFAS 1.5× (6 tests)", False),
        (ROOT / "tests/test_release_readiness.py",
         "Release readiness gate (60 checks)", False),
        (ROOT / "tests/core/characteriser/run_characteriser_tests.py",
         "Design envelope engine — Phase 5 (151 tests)", False),
    ]

    if args.benchmark:
        test_files = [(ROOT / "tests/benchmark/run_benchmarks.py",
                       "Benchmark regression suite (282 checks)", False)]
    elif args.fast:
        print("  ⚡ Fast mode — skipping benchmark suite\n")

    passed_count = failed_count = 0
    failures = []

    for path, label, skip_in_fast in test_files:
        if args.fast and skip_in_fast and not args.benchmark:
            print(f"  ⏭️  {label:<58} [skipped]")
            continue
        if not path.exists():
            print(f"  ⚠️  {label:<58} [not found]")
            continue
        ok, summary = _run_file(path)
        print(f"  {'✅' if ok else '❌'} {label:<58} {summary[:30]}")
        if ok: passed_count += 1
        else:
            failed_count += 1
            failures.append((label, summary))

    print()
    print("=" * 70)
    total = passed_count + failed_count
    print(f"  {passed_count}/{total} test files passed  ({failed_count} failed)")
    if failures:
        print("\n  FAILURES:")
        for label, summary in failures:
            print(f"    ❌ {label}\n       {summary[:80]}")
    else:
        print("  ✅ ALL TESTS PASSED")
        if not args.fast:
            print("  Platform is release-ready.")
            print("  Run: streamlit run apps/main_app.py")
    print("=" * 70 + "\n")
    return 0 if failed_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
