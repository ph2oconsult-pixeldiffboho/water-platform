# Water Utility Planning Platform

Capital planning decision support platform for water utilities and consultants.
Produces concept-level options studies aligned with how utilities make investment decisions.

## What it does

Given wastewater treatment options and site conditions, the platform:

1. **Calculates** engineering performance — energy, sludge, effluent quality, carbon
2. **Costs** each option — CAPEX, OPEX, lifecycle cost, $/kL treated
3. **Ranks** options using a strict compliance → cost → risk hierarchy
4. **Identifies** non-viable options with engineering reasons
5. **Generates** alternative pathways (e.g. BNR + thermal management instead of MABR)
6. **Frames** the decision for executives: two options, what you get, what you accept
7. **Produces** a full options study report in Word format

## The four products

The platform home page (`apps/main_app.py`) launches four domain applications
that share the engines in `core/`:

| Product | Domain | App folder | What it covers |
|---------|--------|-----------|----------------|
| **WaterPoint** | Wastewater treatment | `apps/wastewater_app` | BNR, MBR, AGS, MABR, IFAS options studies; decision engine; input validation (IV-01..IV-27); Design Envelope; Scope 1 N2O (Whitepaper Rev 14); Technology Selection Rationale |
| **AquaPoint** | Drinking water treatment | `apps/drinking_water_app` | Source-water reasoning engine, treatment philosophy, PFD, softening, Design Envelope, Filter Performance Comparator (algae-clogging model) |
| **PurePoint** | Purified recycled water | `apps/prw_app` | Effluent classifier, class C / A / A+ / PRW treatment trains, LRV barrier credits, chemical matrix, CCPs, failure modes |
| **BioPoint** | Biosolids and sludge | `apps/biosolids_app` | Digestion (MAD, THP, separate digestion), drying, pyrolysis and thermal pathways, carbon / nitrogen strategy, PFAS triggers, foaming risk, mass-energy balance |

The sections below on the decision engine and benchmarks describe WaterPoint,
the original and most heavily tested module.

---

## Quick Start

```bash
pip install -r requirements.txt
streamlit run apps/main_app.py             # platform home, all four products
streamlit run apps/wastewater_app/app.py   # WaterPoint only

python3 run_tests.py           # full test suite
python3 run_tests.py --fast    # skip benchmarks
python3 run_tests.py --benchmark  # benchmark suite only
```

---

## Platform Structure

```
water_platform/
├── core/                       # Domain-agnostic shared engines
│   ├── costing/                # CostingEngine: CAPEX, OPEX, LCC, $/kL
│   ├── carbon/                 # CarbonEngine: Scope 1/2/3, N2O, avoided
│   ├── risk/                   # RiskEngine: 5x5 matrix, category scores
│   ├── validation/             # ValidationEngine: hook system
│   ├── reporting/              # ReportEngine: structured report objects
│   ├── assumptions/            # AssumptionsManager: YAML defaults per domain
│   └── project/                # ProjectModel, ScenarioManager
│
├── domains/wastewater/         # Wastewater engineering science
│   ├── technologies/           # BNR, MBR, AGS, MABR+BNR, IFAS/MBBR, ...
│   ├── domain_interface.py     # Orchestrates run_scenario()
│   ├── decision_engine.py      # Capital planning decision logic
│   ├── technology_fit.py       # Green/amber/red fit ratings
│   └── risk_items.py           # Scenario-sensitive risk items
│
├── core/characteriser/         # Design Envelope engine (shared by WaterPoint + AquaPoint)
│
├── apps/
│   ├── main_app.py             # Platform home: launches the four products
│   ├── wastewater_app/         # WaterPoint: decision layers + pages 00-15
│   ├── drinking_water_app/     # AquaPoint: engine/, filter_comparator/, pages
│   ├── prw_app/                # PurePoint: engine/reasoning/, pages 01-08
│   └── biosolids_app/          # BioPoint: engine/, pages 00-13, own tests/
│
├── tests/
│   ├── benchmark/              # 8-scenario regression suite (282 checks)
│   ├── core/                   # Engine unit tests + characteriser suite
│   ├── domains/wastewater/     # Engineering + decision engine tests
│   ├── integration/            # Full pipeline integration
│   ├── test_*_dil.py           # Decision Intelligence Layer suites per product
│   ├── test_purepoint_engine.py
│   └── test_release_readiness.py
│
└── docs/benchmark_scenarios.md
```

---

## Decision Engine

`domains/wastewater/decision_engine.py`

### Selection hierarchy (strictly enforced)

```
1. COMPLIANCE   mandatory — non-compliant options excluded first
2. COST         lowest LCC among compliant options wins
3. RISK         tiebreaker only — never overrides cost
```

If only one option is compliant, it is recommended regardless of cost or risk.
Compliance is non-negotiable.

### Key outputs

| Field | Description |
|-------|-------------|
| `selection_basis` | Why chosen: "Sole compliant" / "Lowest LCC" / "All fail — reference only" |
| `non_viable` | Options that fail compliance with reasons |
| `regulatory_note` | Explains why low regulatory confidence does not block recommendation |
| `alternative_pathways` | Engineered interventions to make non-viable options viable |
| `client_framing` | Two-option executive framing: what you get / risks you accept |
| `confidence` | High / Moderate / Low with drivers and caveats |
| `profiles` | Delivery model, constructability, staging, ops complexity, failure modes, regulatory |

### Example: S2 Cold Climate Nitrification (10C, NH4 < 1 mg/L)

```
Recommended: MABR + BNR  (only option meeting every target as modelled)
Non-viable: BNR (NH4=1.4 > target 1.0, TN=12.0), AGS (NH4=4.0), IFAS (TN=14.4)

Alternative pathway: BNR + extended SRT (15-20 d) + thermal management (>=15C) + supplemental carbon
  BNR as modelled: LCC $1,202k/yr, CAPEX $7.9M   vs   MABR: LCC $1,838k/yr, CAPEX $12.9M
  CAPEX increment for the pathway: about +$1M
  Procurement: D&C viable

Recommendation confidence: Moderate
  Caveat: Alternative pathway available and cheaper — evaluate before committing to MABR
```

BNR effluent ammonia follows nitrifier kinetics at its aerobic sludge age. A 12-day sludge age
still nitrifies to about 1 mg/L at 12C; at 10C it holds about 1.4 mg/L, so a 1 mg/L limit fails.

---

## Test Suite

`python3 run_tests.py --fast` runs 22 test files (24 with benchmarks).

| File | Tests | Covers |
|------|-------|--------|
| `test_costing_engine.py` | 12 | CAPEX/OPEX/LCC |
| `test_carbon_engine.py` | 7 | Scope 1/2/3 |
| `test_engineering_calculations.py` | 30 | O2 demand, SRT, sludge |
| `test_bnr_mbr.py` | 16 | BNR + MBR technology |
| `test_integrated_mbr.py` | 10 | Integrated MBR option on the MBR Designer municipal basis |
| `test_costs_off.py` | 9 | Costs switched off (default): non-cost ranking, BoQ in report and pages, no currency in outputs |
| `test_filter_solids_forward.py` | 16 | AquaPoint Filter Comparator: forward run length from the solids capture model; agrees with the standalone model version 3.1 on its generic dual media case; headloss exponent on the whole Kozeny ratio; floc compactness and capture multiplier; no plant calibration held |
| `test_pointmix.py` | 9 | AquaPoint PointMix: hydraulic and mixing toolkit page, 19 modules |
| `test_ui_navigation.py` | 6 | Suite launcher: every WaterPoint page routed, sidebar not forced closed, page modules compile |
| `test_aquapoint_costs_off.py` | 9 | AquaPoint with costs off: non-cost MCA and archetype scoring, unpriced quantities, no currency on pages or report |
| `test_aquapoint_boq.py` | 15 | AquaPoint bill of quantities: unit sizing from design rates (hand-checked), electrical from the motor list, civil totals, exports |
| `test_biopoint_costs_off.py` | 10 | BioPoint with costs off: non-cost pathway and configuration ranking, unpriced quantities, no currency on pages, no cost content in PDF reports |
| `test_road_test_findings.py` | 10 | The ten issues found by the four-module road test stay fixed: WaterPoint ranking, decision and report agree and MABR clarifiers use the BNR basis; AquaPoint prefers its top-scoring archetype and its MCA separates trains; BioPoint ranking depends on scale and gasification leaves ash; the PurePoint Class C train meets Class C |
| `test_red_team_review.py` | 8 | The exported PDF and workbook are read back and carry the recommended plant (four-reactor AGS: tankage, decanters, civil quantities); one SBR fill ratio criterion everywhere; every weight profile applies the same compliance and feasibility gates; decision scores to one decimal; a below-scale BioPoint pathway is never unconditionally preferred and the minimums are editable; no chlorine protozoa credit and UV virus credit on its validation basis |
| `test_primary_clarifier_decision.py` | 8 | For BNR and MABR the engine sizes the option with and without primary clarifiers and includes them only where digestion is on site, the plant is large enough, no extra carbon is needed, effluent is not affected and net energy falls; the user can overrule it; no energy credit without digestion; the primary clarifier follows the input peak factor |
| `test_aquapoint_capacity_hbt.py` | 15 | The train analysis checks whether the filters can deliver the flow on the raw water given, flags a train that cannot and scales its score; PACl is a coagulant; the ADWG source water category sets the required log reductions; filtration, chlorine and UV are credited on the ADWG health-based targets basis The filtration credit is conditional on filtered water at 0.2 NTU, with the reduced credit shown; manganese is checked against the health (0.1 mg/L) and aesthetic (0.05 mg/L) guidelines and an oxidation step is called for; taste and odour is a contingency where cyanobacteria are confirmed. Treated manganese is placed on a target ladder (100, 50, 20, 10 and 0.4 µg/L) against a chosen target. With chlorine ahead of the filters, oxide-coated media holds a manganese floor whatever the raw load, upset by low chlorine, pH or contact time; particulate manganese goes with the turbidity where the dissolved share is given. No process unit is given more than 4 log. |
| `test_aquapoint_basis.py` | 7 | The values register in `docs/` is the one the engine produces; the worked example in the basis of calculation is current and its hand calculations agree with the engine; every file and function the basis names exists; the manual shows both documents; no plant or client names. |
| `test_aquapoint_clarifier_options.py` | 9 | Densadeg and Actiflo are separate options in the reasoning and the train, each with its own bill of quantities; inside 200,000 algal cells/mL they score level with DAF on algae and the highest scorer of the three is preferred, above it only DAF remains; the DAF building is measured and counts against DAF on footprint DAFF is a fourth option: DAF's flotation in one structure that is clarifier and filter, sized by the filter rate, housed and coupled, with its own bill of quantities, log reduction credit and capacity check; above 200,000 cells/mL DAF and DAFF remain. |
| `test_biopoint_names_hidden.py` | 5 | No text BioPoint displays names the non-public plant, its owner, the consultant or the vendor memo's document number, on its pages or in the generated report; the project basis stays in the code with its figures unchanged; public sources stay named. |
| `test_biopoint_no_prices.py` | 11 | BioPoint decisions rest on quantities only: rankings, statuses, classifications, recommendations and narratives are unchanged when every price input changes; disposal route security replaces the disposal price |
| `test_biopoint_boq.py` | 15 | BioPoint bill of quantities: pathways (dryer, thermal, HTC, digester sizing), sidestream treatment sizing, digestion configurations with electrical and civil, Tier 1 report section |
| `test_purepoint_boq.py` | 10 | PurePoint bill of quantities per reuse class: membrane, ozone, carbon and storage sizing on a reuse basis (hand-checked) |
| `test_boq_standard.py` | 8 | One bill of quantities standard across WaterPoint, AquaPoint, BioPoint and PurePoint: sections, references, exports, stated basis, no currency |
| `test_cost_wording.py` | 8 | Cost wording removed from displayed advisory text when costs are off |
| `test_boq.py` | 15 | Bill of quantities output (`core/boq`): unpriced quantities for an estimator |
| `test_scope1_methodology.py` | 17 | Scope 1 N2O, Whitepaper Rev 14 |
| `test_decision_engine.py` | 81 | Hierarchy, fields, two-pathway, consistency |
| `test_wastewater_full_run.py` | 8 | Full pipeline |
| `test_qa_engine.py` | 30 | QA rules: model, input, cost, sludge, energy, report |
| `test_benchmark_scenarios.py` | 57 | Legacy benchmark scenarios (skipped in `--fast`) |
| `run_benchmarks.py` | 282 | 8 scenarios x 17 metrics + 8 decision-tension checks (skipped in `--fast`) |
| `test_decision_intelligence.py` | 5 | WaterPoint Decision Intelligence Layer |
| `test_biosolids_dil.py` | 4 | BioPoint Decision Intelligence Layer |
| `test_aquapoint_dil.py` | 5 | AquaPoint Decision Intelligence Layer |
| `apps/biosolids_app/tests/test_mad.py` | 93 | BioPoint anaerobic digestion engine |
| `apps/biosolids_app/tests/test_carbon_ghg.py` | 136 | BioPoint carbon / GHG engine |
| `test_purepoint_engine.py` | 15 | PurePoint classifier, LRV, warnings, CCPs |
| `test_mabr_decision_layer.py` | 6 | MABR decision layer |
| `test_mabr_stress_scaling.py` | 8 | MABR stress engine: load-based membrane utilisation |
| `test_mabr_clarifier_loading.py` | 20 | MABR stress engine: clarifier SOR and solids loading, SVI-based flux limit, inDENSE screening |
| `test_nitrification_srt.py` | 9 | Nitrification sludge-age check: kinetics, BNR / MABR models, stress engines |
| `test_breakpoint_calibration.py` | 8 | Shared clarifier check, clarifier-limited sludge age, kinetics range, denitrification balance, carbon for the shortfall |
| `test_intensification_factors.py` | 6 | InDENSE 1.3x / IFAS 1.5x |
| `test_release_readiness.py` | 60 | Release gate |
| `run_characteriser_tests.py` | 151 | Design Envelope engine (Phase 5) |

### Benchmark scenarios

| ID | Scenario | Key constraint |
|----|----------|----------------|
| S1 | Medium municipal BNR baseline | Reference — all compliant |
| S2 | Cold climate nitrification (10C, NH4<1) | Only MABR meets NH4<1; BNR needs longer SRT or heat |
| S3 | Tight ammonia compliance (NH4<1) | All achievable at 18C |
| S4 | Capacity expansion, footprint constrained | AGS footprint 32% less |
| S5 | Carbon-limited denitrification (COD/TKN=5.3) | All fail TN without carbon |
| S6 | High electricity ($0.22/kWh) | AGS wins LCC |
| S7 | High sludge disposal ($450/t DS) | Sludge = 33% of BNR OPEX |
| S8 | Reuse-ready polishing | MBR TSS<1 essential for RO |

---

## Engineering References

Metcalf & Eddy 5th Ed | WEF Cost Estimating Manual 2018 | de Kreuk 2007 |
GE/Ovivo 2017 | IWA 2022 | IPCC 2019 Tier 1 | AU Water Association benchmarks

All costs AUD 2024. CAPEX ±40% concept estimate.
Not for procurement, funding approval, or regulatory submission.

---

## Version History

| Version | Notes |
|---------|-------|
| 1.0 | Initial — shared core + wastewater domain |
| 1.1 | Engineering remediation (O2, sludge, cold T, N2O) |
| 1.2 | Benchmark pack, technology fit, sensitivity, report |
| 1.3 | Stabilisation sprint (costing, schema, datetime) |
| 1.4 | Benchmark regression framework (282 checks, decision-tension) |
| 1.5 | Decision engine (delivery, constructability, staging, failure modes) |
| 1.6 | Decision integrity (compliance hierarchy, alternative pathways, client framing) |
