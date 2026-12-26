# AquaPoint values register

Generated from the engine by `apps/drinking_water_app/engine/basis_register.py`. Do not edit by hand:
run `python -m apps.drinking_water_app.engine.basis_register --write`. A test fails if this file and the
engine disagree.

480 values in 9 groups. The basis of calculation document explains how they are used.

Source column: **guideline** is a published guideline, named; **stoichiometry** follows from the chemistry;
**standard** is a standard water works value, not specific to any plant; **planning value** is an engineering
judgement with no cited source; **score** is a judgement score; **weight** is a choice of how scores combine.

| Source | Values |
|---|---|
| guideline | 27 |
| planning value | 216 |
| score | 89 |
| standard | 132 |
| stoichiometry | 3 |
| weight | 13 |

## Health-based targets

Code: `engine/reasoning/lrv.py`

| Item | Value | Unit or scale | Source |
|---|---|---|---|
| Required log reduction, Category 1: fully protected | protozoa 0, virus 0, bacteria 4 | log | guideline: ADWG Appendix 3, source water categories |
| Required log reduction, Category 2: moderate protection | protozoa 3, virus 4, bacteria 4 | log | guideline: ADWG Appendix 3, source water categories |
| Required log reduction, Category 3: poor protection | protozoa 4, virus 5, bacteria 5 | log | guideline: ADWG Appendix 3, source water categories |
| Required log reduction, Category 4: unprotected surface water | protozoa 5, virus 6, bacteria 6 | log | guideline: ADWG Appendix 3, source water categories |
| Credit, conventional filtration, individual online monitoring | protozoa 4, virus 2, bacteria 2 | log | guideline: process credits for ADWG health-based targets (NSW Health, assessing treatment performance) |
| Credit, conventional filtration, combined or grab monitoring | protozoa 2.5, virus 2, bacteria 2 | log | guideline: process credits for ADWG health-based targets (NSW Health, assessing treatment performance) |
| Credit, direct filtration, individual online monitoring | protozoa 3.5, virus 1, bacteria 1 | log | guideline: process credits for ADWG health-based targets (NSW Health, assessing treatment performance) |
| Credit, direct filtration, combined or grab monitoring | protozoa 2, virus 1, bacteria 1 | log | guideline: process credits for ADWG health-based targets (NSW Health, assessing treatment performance) |
| Credit, membrane filtration | protozoa 4, virus 0, bacteria 4 | log | guideline: process credits for ADWG health-based targets (NSW Health, assessing treatment performance) |
| Credit, chlorination | protozoa 0, virus 4, bacteria 4 | log | guideline: process credits for ADWG health-based targets (NSW Health, assessing treatment performance) |
| Credit, uv disinfection | protozoa 4, virus 0.5, bacteria 4 | log | guideline: process credits for ADWG health-based targets (NSW Health, assessing treatment performance); virus credit on the adenovirus basis of US EPA 40 CFR 141.720 |
| Filtered water turbidity target the filtration credit depends on | 0.2 | NTU | guideline: process credits for ADWG health-based targets (NSW Health, assessing treatment performance) |
| Filtered water turbidity critical limit | 0.5 | NTU | guideline: process credits for ADWG health-based targets (NSW Health, assessing treatment performance) |
| Most log reduction given to one process unit | 4 | log | guideline: process credits for ADWG health-based targets (NSW Health, assessing treatment performance) |

## Barrier credit ranges (no source category set)

Code: `engine/reasoning/lrv.py`

| Item | Value | Unit or scale | Source |
|---|---|---|---|
| Barrier credit range, coagulation flocculation | protozoa 0 to 0; virus 0 to 0; bacteria 0 to 0.5 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, sedimentation | protozoa 0.5 to 1.5; virus 0 to 0.5; bacteria 0.5 to 1 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, chemical softening | protozoa 1 to 2; virus 1 to 2.5; bacteria 1.5 to 3 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, actiflo carb | protozoa 3 to 4; virus 1 to 2; bacteria 1.5 to 2.5 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, densadeg | protozoa 1 to 2; virus 0 to 0.5; bacteria 0.5 to 1 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, actiflo | protozoa 1 to 2; virus 0 to 0.5; bacteria 0.5 to 1 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, daf | protozoa 1.5 to 2; virus 0.5 to 1; bacteria 1 to 1.5 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, daff | protozoa 3 to 4; virus 1 to 2; bacteria 1.5 to 3 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, lamella clarification | protozoa 0.5 to 1.5; virus 0 to 0.5; bacteria 0.5 to 1 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, ballasted clarification | protozoa 1 to 2; virus 0 to 0.5; bacteria 0.5 to 1 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, rapid gravity filtration | protozoa 1.5 to 2.5; virus 0.5 to 1; bacteria 0.5 to 1.5 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, slow sand filtration | protozoa 2 to 3.5; virus 1 to 2; bacteria 2 to 3 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, mf uf | protozoa 3 to 4; virus 0 to 2; bacteria 3 to 4 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, ro | protozoa 3.5 to 4; virus 3 to 4; bacteria 4 to 4 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, nf | protozoa 3 to 4; virus 1.5 to 3.5; bacteria 3 to 4 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, chlorination | protozoa 0 to 0; virus 2 to 3.5; bacteria 1.5 to 3 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, chloramination | protozoa 0 to 0; virus 0 to 1; bacteria 0 to 1 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, uv disinfection | protozoa 4 to 4; virus 0.5 to 1; bacteria 4 to 4 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, ozonation | protozoa 0 to 0.5; virus 2 to 3.5; bacteria 2 to 3.5 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, aop | protozoa 1 to 2.5; virus 0 to 0; bacteria 0 to 0 | log | planning value (used where no ADWG source category is set) |
| Barrier credit range, source protection | protozoa 0 to 1; virus 0 to 1; bacteria 0 to 1 | log | planning value (used where no ADWG source category is set) |

## Treated water guidelines and manganese

Code: `engine/constants.py`

| Item | Value | Unit or scale | Source |
|---|---|---|---|
| Treated water guideline, turbidity_ntu | 1 | NTU, aesthetic | guideline: ADWG |
| Treated water guideline, toc_mg_l | none | mg/L, operational | guideline: ADWG |
| Treated water guideline, tds_mg_l | 600 | mg/L, aesthetic | guideline: ADWG |
| Treated water guideline, hardness_mg_l | 200 | mg/L CaCO₃, aesthetic | guideline: ADWG |
| Treated water guideline, iron_mg_l | 0.3 | mg/L, aesthetic | guideline: ADWG |
| Treated water guideline, manganese_mg_l | 0.1 (aesthetic 0.05) | mg/L, health | guideline: ADWG |
| Treated water guideline, colour_hu | 15 | HU, aesthetic | guideline: ADWG |
| Treated water guideline, ph | 6.5 to 8.5 | -, health | guideline: ADWG |
| Treated water guideline, chlorine_mg_l | 5 | mg/L, health | guideline: ADWG |
| Treated water guideline, thm_ug_l | 250 | μg/L, health | guideline: ADWG |
| Treated water guideline, haa_ug_l | 100 | μg/L, health | guideline: ADWG |
| Manganese target: Health guideline (ADWG) | 100 | ug/L | guideline: ADWG manganese fact sheet (2025) |
| Manganese target: Aesthetic guideline at the customer's tap (ADWG) | 50 | ug/L | guideline: ADWG manganese fact sheet (2025) |
| Manganese target: Operational target at the plant | 20 | ug/L | planning value |
| Manganese target: Control of deposition and biofilm in the network | 10 | ug/L | planning value |
| Manganese target: Minimising discoloured water complaints | 0.4 | ug/L | planning value |
| Manganese target used where none is chosen | 50 | ug/L | planning value |
| Coated media: floor_ug_l | 1 |  | planning value |
| Coated media: min_free_chlorine_mg_l | 0.25 |  | planning value |
| Coated media: min_prefilter_ph | 6.9 |  | planning value |
| Coated media: min_ebct_min | 5.5 |  | planning value |
| Steps counted as manganese oxidation | kmno4_pre_oxidation, pre_filter_chlorination, greensand_filtration, ozonation, chemical_softening |  | planning value |
| Coagulation of colour: base_al_mg_l | 0.2 |  | planning value |
| Coagulation of colour: al_mg_l_per_hazen | 0.05 |  | planning value |
| Coagulation of colour: fe_per_al | 2.07 |  | planning value |
| Coagulation of colour: metal_fraction | alum 0.0909; pacl 0.529; ferric_chloride 0.344 |  | planning value |
| Coagulation of colour: turbidity_floor_from_ntu | 5 |  | planning value |
| Coagulation of colour: turbidity_floor_full_ntu | 20 |  | planning value |
| Coagulation of colour: residual_colour_hu | 2 |  | planning value |
| Coagulation of colour: residual_colour_per_hazen | 0.02 |  | planning value |
| Coagulation of colour: toc_removal_base | 0.3 |  | planning value |
| Coagulation of colour: toc_removal_per_hazen_per_mg | 0.05 |  | planning value |
| Coagulation of colour: toc_removal_max | 0.85 |  | planning value |

## Removal fractions (treated water prediction)

Code: `engine/calculations.py`

| Item | Value | Unit or scale | Source |
|---|---|---|---|
| Removal by screening: turbidity_ntu | 0.05 | fraction | planning value |
| Removal by screening: algal_cells_ml | 0.1 | fraction | planning value |
| Removal by coagulation_flocculation: turbidity_ntu | 0.6 | fraction | planning value |
| Removal by coagulation_flocculation: toc_mg_l | 0.25 | fraction | planning value |
| Removal by coagulation_flocculation: colour_hu | 0.5 | fraction | planning value |
| Removal by coagulation_flocculation: algal_cells_ml | 0.5 | fraction | planning value |
| Removal by daf: turbidity_ntu | 0.7 | fraction | planning value |
| Removal by daf: algal_cells_ml | 0.85 | fraction | planning value |
| Removal by daf: toc_mg_l | 0.2 | fraction | planning value |
| Removal by sedimentation: turbidity_ntu | 0.7 | fraction | planning value |
| Removal by sedimentation: algal_cells_ml | 0.5 | fraction | planning value |
| Removal by sedimentation: toc_mg_l | 0.15 | fraction | planning value |
| Removal by densadeg: turbidity_ntu | 0.9 | fraction | planning value |
| Removal by densadeg: algal_cells_ml | 0.85 | fraction | planning value |
| Removal by densadeg: toc_mg_l | 0.2 | fraction | planning value |
| Removal by actiflo: turbidity_ntu | 0.93 | fraction | planning value |
| Removal by actiflo: algal_cells_ml | 0.85 | fraction | planning value |
| Removal by actiflo: toc_mg_l | 0.2 | fraction | planning value |
| Removal by daff: turbidity_ntu | 0.97 | fraction | planning value |
| Removal by daff: algal_cells_ml | 0.985 | fraction | planning value |
| Removal by daff: toc_mg_l | 0.28 | fraction | planning value |
| Removal by daff: manganese_mg_l | 0.55 | fraction | planning value |
| Removal by rapid_gravity_filtration: turbidity_ntu | 0.9 | fraction | planning value |
| Removal by rapid_gravity_filtration: algal_cells_ml | 0.9 | fraction | planning value |
| Removal by rapid_gravity_filtration: toc_mg_l | 0.1 | fraction | planning value |
| Removal by rapid_gravity_filtration: manganese_mg_l | 0.55 | fraction | planning value |
| Removal by rapid_gravity_filtration: iron_mg_l | 0.8 | fraction | planning value |
| Removal by slow_sand_filtration: turbidity_ntu | 0.85 | fraction | planning value |
| Removal by slow_sand_filtration: algal_cells_ml | 0.95 | fraction | planning value |
| Removal by slow_sand_filtration: toc_mg_l | 0.3 | fraction | planning value |
| Removal by mf_uf: turbidity_ntu | 0.9995 | fraction | planning value |
| Removal by mf_uf: algal_cells_ml | 0.9995 | fraction | planning value |
| Removal by mf_uf: toc_mg_l | 0.05 | fraction | planning value |
| Removal by nf: turbidity_ntu | 0.9999 | fraction | planning value |
| Removal by nf: tds_mg_l | 0.7 | fraction | planning value |
| Removal by nf: hardness_mg_l | 0.8 | fraction | planning value |
| Removal by nf: toc_mg_l | 0.9 | fraction | planning value |
| Removal by nf: colour_hu | 0.95 | fraction | planning value |
| Removal by ro: turbidity_ntu | 0.9999 | fraction | planning value |
| Removal by ro: tds_mg_l | 0.97 | fraction | planning value |
| Removal by ro: hardness_mg_l | 0.97 | fraction | planning value |
| Removal by ro: toc_mg_l | 0.97 | fraction | planning value |
| Removal by ro: colour_hu | 0.99 | fraction | planning value |
| Removal by ozonation: toc_mg_l | 0.1 | fraction | planning value |
| Removal by ozonation: colour_hu | 0.4 | fraction | planning value |
| Removal by ozonation: algal_cells_ml | 0.3 | fraction | planning value |
| Removal by bac: toc_mg_l | 0.4 | fraction | planning value |
| Removal by bac: colour_hu | 0.3 | fraction | planning value |
| Removal by gac: toc_mg_l | 0.5 | fraction | planning value |
| Removal by gac: colour_hu | 0.5 | fraction | planning value |
| Removal by aop: toc_mg_l | 0.6 | fraction | planning value |
| Removal by aop: colour_hu | 0.6 | fraction | planning value |
| Removal by pre_filter_chlorination: manganese_mg_l | 0.65 | fraction | planning value |
| Removal by pre_filter_chlorination: iron_mg_l | 0.6 | fraction | planning value |
| Removal by actiflo_carb: turbidity_ntu | 0.93 | fraction | planning value |
| Removal by actiflo_carb: algal_cells_ml | 0.95 | fraction | planning value |
| Removal by actiflo_carb: toc_mg_l | 0.5 | fraction | planning value |
| Removal by actiflo_carb: colour_hu | 0.7 | fraction | planning value |
| Removal by actiflo_carb: iron_mg_l | 0.9 | fraction | planning value |
| Removal by actiflo_carb: manganese_mg_l | 0.7 | fraction | planning value |
| Removal by kmno4_pre_oxidation: manganese_mg_l | 0.88 | fraction | planning value |
| Removal by kmno4_pre_oxidation: iron_mg_l | 0.75 | fraction | planning value |
| Removal by kmno4_pre_oxidation: algal_cells_ml | 0.2 | fraction | planning value |
| Removal by polydadmac: turbidity_ntu | 0.1 | fraction | planning value |
| Removal by polydadmac: algal_cells_ml | 0.1 | fraction | planning value |
| Removal by polydadmac: colour_hu | 0.1 | fraction | planning value |
| Removal by greensand_filtration: manganese_mg_l | 0.92 | fraction | planning value |
| Removal by greensand_filtration: iron_mg_l | 0.9 | fraction | planning value |
| Removal by greensand_filtration: turbidity_ntu | 0.2 | fraction | planning value |
| Removal by chemical_softening: hardness_mg_l | 0.75 | fraction | planning value |
| Removal by chemical_softening: alkalinity_mg_l | 0.83 | fraction | planning value |
| Removal by chemical_softening: tds_mg_l | 0.2 | fraction | planning value |
| Removal by chemical_softening: iron_mg_l | 0.85 | fraction | planning value |
| Removal by chemical_softening: manganese_mg_l | 0.85 | fraction | planning value |
| Removal by chemical_softening: toc_mg_l | 0.15 | fraction | planning value |
| Iron removal by coagulation_flocculation | 0.7 | fraction | planning value |
| Iron removal by sedimentation | 0.5 | fraction | planning value |
| Iron removal by densadeg | 0.5 | fraction | planning value |
| Iron removal by actiflo | 0.5 | fraction | planning value |
| Iron removal by daff | 0.9 | fraction | planning value |
| Iron removal by rapid_gravity_filtration | 0.9 | fraction | planning value |
| Iron removal by mf_uf | 0.95 | fraction | planning value |
| Iron removal by ro | 0.99 | fraction | planning value |
| Algal cell count above which settling clarifiers are not used | 200,000 | cells/mL | planning value |

## Energy and chemical doses

Code: `engine/calculations.py, engine/constants.py`

| Item | Value | Unit or scale | Source |
|---|---|---|---|
| Specific energy, screening | 2 / 5 / 15 | kWh/ML low / typical / high | planning value |
| Specific energy, coagulation_flocculation | 5 / 10 / 25 | kWh/ML low / typical / high | planning value |
| Specific energy, daf | 30 / 55 / 90 | kWh/ML low / typical / high | planning value |
| Specific energy, sedimentation | 5 / 10 / 25 | kWh/ML low / typical / high | planning value |
| Specific energy, densadeg | 15 / 30 / 50 | kWh/ML low / typical / high | planning value |
| Specific energy, actiflo | 25 / 45 / 80 | kWh/ML low / typical / high | planning value |
| Specific energy, daff | 40 / 75 / 130 | kWh/ML low / typical / high | planning value |
| Specific energy, rapid_gravity_filtration | 10 / 20 / 40 | kWh/ML low / typical / high | planning value |
| Specific energy, slow_sand_filtration | 2 / 5 / 12 | kWh/ML low / typical / high | planning value |
| Specific energy, mf_uf | 40 / 70 / 120 | kWh/ML low / typical / high | planning value |
| Specific energy, nf | 150 / 300 / 500 | kWh/ML low / typical / high | planning value |
| Specific energy, ro | 800 / 1500 / 3000 | kWh/ML low / typical / high | planning value |
| Specific energy, ozonation | 20 / 40 / 80 | kWh/ML low / typical / high | planning value |
| Specific energy, bac | 5 / 10 / 25 | kWh/ML low / typical / high | planning value |
| Specific energy, gac | 5 / 10 / 20 | kWh/ML low / typical / high | planning value |
| Specific energy, aop | 30 / 70 / 150 | kWh/ML low / typical / high | planning value |
| Specific energy, chlorination | 2 / 5 / 10 | kWh/ML low / typical / high | planning value |
| Specific energy, chloramination | 2 / 5 / 10 | kWh/ML low / typical / high | planning value |
| Specific energy, uv_disinfection | 10 / 25 / 60 | kWh/ML low / typical / high | planning value |
| Specific energy, sludge_thickening | 5 / 15 / 40 | kWh/ML low / typical / high | planning value |
| Specific energy, actiflo_carb | 45 / 75 / 120 | kWh/ML low / typical / high | planning value |
| Specific energy, chemical_softening | 20 / 40 / 70 | kWh/ML low / typical / high | planning value |
| Specific energy, brine_management | 30 / 80 / 200 | kWh/ML low / typical / high | planning value |
| Dose, alum | 5 / 25 / 80 | mg/L low / typical / high | planning value |
| Dose, pacl | 1 / 5 / 15 | mg/L low / typical / high | planning value |
| Dose, ferric_chloride | 5 / 20 / 60 | mg/L low / typical / high | planning value |
| Dose, polymer | 0.1 / 0.5 / 2 | mg/L low / typical / high | planning value |
| Dose, lime | 50 / 150 / 400 | mg/L low / typical / high | planning value |
| Dose, soda_ash | 20 / 80 / 200 | mg/L low / typical / high | planning value |
| Dose, chlorine | 0.5 / 2 / 8 | mg/L low / typical / high | planning value |
| Dose, naocl | 0.5 / 2 / 8 | mg/L low / typical / high | planning value |
| Dose, ammonia | 0.2 / 0.5 / 1.5 | mg/L low / typical / high | planning value |
| Dose, caustic_soda | 1 / 5 / 20 | mg/L low / typical / high | planning value |
| Dose, co2 | 1 / 5 / 20 | mg/L low / typical / high | planning value |
| Dose, h2o2 | 1 / 5 / 15 | mg/L low / typical / high | planning value |
| Dose, antiscalant | 1 / 3 / 8 | mg/L low / typical / high | planning value |
| Dose, kmno4 | 0.5 / 1.5 / 4 | mg/L low / typical / high | planning value |
| Dose, polydadmac | 0.5 / 1.5 / 3 | mg/L low / typical / high | planning value |
| Dose, acid | 1 / 4 / 12 | mg/L low / typical / high | planning value |

## Solids production, filter capacity and residuals balance

Code: `engine/solids.py, engine/filter_capacity.py, engine/residuals_balance.py`

| Item | Value | Unit or scale | Source |
|---|---|---|---|
| Solids: solids_per_ntu | 1.3 |  | standard: water works sludge production formula |
| Solids: solids_per_hu | 0.2 |  | standard: water works sludge production formula |
| Solids: alum_factor | 0.44 |  | standard: water works sludge production formula |
| Solids: ferric_factor | 0.66 |  | standard: water works sludge production formula |
| Solids: pacl_factor | 1.53 |  | stoichiometry |
| Solids: polymer_factor | 1 |  | planning value |
| Solids: iron_factor | 1.91 |  | stoichiometry |
| Solids: manganese_factor | 1.58 |  | stoichiometry |
| Solids: algae_pg_per_cell | 100 |  | planning value |
| Filter capacity: clarifier_carryover | sedimentation 0.1; daf 0.08; daff 0.08; densadeg 0.08; actiflo 0.08; actiflo_carb 0.05; chemical_softening 0.1 |  | planning value |
| Filter capacity: wash_minutes_offline | 30 |  | planning value |
| Filter capacity: filters_per_wash_system | 12 |  | planning value |
| Filter capacity: available_head_m | 2 |  | planning value |
| Filter capacity: anthracite_mm | 1.1 |  | planning value |
| Filter capacity: sand_mm | 0.55 |  | planning value |
| Filter capacity: temp_c | 15 |  | planning value |
| Filter capacity: washwater_high_pct | 10 |  | planning value |
| Filter capacity: longest_run_h | 72 |  | planning value |
| Filter capacity: operating_mode | fixed_rate |  | planning value |
| Filter capacity: max_continuous_rate_m_h | 8 |  | planning value |
| Filter capacity: max_temporary_rate_m_h | 10 |  | planning value |
| Filter capacity: metal_fraction | alum 0.0909; ferric_chloride 0.344; pacl 0.529 |  | planning value |
| Filter capacity: direct_filtration_colour_range_hu | 7, 30 |  | planning value |
| Residuals balance: return_cap_share | 0.1 |  | planning value |
| Residuals balance: direct_dewatering_min_pct | 2 |  | planning value |
| Residuals balance: direct_to_sludge_tank | daf, densadeg |  | planning value |
| Residuals balance: clarifier_sludge_pct_by_type | sedimentation 0.5; daf 3; daff 0.5; densadeg 3; actiflo 0.1; actiflo_carb 0.1 |  | planning value |
| Residuals balance: clarifier_sludge_pct | 0.5 |  | planning value |
| Residuals balance: lamella_sludge_share | 0.05 |  | planning value |
| Residuals balance: lamella_capture | 0.9 |  | planning value |
| Residuals balance: thickener_capture | 0.95 |  | planning value |
| Residuals balance: thickened_solids_pct | 2 |  | planning value |
| Residuals balance: thickener_rise_m_h | 1 |  | planning value |
| Residuals balance: centrifuge_capture | 0.95 |  | planning value |
| Residuals balance: cake_solids_pct | 20 |  | planning value |
| Residuals balance: contained_tolerance | 0.005 |  | planning value |
| Residuals balance: longest_filter_run_h | 72 |  | planning value |

## Sizing rules for the bill of quantities

Code: `engine/boq.py (DWBasis)`

| Item | Value | Unit or scale | Source |
|---|---|---|---|
| Sizing: screen_drive_kw | 1.5 |  | standard sizing rule, editable |
| Sizing: rapid_mix_time_s | 30 |  | standard sizing rule, editable |
| Sizing: rapid_mix_g_per_s | 800 |  | standard sizing rule, editable |
| Sizing: floc_time_min | 20 |  | standard sizing rule, editable |
| Sizing: floc_g_per_s | 40 |  | standard sizing rule, editable |
| Sizing: floc_stages | 3 |  | standard sizing rule, editable |
| Sizing: floc_swd_m | 4 |  | standard sizing rule, editable |
| Sizing: sed_surface_loading_m_h | 1.5 |  | standard sizing rule, editable |
| Sizing: sed_swd_m | 4 |  | standard sizing rule, editable |
| Sizing: daf_loading_m_h | 10 |  | standard sizing rule, editable |
| Sizing: daf_recycle_fraction | 0.1 |  | standard sizing rule, editable |
| Sizing: daf_saturator_kpa | 500 |  | standard sizing rule, editable |
| Sizing: daf_swd_m | 3 |  | standard sizing rule, editable |
| Sizing: densadeg_rise_m_h | 25 |  | standard sizing rule, editable |
| Sizing: densadeg_detention_min | 15 |  | standard sizing rule, editable |
| Sizing: densadeg_swd_m | 6 |  | standard sizing rule, editable |
| Sizing: daf_building_area_factor | 1.4 |  | standard sizing rule, editable |
| Sizing: daf_building_eaves_m | 7 |  | standard sizing rule, editable |
| Sizing: daff_rate_m_h | 10 |  | standard sizing rule, editable |
| Sizing: daff_box_depth_m | 7.5 |  | standard sizing rule, editable |
| Sizing: actiflo_rise_m_h | 40 |  | standard sizing rule, editable |
| Sizing: actiflo_detention_min | 10 |  | standard sizing rule, editable |
| Sizing: actiflo_swd_m | 6 |  | standard sizing rule, editable |
| Sizing: softening_rise_m_h | 2.5 |  | standard sizing rule, editable |
| Sizing: rgf_rate_m_h | 8 |  | standard sizing rule, editable |
| Sizing: rgf_max_cell_m2 | 80 |  | standard sizing rule, editable |
| Sizing: rgf_min_filters | 4 |  | standard sizing rule, editable |
| Sizing: rgf_anthracite_m | 0.6 |  | standard sizing rule, editable |
| Sizing: rgf_sand_m | 0.3 |  | standard sizing rule, editable |
| Sizing: rgf_box_depth_m | 6 |  | standard sizing rule, editable |
| Sizing: rgf_gallery_area_factor | 1 |  | standard sizing rule, editable |
| Sizing: rgf_backwash_rate_m_h | 45 |  | standard sizing rule, editable |
| Sizing: rgf_combined_wash_rate_m_h | 6 |  | standard sizing rule, editable |
| Sizing: rgf_combined_wash_minutes | 4 |  | standard sizing rule, editable |
| Sizing: rgf_rinse_rate_m_h | 34 |  | standard sizing rule, editable |
| Sizing: rgf_rinse_minutes | 6.5 |  | standard sizing rule, editable |
| Sizing: rgf_backwash_head_m | 12 |  | standard sizing rule, editable |
| Sizing: rgf_air_scour_m_h | 55 |  | standard sizing rule, editable |
| Sizing: rgf_air_scour_kpa | 35 |  | standard sizing rule, editable |
| Sizing: rgf_run_hours | 48 |  | standard sizing rule, editable |
| Sizing: ssf_rate_m_h | 0.2 |  | standard sizing rule, editable |
| Sizing: ssf_sand_m | 1 |  | standard sizing rule, editable |
| Sizing: ssf_box_depth_m | 2.8 |  | standard sizing rule, editable |
| Sizing: greensand_rate_m_h | 12 |  | standard sizing rule, editable |
| Sizing: greensand_bed_m | 0.75 |  | standard sizing rule, editable |
| Sizing: greensand_max_vessel_dia_m | 3.5 |  | standard sizing rule, editable |
| Sizing: gac_ebct_min | 15 |  | standard sizing rule, editable |
| Sizing: bac_ebct_min | 15 |  | standard sizing rule, editable |
| Sizing: carbon_ebct_all_in_service | yes |  | standard sizing rule, editable |
| Sizing: carbon_loading_m_h | 10 |  | standard sizing rule, editable |
| Sizing: carbon_bulk_density_kg_m3 | 450 |  | standard sizing rule, editable |
| Sizing: carbon_box_freeboard_m | 2.5 |  | standard sizing rule, editable |
| Sizing: carbon_max_cell_m2 | 110 |  | standard sizing rule, editable |
| Sizing: carbon_contactor_type | auto |  | standard sizing rule, editable |
| Sizing: carbon_pressure_max_flow_ml_d | 20 |  | standard sizing rule, editable |
| Sizing: carbon_vessel_max_diameter_m | 4.5 |  | standard sizing rule, editable |
| Sizing: carbon_vessel_diameters_m | 1.5, 2, 2.5, 3, 3.5, 4, 4.5 |  | standard sizing rule, editable |
| Sizing: carbon_vessel_expansion | 0.3 |  | standard sizing rule, editable |
| Sizing: carbon_vessel_plinth_m | 0.4 |  | standard sizing rule, editable |
| Sizing: carbon_gallery_area_factor | 1 |  | standard sizing rule, editable |
| Sizing: baffle_wall_thickness_m | 0.2 |  | standard sizing rule, editable |
| Sizing: baffle_spacing_to_width | 0.75 |  | standard sizing rule, editable |
| Sizing: baffle_length_to_width | 0.85 |  | standard sizing rule, editable |
| Sizing: uf_flux_lmh | 60 |  | standard sizing rule, editable |
| Sizing: uf_recovery | 0.95 |  | standard sizing rule, editable |
| Sizing: uf_recovery_turbid | 0.87 |  | standard sizing rule, editable |
| Sizing: uf_turbidity_low_ntu | 10 |  | standard sizing rule, editable |
| Sizing: uf_turbidity_high_ntu | 50 |  | standard sizing rule, editable |
| Sizing: uf_feed_head_m | 25 |  | standard sizing rule, editable |
| Sizing: uf_max_train_m2 | 5000 |  | standard sizing rule, editable |
| Sizing: nf_flux_lmh | 25 |  | standard sizing rule, editable |
| Sizing: nf_recovery | 0.85 |  | standard sizing rule, editable |
| Sizing: nf_feed_bar | 8 |  | standard sizing rule, editable |
| Sizing: ro_flux_lmh | 20 |  | standard sizing rule, editable |
| Sizing: ro_recovery | 0.75 |  | standard sizing rule, editable |
| Sizing: membrane_standby_trains | 0 |  | standard sizing rule, editable |
| Sizing: ro_two_stage_above | 0.5 |  | standard sizing rule, editable |
| Sizing: ro_three_stage_above | 0.8 |  | standard sizing rule, editable |
| Sizing: ro_energy_recovery | no |  | standard sizing rule, editable |
| Sizing: ro_energy_recovery_efficiency | 0.6 |  | standard sizing rule, editable |
| Sizing: ro_stage_loss_bar | 1.5 |  | standard sizing rule, editable |
| Sizing: element_area_m2 | 37 |  | standard sizing rule, editable |
| Sizing: elements_per_vessel | 7 |  | standard sizing rule, editable |
| Sizing: max_vessels_per_train | 60 |  | standard sizing rule, editable |
| Sizing: ozone_dose_mg_l | 2.5 |  | standard sizing rule, editable |
| Sizing: ozone_per_mg_toc | 1 |  | standard sizing rule, editable |
| Sizing: ozone_dose_max_mg_l | 4 |  | standard sizing rule, editable |
| Sizing: bac_support_sand_m | 0.3 |  | standard sizing rule, editable |
| Sizing: ozone_contact_min | 10 |  | standard sizing rule, editable |
| Sizing: ozone_swd_m | 6 |  | standard sizing rule, editable |
| Sizing: ozone_kwh_per_kg | 10 |  | standard sizing rule, editable |
| Sizing: ozone_in_oxygen_wt | 0.1 |  | standard sizing rule, editable |
| Sizing: ozone_oxygen_source | lox |  | standard sizing rule, editable |
| Sizing: ozone_kwh_per_kg_air | 18 |  | standard sizing rule, editable |
| Sizing: ozone_in_air_wt | 0.025 |  | standard sizing rule, editable |
| Sizing: air_prep_kwh_per_kg_o3 | 6 |  | standard sizing rule, editable |
| Sizing: psa_kwh_per_kg_o2 | 1.2 |  | standard sizing rule, editable |
| Sizing: psa_oxygen_purity | 0.93 |  | standard sizing rule, editable |
| Sizing: chlorine_contact_min | 30 |  | standard sizing rule, editable |
| Sizing: chlorine_baffle_factor | 0.6 |  | standard sizing rule, editable |
| Sizing: chlorine_swd_m | 4 |  | standard sizing rule, editable |
| Sizing: uv_kwh_per_ml | 25 |  | standard sizing rule, editable |
| Sizing: aop_kwh_per_ml | 70 |  | standard sizing rule, editable |
| Sizing: chemical_storage_days | 30 |  | standard sizing rule, editable |
| Sizing: dosing_pump_kw | 0.37 |  | standard sizing rule, editable |
| Sizing: solids_per_ntu | 1.3 |  | standard sizing rule, editable |
| Sizing: alum_sludge_factor | 0.44 |  | standard sizing rule, editable |
| Sizing: ferric_sludge_factor | 0.66 |  | standard sizing rule, editable |
| Sizing: pacl_sludge_factor | 1.53 |  | standard sizing rule, editable |
| Sizing: solids_per_hu | 0.2 |  | standard sizing rule, editable |
| Sizing: iron_sludge_factor | 1.91 |  | standard sizing rule, editable |
| Sizing: manganese_sludge_factor | 1.58 |  | standard sizing rule, editable |
| Sizing: algae_pg_per_cell | 100 |  | standard sizing rule, editable |
| Sizing: lime_sludge_factor | 2.7 |  | standard sizing rule, editable |
| Sizing: soda_sludge_factor | 0.94 |  | standard sizing rule, editable |
| Sizing: thickener_solids_loading_kg_m2_d | 20 |  | standard sizing rule, editable |
| Sizing: washwater_tank_washes | 2 |  | standard sizing rule, editable |
| Sizing: washwater_lamella_rate_m_h | 5 |  | standard sizing rule, editable |
| Sizing: sludge_tank_hours | 72 |  | standard sizing rule, editable |
| Sizing: return_tank_minutes | 30 |  | standard sizing rule, editable |
| Sizing: reservoir_return_head_m | 20 |  | standard sizing rule, editable |
| Sizing: residuals_tank_depth_m | 4 |  | standard sizing rule, editable |
| Sizing: dewatering_hours_per_day | 12 |  | standard sizing rule, editable |
| Sizing: cake_ds_pct | 20 |  | standard sizing rule, editable |
| Sizing: softening_cake_ds_pct | 35 |  | standard sizing rule, editable |
| Sizing: pump_efficiency | 0.7 |  | standard sizing rule, editable |
| Sizing: blower_efficiency | 0.65 |  | standard sizing rule, editable |
| Sizing: motor_margin | 1.1 |  | standard sizing rule, editable |
| Structural sections: wall_thickness_per_m_height | 0.12 | m | planning value |
| Structural sections: wall_thickness_min_m | 0.3 | m | planning value |
| Structural sections: slab_thickness_per_m_height | 0.15 | m | planning value |
| Structural sections: slab_thickness_min_m | 0.4 | m | planning value |
| Structural sections: circular_floor_base_m | 0.3 | m | planning value |
| Structural sections: circular_floor_per_m_diameter | 0.045 | m | planning value |
| Allowance for work not measured: interconnecting pipework and channels | 11 | % of measured works | planning value |
| Allowance for work not measured: service ducting, connections and tie-ins, service diversions, surveys, landscaping and the electrical supply | 2 | % of measured works | planning value |
| Allowance for work not measured: contractor's preliminaries, design, overheads, profit and risk | 38 | % of measured works | planning value |
| Allowance for work not measured: movement from tender to outturn | 6 | % of measured works | planning value |
| Allowance for work not measured: owner's project management, operations input, commercial and overheads | 33 | % of measured works | planning value |
| Power factor correction | 0.4 | kVAr per kW of duty motor load | planning value |
| Uninterruptible power supply, control and instruments | 15 | kVA | planning value |

## Option scores (source water reasoning)

Code: `engine/reasoning/scorer.py, archetypes.py`

| Item | Value | Unit or scale | Source |
|---|---|---|---|
| Option A (Direct Filtration): variability robustness | 3 | 1 to 10 | score |
| Option B (Conventional Clarification + Filtration): variability robustness | 8 | 1 to 10 | score |
| Option C (Densadeg Clarification + Filtration): variability robustness | 7 | 1 to 10 | score |
| Option D (DAF-Led Treatment): variability robustness | 8 | 1 to 10 | score |
| Option E (Enhanced Coagulation + Biofiltration): variability robustness | 7 | 1 to 10 | score |
| Option F (Softening-Led Treatment): variability robustness | 6 | 1 to 10 | score |
| Option G (Oxidation + Biofiltration / Adsorption Train): variability robustness | 6 | 1 to 10 | score |
| Option H (Membrane Barrier System): variability robustness | 7 | 1 to 10 | score |
| Option I (Contaminant-Specific Treatment Train): variability robustness | 5 | 1 to 10 | score |
| Option J (Actiflo Clarification + Filtration): variability robustness | 7 | 1 to 10 | score |
| Option K (DAFF (Flotation over Filtration)): variability robustness | 8 | 1 to 10 | score |
| Option A (Direct Filtration): event response | 2 | 1 to 10 | score |
| Option B (Conventional Clarification + Filtration): event response | 7 | 1 to 10 | score |
| Option C (Densadeg Clarification + Filtration): event response | 7 | 1 to 10 | score |
| Option D (DAF-Led Treatment): event response | 8 | 1 to 10 | score |
| Option E (Enhanced Coagulation + Biofiltration): event response | 6 | 1 to 10 | score |
| Option F (Softening-Led Treatment): event response | 5 | 1 to 10 | score |
| Option G (Oxidation + Biofiltration / Adsorption Train): event response | 5 | 1 to 10 | score |
| Option H (Membrane Barrier System): event response | 6 | 1 to 10 | score |
| Option I (Contaminant-Specific Treatment Train): event response | 5 | 1 to 10 | score |
| Option J (Actiflo Clarification + Filtration): event response | 7 | 1 to 10 | score |
| Option K (DAFF (Flotation over Filtration)): event response | 8 | 1 to 10 | score |
| Option A (Direct Filtration): barrier redundancy | 3 | 1 to 10 | score |
| Option B (Conventional Clarification + Filtration): barrier redundancy | 7 | 1 to 10 | score |
| Option C (Densadeg Clarification + Filtration): barrier redundancy | 7 | 1 to 10 | score |
| Option D (DAF-Led Treatment): barrier redundancy | 8 | 1 to 10 | score |
| Option E (Enhanced Coagulation + Biofiltration): barrier redundancy | 7 | 1 to 10 | score |
| Option F (Softening-Led Treatment): barrier redundancy | 5 | 1 to 10 | score |
| Option G (Oxidation + Biofiltration / Adsorption Train): barrier redundancy | 8 | 1 to 10 | score |
| Option H (Membrane Barrier System): barrier redundancy | 9 | 1 to 10 | score |
| Option I (Contaminant-Specific Treatment Train): barrier redundancy | 5 | 1 to 10 | score |
| Option J (Actiflo Clarification + Filtration): barrier redundancy | 7 | 1 to 10 | score |
| Option K (DAFF (Flotation over Filtration)): barrier redundancy | 7 | 1 to 10 | score |
| Option A (Direct Filtration): capital (used only with costs on) | 9 | 1 to 10 | score |
| Option B (Conventional Clarification + Filtration): capital (used only with costs on) | 5 | 1 to 10 | score |
| Option C (Densadeg Clarification + Filtration): capital (used only with costs on) | 6 | 1 to 10 | score |
| Option D (DAF-Led Treatment): capital (used only with costs on) | 6 | 1 to 10 | score |
| Option E (Enhanced Coagulation + Biofiltration): capital (used only with costs on) | 5 | 1 to 10 | score |
| Option F (Softening-Led Treatment): capital (used only with costs on) | 4 | 1 to 10 | score |
| Option G (Oxidation + Biofiltration / Adsorption Train): capital (used only with costs on) | 5 | 1 to 10 | score |
| Option H (Membrane Barrier System): capital (used only with costs on) | 4 | 1 to 10 | score |
| Option I (Contaminant-Specific Treatment Train): capital (used only with costs on) | 6 | 1 to 10 | score |
| Option J (Actiflo Clarification + Filtration): capital (used only with costs on) | 6 | 1 to 10 | score |
| Option K (DAFF (Flotation over Filtration)): capital (used only with costs on) | 6 | 1 to 10 | score |
| Option A (Direct Filtration): expandability | 7 | 1 to 10 | score |
| Option B (Conventional Clarification + Filtration): expandability | 5 | 1 to 10 | score |
| Option C (Densadeg Clarification + Filtration): expandability | 8 | 1 to 10 | score |
| Option D (DAF-Led Treatment): expandability | 7 | 1 to 10 | score |
| Option E (Enhanced Coagulation + Biofiltration): expandability | 6 | 1 to 10 | score |
| Option F (Softening-Led Treatment): expandability | 4 | 1 to 10 | score |
| Option G (Oxidation + Biofiltration / Adsorption Train): expandability | 7 | 1 to 10 | score |
| Option H (Membrane Barrier System): expandability | 6 | 1 to 10 | score |
| Option I (Contaminant-Specific Treatment Train): expandability | 5 | 1 to 10 | score |
| Option J (Actiflo Clarification + Filtration): expandability | 8 | 1 to 10 | score |
| Option K (DAFF (Flotation over Filtration)): expandability | 7 | 1 to 10 | score |
| Option A (Direct Filtration): delivery risk | 9 | 1 to 10 | score |
| Option B (Conventional Clarification + Filtration): delivery risk | 9 | 1 to 10 | score |
| Option C (Densadeg Clarification + Filtration): delivery risk | 7 | 1 to 10 | score |
| Option D (DAF-Led Treatment): delivery risk | 8 | 1 to 10 | score |
| Option E (Enhanced Coagulation + Biofiltration): delivery risk | 8 | 1 to 10 | score |
| Option F (Softening-Led Treatment): delivery risk | 7 | 1 to 10 | score |
| Option G (Oxidation + Biofiltration / Adsorption Train): delivery risk | 6 | 1 to 10 | score |
| Option H (Membrane Barrier System): delivery risk | 6 | 1 to 10 | score |
| Option I (Contaminant-Specific Treatment Train): delivery risk | 6 | 1 to 10 | score |
| Option J (Actiflo Clarification + Filtration): delivery risk | 7 | 1 to 10 | score |
| Option K (DAFF (Flotation over Filtration)): delivery risk | 7 | 1 to 10 | score |
| Option A (Direct Filtration): classes | energy low, chemical low, footprint very_low | class | score |
| Option B (Conventional Clarification + Filtration): classes | energy low_moderate, chemical moderate, footprint high | class | score |
| Option C (Densadeg Clarification + Filtration): classes | energy moderate, chemical moderate, footprint moderate | class | score |
| Option D (DAF-Led Treatment): classes | energy moderate, chemical moderate, footprint moderate | class | score |
| Option E (Enhanced Coagulation + Biofiltration): classes | energy low_moderate, chemical moderate_high, footprint high | class | score |
| Option F (Softening-Led Treatment): classes | energy moderate, chemical high, footprint very_high | class | score |
| Option G (Oxidation + Biofiltration / Adsorption Train): classes | energy high, chemical moderate_high, footprint moderate | class | score |
| Option H (Membrane Barrier System): classes | energy high, chemical moderate_high, footprint low_moderate | class | score |
| Option I (Contaminant-Specific Treatment Train): classes | energy variable, chemical variable, footprint low_moderate | class | score |
| Option J (Actiflo Clarification + Filtration): classes | energy moderate, chemical moderate, footprint moderate | class | score |
| Option K (DAFF (Flotation over Filtration)): classes | energy moderate, chemical moderate, footprint moderate | class | score |
| Energy class score | low 9; low_moderate 7; moderate 6; moderate_high 4; high 3; variable 5 | 1 to 10 | score |
| Chemical class score | low 9; moderate 6; moderate_high 4; high 3; variable 5 | 1 to 10 | score |
| Footprint class score | very_low 10; low_moderate 8; low 9; moderate 6; high 4; very_high 2 | 1 to 10 | score |
| Residuals complexity score | low 9; moderate 6; high 3; very_high 1 | 1 to 10 | score |
| DAF source fit, solids load normal, flotation driver present | variability 8, event response 8 | 1 to 10 | score |
| DAF source fit, solids load normal, flotation driver absent | variability 7, event response 6 | 1 to 10 | score |
| DAF source fit, solids load elevated, flotation driver present | variability 7, event response 6 | 1 to 10 | score |
| DAF source fit, solids load elevated, flotation driver absent | variability 5, event response 4 | 1 to 10 | score |
| DAF source fit, solids load high, flotation driver present | variability 5, event response 4 | 1 to 10 | score |
| DAF source fit, solids load high, flotation driver absent | variability 3, event response 3 | 1 to 10 | score |
| DAF source fit, solids load sustained, flotation driver present | variability 3, event response 3 | 1 to 10 | score |
| DAF source fit, solids load sustained, flotation driver absent | variability 3, event response 3 | 1 to 10 | score |
| DAF turbidity comfort level (95th percentile) | 50 | NTU | planning value |
| DAF turbidity limit (95th percentile) | 100 | NTU | planning value |
| Colour that counts as a flotation driver | 40 | HU | planning value |
| TOC that counts as a flotation driver | 8 | mg/L | planning value |
| Algal cell limit for Densadeg and Actiflo | 200,000 | cells/mL | planning value |
| DAF building footprint penalty | 1 | points | planning value |
| DAFF combined structure credit | 1 | points | planning value |
| DAFF event response penalty off a normal solids load | 1 | points | planning value |
| Softening residuals penalty | 2 | points | planning value |

## Weights and scales

Code: `engine/reasoning/scorer.py, engine/constants.py`

| Item | Value | Unit or scale | Source |
|---|---|---|---|
| Tier 2 (performance) weights | variability_robustness 0.35; event_response 0.25; barrier_redundancy 0.25; operability 0.15 |  | weight |
| Tier 3 (resources) weights | energy_demand 0.25; chemical_demand 0.25; residuals_burden 0.3; footprint 0.2 |  | weight |
| Tier 4 (delivery) weights | capex 0.35; opex 0.3; expandability 0.15; delivery_risk 0.2 |  | weight |
| Overall weights | tier2 0.5; tier3 0.3; tier4 0.2 |  | weight |
| Recommendation strength thresholds | strong 7.5; moderate 6; conditional 4.5 |  | weight |
| Train score weights (cost dropped and the rest rescaled when costs are off) | water_quality 0.3; lifecycle_cost 0.25; risk 0.2; energy 0.1; environmental 0.1; regulatory_compliance 0.05 |  | weight |
| Train score: energy that scores 100 | 50 | kWh/ML | weight |
| Train score: energy that scores 0 | 4000 | kWh/ML | weight |
| Train score: carbon that scores 100 | 0.05 | kg CO2-e/kL | weight |
| Train score: carbon that scores 0 | 3 | kg CO2-e/kL | weight |
| Train score: water quality points for compliance | 60 | points | weight |
| Train score: water quality points for margin | 30 | points | weight |
| Train score: water quality points for disinfection | 10 | points | weight |
