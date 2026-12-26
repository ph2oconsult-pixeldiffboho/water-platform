"""
AquaPoint Calculation Engine
Drinking Water Treatment Decision-Support Platform
ph2o Consulting | Water Utility Planning Platform
"""

import math
from .constants import (
    TECHNOLOGIES,
    ENERGY_BENCHMARKS_kWh_ML,
    ELECTRICITY_COST_AUD_kWh,
    CHEMICAL_DOSES_mg_L,
    CAPEX_REFERENCE_AUD_ML_d,
    TECHNOLOGY_RISK,
    LIFECYCLE_DEFAULTS,
    MCA_DEFAULT_WEIGHTS,
    MCA_ENERGY_BEST_KWH_ML, MCA_ENERGY_WORST_KWH_ML, MCA_CO2_BEST_KG_KL, MCA_CO2_WORST_KG_KL,
    MCA_WQ_COMPLIANCE_POINTS, MCA_WQ_MARGIN_POINTS, MCA_WQ_DISINFECTION_POINTS,
    ADWG_GUIDELINES, MANGANESE_OXIDATION_STEPS, MANGANESE_TARGET_LADDER_UG_L,
    MANGANESE_DEFAULT_TARGET_UG_L, MANGANESE_ULTRA_LOW_UG_L, MANGANESE_COATED_MEDIA,
    SOURCE_WATER_QUALITY_PARAMS, COAGULATION_OF_COLOUR,
)


def coagulant_dose_for_colour(coagulant: str, colour_hu: float, turbidity_ntu: float, typical: float) -> dict:
    """
    Coagulant dose (mg/L of product) that follows raw colour, with the fixed typical dose kept
    as a floor for turbid water.

    Returns {"dose", "colour_dose", "turbidity_floor", "metal_mg_l"}. Coagulants without a
    metal fraction in COAGULATION_OF_COLOUR are returned at the typical dose.
    """
    k = COAGULATION_OF_COLOUR
    frac = k["metal_fraction"].get(coagulant)
    if not frac:
        return {"dose": typical, "colour_dose": None, "turbidity_floor": typical, "metal_mg_l": None}
    al = k["base_al_mg_l"] + k["al_mg_l_per_hazen"] * max(0.0, float(colour_hu or 0.0))
    metal = al * (k["fe_per_al"] if coagulant == "ferric_chloride" else 1.0)
    colour_dose = metal / frac
    lo, hi = k["turbidity_floor_from_ntu"], k["turbidity_floor_full_ntu"]
    share = min(1.0, max(0.0, (float(turbidity_ntu or 0.0) - lo) / (hi - lo)))
    floor = typical * share
    return {"dose": max(colour_dose, floor), "colour_dose": colour_dose, "turbidity_floor": floor, "metal_mg_l": metal}


# ─── Feasibility Screening ────────────────────────────────────────────────────────

# Densadeg and Actiflo are effective for algae up to this count; above it DAF is required.
HIGH_RATE_CLARIFIER_ALGAE_LIMIT = 200_000    # cells/mL


# Fraction of each parameter removed by each step, applied in series. Screening estimates.
REMOVAL_EFFICACY = {
    # Each entry: {param: fractional removal achievable}
    "screening": {"turbidity_ntu": 0.05, "algal_cells_ml": 0.10},
    "coagulation_flocculation": {"turbidity_ntu": 0.60, "toc_mg_l": 0.25, "colour_hu": 0.50, "algal_cells_ml": 0.50},
    "daf": {"turbidity_ntu": 0.70, "algal_cells_ml": 0.85, "toc_mg_l": 0.20},
    "sedimentation": {"turbidity_ntu": 0.70, "algal_cells_ml": 0.50, "toc_mg_l": 0.15},
    # Algae removal level with DAF inside the 200,000 cells/mL range; better on turbidity
    "densadeg": {"turbidity_ntu": 0.90, "algal_cells_ml": 0.85, "toc_mg_l": 0.20},
    "actiflo": {"turbidity_ntu": 0.93, "algal_cells_ml": 0.85, "toc_mg_l": 0.20},
    # DAF followed by its own filter bed, in one cell: the two removals in series
    "daff": {"turbidity_ntu": 0.97, "algal_cells_ml": 0.985, "toc_mg_l": 0.28, "manganese_mg_l": 0.55},
    "rapid_gravity_filtration": {"turbidity_ntu": 0.90, "algal_cells_ml": 0.90, "toc_mg_l": 0.10, "manganese_mg_l": 0.55, "iron_mg_l": 0.80},
    "slow_sand_filtration": {"turbidity_ntu": 0.85, "algal_cells_ml": 0.95, "toc_mg_l": 0.30},
    "mf_uf": {"turbidity_ntu": 0.9995, "algal_cells_ml": 0.9995, "toc_mg_l": 0.05},
    "nf": {"turbidity_ntu": 0.9999, "tds_mg_l": 0.70, "hardness_mg_l": 0.80, "toc_mg_l": 0.90, "colour_hu": 0.95},
    "ro": {"turbidity_ntu": 0.9999, "tds_mg_l": 0.97, "hardness_mg_l": 0.97, "toc_mg_l": 0.97, "colour_hu": 0.99},
    "ozonation": {"toc_mg_l": 0.10, "colour_hu": 0.40, "algal_cells_ml": 0.30},
    "bac": {"toc_mg_l": 0.40, "colour_hu": 0.30},
    "gac": {"toc_mg_l": 0.50, "colour_hu": 0.50},
    "aop": {"toc_mg_l": 0.60, "colour_hu": 0.60},
    "pre_filter_chlorination": {
        # Free Cl₂ dosed ahead of filters oxidises residual Mn²⁺ → MnO₂(s)
        # MnO₂ is then captured in the filter bed
        # Effective for residual Mn after KMnO₄ pre-ox or where pH is already elevated
        # Engineering basis: ~60-75% of residual Mn removed per filter pass with Cl₂ pre-dosing
        # Risk: chlorine ahead of filters can limit BAC performance — not used with biofiltration
        "manganese_mg_l": 0.65,
        "iron_mg_l": 0.60,
    },
    "chlorination": {},  # disinfection, not removal
    "chloramination": {},
    "uv_disinfection": {},
    "sludge_thickening": {},
    "actiflo_carb": {
        "turbidity_ntu": 0.93, "algal_cells_ml": 0.95, "toc_mg_l": 0.50,
        "colour_hu": 0.70, "iron_mg_l": 0.90, "manganese_mg_l": 0.70,
    },  # Paper: 85-99% algae; PAC removes 98-99% geosmin, 86-89% MIB, 92-99% cyanotoxins
    "kmno4_pre_oxidation": {
        # KMnO₄ oxidises dissolved Mn²⁺→MnO₂(s), removed by subsequent coag+clarification+filtration
        # Combined removal across full train (KMnO₄ + coag + RGF): ~95%
        # Note: KMnO₄ efficacy alone is ~80%; the remaining MnO₂(s) is captured in filtration
        # Taking a high raw manganese down to a tight treated target needs ~96%: achievable with an optimised dose
        "manganese_mg_l": 0.88,  # 88% assigned here; RGF adds further capture
        "iron_mg_l": 0.75,
        "algal_cells_ml": 0.20,
    },
    "polydadmac": {
        # Coagulant aid — synergistic with FeCl₃, not standalone
        # Incremental removal over primary coagulant already counted
        "turbidity_ntu": 0.10,
        "algal_cells_ml": 0.10,
        "colour_hu": 0.10,
    },
    "greensand_filtration": {
        # MnO₂-coated greensand media — catalytic oxidation of Mn²⁺ → MnO₂
        # Requires either: (a) continuous KMnO₄ feed to regenerate media,
        #                  (b) chlorination ahead of filter (Cl₂ regenerates MnO₂)
        # Typical Mn removal: 90-95% in a dedicated greensand filter
        # Also effective for Fe²⁺ oxidation and removal
        # At large plants a high-rate clarifier with pre-filter Cl₂ is often preferred to dedicated greensand filters
        "manganese_mg_l": 0.92,
        "iron_mg_l": 0.90,
        "turbidity_ntu": 0.20,  # some turbidity capture but not primary purpose
    },
    "chemical_softening": {"hardness_mg_l": 0.75, "alkalinity_mg_l": 0.83, "tds_mg_l": 0.20, "iron_mg_l": 0.85, "manganese_mg_l": 0.85, "toc_mg_l": 0.15},
    "brine_management": {},
}

# Fraction of iron removed by each step, applied in series.
IRON_REMOVAL = {
    "coagulation_flocculation": 0.70,
    "sedimentation": 0.50,
    "densadeg": 0.50,
    "actiflo": 0.50,
    "daff": 0.90,
    "rapid_gravity_filtration": 0.90,
    "mf_uf": 0.95,
    "ro": 0.99,
}

# Specific energy of each step, kWh per ML treated: low, typical and high.
TECH_ENERGY_KWH_ML = {
    "screening": {"low": 2, "typical": 5, "high": 15},
    "coagulation_flocculation": {"low": 5, "typical": 10, "high": 25},
    "daf": {"low": 30, "typical": 55, "high": 90},
    "sedimentation": {"low": 5, "typical": 10, "high": 25},
    "densadeg": {"low": 15, "typical": 30, "high": 50},     # reactor turbine, sludge recirculation, scraper
    "actiflo": {"low": 25, "typical": 45, "high": 80},      # mixers and microsand recirculation
    "daff": {"low": 40, "typical": 75, "high": 130},        # DAF recycle and saturation plus filter washing
    "rapid_gravity_filtration": {"low": 10, "typical": 20, "high": 40},
    "slow_sand_filtration": {"low": 2, "typical": 5, "high": 12},
    "mf_uf": {"low": 40, "typical": 70, "high": 120},
    "nf": {"low": 150, "typical": 300, "high": 500},
    "ro": {"low": 800, "typical": 1500, "high": 3000},
    "ozonation": {"low": 20, "typical": 40, "high": 80},
    "bac": {"low": 5, "typical": 10, "high": 25},
    "gac": {"low": 5, "typical": 10, "high": 20},
    "aop": {"low": 30, "typical": 70, "high": 150},
    "chlorination": {"low": 2, "typical": 5, "high": 10},
    "chloramination": {"low": 2, "typical": 5, "high": 10},
    "uv_disinfection": {"low": 10, "typical": 25, "high": 60},
    "sludge_thickening": {"low": 5, "typical": 15, "high": 40},
    "actiflo_carb": {"low": 45, "typical": 75, "high": 120},   # microsand pump + PAC mixing
    "chemical_softening": {"low": 20, "typical": 40, "high": 70},
    "brine_management": {"low": 30, "typical": 80, "high": 200},
}


def screen_technology_feasibility(plant_type: str, flow_ML_d: float, source_water: dict, selected_technologies: list) -> dict:
    """
    Screen technologies for feasibility given plant type and source water quality.
    Returns per-technology feasibility flags and rationale.
    """
    results = {}

    for tech_key in selected_technologies:
        tech = TECHNOLOGIES.get(tech_key, {})
        flags = []
        feasible = True

        # Plant type compatibility
        applicable = tech.get("applicable_plants", [])
        if plant_type not in applicable:
            feasible = False
            flags.append(f"Not typically applied for {plant_type} plant type")

        # Source water specific screening
        turbidity = source_water.get("turbidity_ntu", 5)
        toc = source_water.get("toc_mg_l", 5)
        tds = source_water.get("tds_mg_l", 300)
        iron = source_water.get("iron_mg_l", 0.1)
        algae = source_water.get("algal_cells_ml", 500)

        if tech_key == "daf" and algae < 1000:
            flags.append("DAF provides greatest benefit for high-algae source waters")
        if tech_key == "daff":
            if algae < 1000:
                flags.append("DAFF provides greatest benefit for high-algae source waters")
            if "rapid_gravity_filtration" in selected_technologies:
                flags.append("DAFF is its own filter: the separate rapid gravity filters are a second filtration stage")
            if "daf" in selected_technologies:
                flags.append("DAFF is its own flotation step: the separate DAF is a second flotation stage")
            if turbidity > 50:
                flags.append("High turbidity loads the DAFF filter directly: nothing sits between flotation and the bed")

        # Actiflo Carb is not suitable for softening — CaCO3 precipitation fouls microsand
        if tech_key == "actiflo" and "chemical_softening" in selected_technologies:
            feasible = False
            flags.append(
                "⛔ Actiflo is not suitable for use with lime softening. CaCO₃ precipitation fouls the "
                "microsand recycling system (hydrocyclone). Use Densadeg, which can run in softening mode."
            )
        if tech_key == "actiflo_carb" and "chemical_softening" in selected_technologies:
            feasible = False
            flags.append(
                "⛔ Actiflo Carb is not suitable for use with lime softening. "
                "CaCO₃ precipitation from softening fouls the microsand recycling system (hydrocyclone). "
                "Use conventional sedimentation or DAF upstream of softening."
            )

        # Hard performance limit for high-rate ballasted clarifiers (Densadeg / Actiflo)
        # Above 200,000 cells/mL the ballast recirculation system is overwhelmed.
        # sedimentation archetype_C maps to this technology when it is intensified clarification
        if tech_key in ("sedimentation", "actiflo_carb", "densadeg", "actiflo") and algae > HIGH_RATE_CLARIFIER_ALGAE_LIMIT:
            feasible = False
            flags.append(
                f"⛔ Algal cell count {algae:,.0f} cells/mL exceeds the upper performance limit "
                f"for high-rate ballasted clarifiers (Densadeg / Actiflo: 200,000 cells/mL limit). "
                "DAF is required above this threshold."
            )
        if tech_key == "ro" and tds < 1000:
            flags.append("RO most applicable for brackish (TDS > 1,000 mg/L) or seawater sources")
        if tech_key == "nf" and tds < 300:
            flags.append("NF most applicable where hardness or organics removal is required")
        if tech_key == "aop" and toc < 2:
            flags.append("AOP most beneficial for elevated TOC or refractory micropollutants")
        if tech_key == "ozonation" and toc < 2:
            flags.append("Ozonation most effective with moderate-to-high TOC for DBP control")
        if tech_key == "pre_filter_chlorination" and "bac" in selected_technologies:
            flags.append(
                "⚠ Pre-filter chlorination is incompatible with biological activated carbon (BAC). "
                "Free Cl₂ at the filter inlet inhibits the biofilm essential for biological treatment. "
                "Use ozonation or UV/AOP for taste & odour control instead, "
                "or apply Cl₂ post-BAC."
            )
        if tech_key == "bac" and "ozonation" not in selected_technologies:
            flags.append("BAC typically follows ozonation; consider including ozonation in train")
        if tech_key == "slow_sand_filtration" and turbidity > 10:
            flags.append("Slow sand filtration requires pre-treatment for turbidity > 10 NTU")
        if tech_key == "brine_management" and plant_type not in ["membrane", "desalination"]:
            feasible = False
            flags.append("Brine management only applicable for membrane/desalination plants")

        results[tech_key] = {
            "feasible": feasible,
            "label": tech.get("label", tech_key),
            "flags": flags,
            "notes": tech.get("description", ""),
        }

    return results


# ─── Water Quality Performance ────────────────────────────────────────────────────

def manganese_ladder(predicted_mg_l: float, selected_technologies: list, target_ug_l: float = None) -> dict:
    """
    Where predicted treated manganese sits on the target ladder, against the target chosen.

    The lowest rung (0.4 ug/L) is below what this screening model can resolve and below routine
    laboratory detection: it is shown as met only where the prediction is at or below it and the
    train has a manganese oxidation step, and always carries the note that it must be confirmed
    by low-level analysis (ICP-MS) on the plant.
    """
    predicted = max(0.0, float(predicted_mg_l)) * 1000.0
    oxidised = [t for t in selected_technologies if t in MANGANESE_OXIDATION_STEPS]
    target = float(target_ug_l) if target_ug_l else MANGANESE_DEFAULT_TARGET_UG_L
    rungs = []
    for limit, key, label in MANGANESE_TARGET_LADDER_UG_L:
        met = predicted <= limit + 1e-9
        if limit <= MANGANESE_ULTRA_LOW_UG_L:
            met = met and bool(oxidised)
        rungs.append({"limit_ug_l": limit, "key": key, "label": label, "met": met,
                      "is_target": abs(limit - target) < 1e-9})
    met_rungs = [r for r in rungs if r["met"]]
    missed = [r for r in rungs if not r["met"]]
    target_label = next((r["label"] for r in rungs if r["is_target"]), f"{target:g} ug/L")
    return {"predicted_ug_l": round(predicted, 2), "target_ug_l": target, "target_label": target_label,
            "meets_target": predicted <= target + 1e-9 and (target > MANGANESE_ULTRA_LOW_UG_L or bool(oxidised)),
            "lowest_rung_met": met_rungs[-1] if met_rungs else None,
            "next_rung": missed[0] if missed else None,
            "oxidation_steps": oxidised, "rungs": rungs,
            "note": ("Predicted from fixed removal fractions: indicative only. Targets of 10 ug/L and below depend on "
                     "oxidising dissolved manganese ahead of the filters, and 0.4 ug/L can only be confirmed by "
                     "low-level analysis (ICP-MS) on the plant.")}


def manganese_removal(raw_total_mg_l: float, raw_soluble_mg_l, fraction_model_mg_l: float,
                      particle_fraction_remaining: float, selected_technologies: list,
                      operating: dict = None) -> dict:
    """
    Treated manganese, by the mechanism the train provides.

    coated media   Free chlorine ahead of granular filters (no biological filter): the oxide-coated
                   media holds a floor (MANGANESE_COATED_MEDIA) whatever the raw load. Where the
                   operating minimums are given and one is below its limit, the mode is upset and
                   the fixed-fraction estimate applies instead.
    fixed fraction Otherwise the removal fractions of the steps in the train. Where the dissolved
                   share of the raw manganese is given, those fractions apply to the dissolved part
                   and the particulate part is removed with the turbidity.

    operating: {"prefilter_ph_min", "filtered_free_chlorine_min_mg_l", "ebct_min"}, each optional.
    """
    cm = MANGANESE_COATED_MEDIA
    total = max(0.0, float(raw_total_mg_l or 0.0))
    split = raw_soluble_mg_l is not None and raw_soluble_mg_l >= 0
    soluble = min(total, float(raw_soluble_mg_l)) if split else total
    particulate = total - soluble
    fraction_left = (fraction_model_mg_l / total) if total > 0 else 0.0
    fixed = soluble * fraction_left + particulate * min(fraction_left, max(0.0, particle_fraction_remaining))
    out = {"mode": "fixed fractions", "raw_total_ug_l": round(total * 1000, 2), "raw_soluble_ug_l": round(soluble * 1000, 2),
           "soluble_measured": split, "floor_ug_l": None, "conditions": [], "conditions_checked": False,
           "failed": [], "treated_mg_l": fixed, "fixed_fraction_ug_l": round(fixed * 1000, 2),
           "note": ("Dissolved manganese by the removal fractions of the steps in the train"
                    + ("; particulate manganese removed with the turbidity." if split and particulate > 0 else
                       ". The dissolved share of the raw manganese is not given, so all of it is taken as dissolved."))}
    filters = [t for t in selected_technologies if t in ("rapid_gravity_filtration", "daff")]
    coated = "pre_filter_chlorination" in selected_technologies and filters and "bac" not in selected_technologies
    if not coated:
        return out
    op = operating or {}
    checks = [("filtered water free chlorine, minimum", op.get("filtered_free_chlorine_min_mg_l"), cm["min_free_chlorine_mg_l"], "mg/L"),
              ("pH ahead of the filters, minimum", op.get("prefilter_ph_min"), cm["min_prefilter_ph"], ""),
              ("contact time in the media", op.get("ebct_min"), cm["min_ebct_min"], "min")]
    given = [c for c in checks if c[1] not in (None, 0, 0.0)]
    failed = [f"{name} {value:g}{' ' + unit if unit else ''} against {limit:g}" for name, value, limit, unit in given if value < limit]
    out["conditions"] = [f"{name} at or above {limit:g}{' ' + unit if unit else ''}" for name, _v, limit, unit in checks]
    out["conditions_checked"] = len(given) == len(checks)
    out["failed"] = failed
    out["floor_ug_l"] = cm["floor_ug_l"]
    if failed:
        out["mode"] = "coated media, upset"
        out["note"] = ("Oxide-coated media with free chlorine ahead of the filters, but stressed: " + "; ".join(failed)
                       + ". The floor is not held, and the fixed-fraction estimate applies. Control chlorine and pH "
                         "on their brief minimums, not their daily averages.")
        return out
    out["mode"] = "coated media"
    out["treated_mg_l"] = min(fixed, total, cm["floor_ug_l"] / 1000.0)
    out["note"] = (f"Oxide-coated media with free chlorine ahead of the filters holds about {cm['floor_ug_l']:g} ug/L whatever "
                   "the raw load, provided: " + "; ".join(out["conditions"]) + ". "
                   + ("These are met on the values given." if out["conditions_checked"] else
                      "Not all of these were given, so they are assumed met: confirm them, on their brief minimums "
                      "and not their daily averages.")
                   + " New media takes weeks to months to build its coating.")
    return out


def assess_treatment_performance(source_water: dict, selected_technologies: list,
                                 manganese_target_ug_l: float = None, manganese_operating: dict = None) -> dict:
    """
    Estimate treated water quality and ADWG compliance likelihood
    for the selected treatment train.
    """
    # Working estimate of removal efficiencies per parameter
    removal_efficacy = REMOVAL_EFFICACY

    iron_removal = IRON_REMOVAL

    # Combine removals (series)
    predicted = dict(source_water)

    filtered_turbidity = None           # turbidity leaving the granular filters, for the filtration credit
    for tech_key in selected_technologies:
        eff = removal_efficacy.get(tech_key, {})
        for param, removal in eff.items():
            if param in predicted:
                predicted[param] = predicted[param] * (1 - removal)
        if tech_key in ("rapid_gravity_filtration", "daff") and "turbidity_ntu" in predicted:
            filtered_turbidity = predicted["turbidity_ntu"]

        fe_rem = iron_removal.get(tech_key, 0)
        if fe_rem:
            predicted["iron_mg_l"] = predicted.get("iron_mg_l", 0.1) * (1 - fe_rem)

    # ── Context-dependent colour removal correction ────────────────────────────
    # Fixed removal fractions underpredict colour removal at high input colour.
    # Enhanced coagulation at high colour (>40 HU) achieves 75-90% removal.
    # At low colour (<20 HU) removal efficiency drops to 40-55%.
    colour_raw = source_water.get("colour_hu", 10)
    colour_current = predicted.get("colour_hu", colour_raw)
    coag_in_train = any(t in selected_technologies for t in
                        ("coagulation_flocculation", "daf", "daff", "sedimentation", "actiflo_carb", "densadeg", "actiflo"))
    particle_step = any(t in selected_technologies for t in
                        ("rapid_gravity_filtration", "daff", "mf_uf", "slow_sand_filtration"))
    if coag_in_train and colour_raw > 0:
        k = COAGULATION_OF_COLOUR
        if particle_step:
            # Optimised coagulation followed by filtration leaves a low residual whatever the raw colour.
            target_colour = k["residual_colour_hu"] + k["residual_colour_per_hazen"] * colour_raw
        else:
            # Coagulation and clarification alone: stepped removal on raw colour (planning values).
            if colour_raw > 120:
                target_removal = 0.88
            elif colour_raw > 80:
                target_removal = 0.83
            elif colour_raw > 40:
                target_removal = 0.82
            elif colour_raw > 20:
                target_removal = 0.70
            else:
                target_removal = 0.50
            target_colour = colour_raw * (1 - target_removal)
        # Applied only where it gives a lower result than the fixed fractions in series
        if target_colour < colour_current:
            predicted["colour_hu"] = round(target_colour, 1)

    # ── Total organic carbon removal by coagulation rises with colour per mg of carbon ─────────
    toc_raw = source_water.get("toc_mg_l", 0) or 0
    if coag_in_train and particle_step and toc_raw > 0 and colour_raw > 0 and "toc_mg_l" in predicted:
        k = COAGULATION_OF_COLOUR
        removal = min(k["toc_removal_max"], k["toc_removal_base"] + k["toc_removal_per_hazen_per_mg"] * colour_raw / toc_raw)
        after_coagulation = toc_raw * (1 - removal)
        later = 1.0                               # steps after the filters still act on what coagulation leaves
        for tech_key in selected_technologies:
            if tech_key in ("ozonation", "bac", "gac", "aop", "nf", "ro"):
                later *= 1 - removal_efficacy.get(tech_key, {}).get("toc_mg_l", 0.0)
        if after_coagulation * later < predicted["toc_mg_l"]:
            predicted["toc_mg_l"] = after_coagulation * later

    # ── Context-dependent Mn removal adjustments ─────────────────────────────

    # Applied after the main loop to avoid double-counting.
    # These pathways only add credit when specific conditions co-exist in the train.

    mn_current = predicted.get("manganese_mg_l", 0)

    # 1. High-pH lime softening co-benefit:
    #    At pH >9.5 (typical lime softening pH), Mn²⁺ precipitates as Mn(OH)₂
    #    and oxidises to MnO₂ — significant additional Mn removal beyond the
    #    standard softening credit already applied in the main loop.
    #    This is a co-benefit of softening, NOT a primary Mn removal strategy.
    #    Credit applies only when lime softening is already in the train AND
    #    hardness is elevated (pH will reach >9.5 during softening).
    hardness = source_water.get("hardness_mg_l", 0)
    if ("chemical_softening" in selected_technologies and
            hardness > 150 and mn_current > 0):
        # Additional 30% Mn removal as high-pH co-benefit
        # (on top of the 85% already credited to chemical_softening in the main loop)
        # Rationale: Mn(OH)₂ precipitation at pH >9.5 removes Mn not oxidised by KMnO₄
        # Combined with KMnO₄ + softening + RGF: ~97-98% total Mn removal achievable
        pH_mn_boost = 0.30
        predicted["manganese_mg_l"] = mn_current * (1 - pH_mn_boost)
        mn_current = predicted["manganese_mg_l"]

    # 2. Pre-filter chlorination Mn oxidation:
    #    "pre_filter_chlorination" is a technique (not a separate unit process) where
    #    free Cl₂ is dosed at the filter inlet to oxidise residual Mn²⁺ → MnO₂(s).
    #    The efficacy is already counted if pre_filter_chlorination is in the train.
    #    Additional note: incompatible with BAC/biofiltration downstream.
    if "pre_filter_chlorination" in selected_technologies:
        # Check incompatibility — warn if BAC is also selected
        if "bac" in selected_technologies:
            # BAC depends on biological activity — pre-filter Cl₂ inhibits biofilm
            # This is flagged in feasibility screen, removal credit still applied
            # but at reduced efficacy
            predicted["manganese_mg_l"] = mn_current * (1 - 0.30)  # reduced credit
        # (full credit already applied in main loop via removal_efficacy)

    # 3. Mechanism: oxide-coated media holds a floor; particulate manganese goes with the turbidity.
    predicted.pop("manganese_soluble_mg_l", None)
    mn_removal = None
    if "manganese_mg_l" in source_water:
        _turb_raw = source_water.get("turbidity_ntu") or 0.0
        _particles_left = (predicted.get("turbidity_ntu", _turb_raw) / _turb_raw) if _turb_raw > 0 else 1.0
        mn_removal = manganese_removal(source_water.get("manganese_mg_l"), source_water.get("manganese_soluble_mg_l"),
                                       predicted.get("manganese_mg_l", 0.0), _particles_left,
                                       selected_technologies, manganese_operating)
        predicted["manganese_mg_l"] = mn_removal.pop("treated_mg_l")
        # Dissolved raw water manganese is always asked for: it is the load on the oxidation step,
        # and a total taken as all dissolved overstates the result where much of it is particulate.
        mn_removal["dissolved_share_needed"] = (not mn_removal["soluble_measured"]
                                                and (source_water.get("manganese_mg_l") or 0.0) > 0)
        if mn_removal["dissolved_share_needed"]:
            mn_removal["data_request"] = (
                f"Dissolved raw water manganese was not entered, so the total of {mn_removal['raw_total_ug_l']:g} ug/L "
                "is taken as all dissolved. "
                + ("The coated media floor does not depend on the split, but the dissolved part is the load the media "
                   "and the chlorine must carry. " if mn_removal["mode"] == "coated media" else
                   "Particulate manganese is removed with the turbidity, so the treated value of "
                   f"{predicted['manganese_mg_l'] * 1000:.1f} ug/L is overstated by however much of the total is particulate. ")
                + "Enter dissolved manganese (from a filtered sample) on the source water page.")

    # ── End Mn adjustments ────────────────────────────────────────────────────

    # Disinfection: UV and Cl effectively remove microbial risk (track as qualitative)
    disinfection_technologies = [t for t in selected_technologies if t in ["chlorination", "chloramination", "uv_disinfection"]]
    disinfection_adequate = len(disinfection_technologies) >= 1

    # ADWG compliance assessment
    compliance = {}
    for param, guideline in ADWG_GUIDELINES.items():
        if param in predicted:
            val = predicted[param]
            limit = guideline.get("limit")
            if limit is not None:
                compliant = val <= limit
                compliance[param] = {
                    "predicted": round(val, 3),
                    "guideline": limit,
                    "unit": guideline["unit"],
                    "compliant": compliant,
                    "type": guideline["type"],
                }
                if guideline.get("aesthetic_limit") is not None:
                    compliance[param]["aesthetic_guideline"] = guideline["aesthetic_limit"]
                    compliance[param]["aesthetic_compliant"] = val <= guideline["aesthetic_limit"]

    # Manganese: the aesthetic guideline is tighter than the health guideline, and filters
    # only remove manganese that has been oxidised first.
    advisories = []
    mn = compliance.get("manganese_mg_l")
    if mn and not mn.get("aesthetic_compliant", True):
        oxidised = [t for t in selected_technologies if t in MANGANESE_OXIDATION_STEPS]
        text = (f"Treated manganese is predicted at {mn['predicted']:.2f} mg/L: "
                + ("above the health guideline of 0.1 mg/L. " if not mn["compliant"] else
                   "inside the health guideline of 0.1 mg/L but above the aesthetic guideline of 0.05 mg/L "
                   "(ADWG, 2025), so discoloured water is likely. "))
        text += ("The train has no manganese oxidation step: add permanganate pre-oxidation or chlorine ahead "
                 "of the filters, since filters remove only oxidised manganese." if not oxidised else
                 mn_removal["note"] if mn_removal and mn_removal["mode"] == "coated media, upset" else
                 "Review the oxidant dose and contact time of the manganese oxidation step.")
        if mn_removal and mn_removal.get("data_request"):
            text += " " + mn_removal["data_request"]
        advisories.append(text)

    # The operational ladder below the guideline values, and the target chosen on it.
    mn_ladder = None
    if "manganese_mg_l" in predicted:
        mn_ladder = manganese_ladder(predicted["manganese_mg_l"], selected_technologies, manganese_target_ug_l)
        if (not mn_ladder["meets_target"] and mn_ladder["target_ug_l"] < 50.0
                and (not mn or mn.get("aesthetic_compliant", True))):
            text = (f"Treated manganese is predicted at {mn_ladder['predicted_ug_l']:g} ug/L, above the target of "
                    f"{mn_ladder['target_ug_l']:g} ug/L ({mn_ladder['target_label'].lower()}). ")
            text += ("The train has no manganese oxidation step: add permanganate pre-oxidation or chlorine ahead "
                     "of the filters, since filters remove only oxidised manganese." if not mn_ladder["oxidation_steps"] else
                     "Review the oxidant dose, contact time and filter media condition of the manganese oxidation step.")
            advisories.append(text)

    # ── CCPP calculation ───────────────────────────────────────────────────────
    # Calcium Carbonate Precipitation Potential (concept-stage LSI approximation)
    # Uses predicted (post-treatment) hardness and alkalinity
    ccpp_result = None
    pred_hard = predicted.get("hardness_mg_l", 0)
    pred_alk  = predicted.get("alkalinity_mg_l", 0)
    pred_ph   = source_water.get("ph_median", 7.5)  # pH assumed ~unchanged by coagulation
    if "chemical_softening" in selected_technologies:
        pred_ph = 7.8  # post-recarbonation target pH
        pred_alk = max(pred_alk, 30.0)  # recarbonation restores alkalinity to ≥30 mg/L
    elif "chlorination" in selected_technologies or "uv_disinfection" in selected_technologies:
        # Full treatment train — post-clarification lime dosing for pH stability is standard.
        # Planning value: about 5 mg/L Ca(OH)₂ after clarification lifts pH from about 6.5 towards 8.0.
        # Assume pH raised to 7.8 minimum in operational plant.
        pred_ph = max(pred_ph, 7.8)
    if pred_hard > 0 and pred_alk > 0:
        import math
        pKs, pK2 = 8.34, 10.33
        ca_mg = pred_hard * 0.75 * 40.08 / 50.045
        ca_mol = ca_mg / 40_080
        alk_mol = pred_alk / 50_000
        if ca_mol > 0 and alk_mol > 0:
            pHs = (pK2 - pKs) + (-math.log10(ca_mol)) + (-math.log10(alk_mol))
            lsi = pred_ph - pHs
            ccpp = round(lsi * (pred_alk / 2.5), 1)
            ccpp_result = {
                "ccpp_mg_l": ccpp,
                "lsi": round(lsi, 3),
                "interpretation": (
                    "Scale-forming" if ccpp > 0
                    else "Corrosive" if ccpp < -5
                    else "Near-equilibrium (target)"
                ),
                "compliant": -5 <= ccpp <= 0,
                "note": "LSI approximation (±3 mg/L). Full CCPP requires ionic strength correction.",
            }

    return {
        "predicted_quality": {k: round(v, 3) for k, v in predicted.items() if isinstance(v, (int, float))},
        "compliance": compliance,
        "disinfection_adequate": disinfection_adequate,
        "disinfection_technologies": disinfection_technologies,
        "overall_compliant": all(v["compliant"] for v in compliance.values()),
        "ccpp": ccpp_result,
        "filtered_turbidity_ntu": None if filtered_turbidity is None else round(filtered_turbidity, 3),
        "advisories": advisories,
        "manganese_ladder": mn_ladder,
        "manganese_removal": mn_removal,
    }


# ─── Energy Assessment ────────────────────────────────────────────────────────────

def calculate_energy(plant_type: str, flow_ML_d: float, selected_technologies: list,
                     electricity_cost: float = ELECTRICITY_COST_AUD_kWh) -> dict:
    """
    Estimate energy consumption and cost for the treatment train.
    Returns annual energy and cost at low/typical/high.
    """
    # Per-technology specific energy (kWh/ML)
    tech_energy_kWh_ML = TECH_ENERGY_KWH_ML

    totals = {"low": 0.0, "typical": 0.0, "high": 0.0}
    breakdown = {}

    for tech in selected_technologies:
        bench = tech_energy_kWh_ML.get(tech, {"low": 10, "typical": 20, "high": 50})
        breakdown[tech] = bench
        for scenario in ["low", "typical", "high"]:
            totals[scenario] += bench[scenario]

    annual_ML = flow_ML_d * 365

    return {
        "specific_energy_kWh_ML": {k: round(v, 1) for k, v in totals.items()},
        "annual_energy_MWh": {k: round(v * annual_ML / 1000, 0) for k, v in totals.items()},
        "annual_cost_AUD": {k: round(v * annual_ML * electricity_cost, 0) for k, v in totals.items()},
        "technology_breakdown_kWh_ML": breakdown,
        "benchmark_kWh_ML": ENERGY_BENCHMARKS_kWh_ML.get(plant_type, {"low": 200, "typical": 400, "high": 800}),
    }


# ─── Chemical Use Assessment ──────────────────────────────────────────────────────

def calculate_chemical_use(flow_ML_d: float, selected_technologies: list,
                            source_water: dict,
                            coagulant: str = "alum") -> dict:
    """
    Estimate chemical consumption and annual cost for the selected treatment train.
    """
    # Map technologies to chemicals they consume
    tech_chemical_map = {
        "coagulation_flocculation": [coagulant, "polymer"],
        "daf": [coagulant, "polymer"],
        "sedimentation": [],
        "densadeg": [coagulant, "polymer"],
        "actiflo": [coagulant, "polymer"],
        "daff": [coagulant, "polymer"],
        "rapid_gravity_filtration": [],
        "slow_sand_filtration": [],
        "mf_uf": ["caustic_soda"],  # cleaning
        "nf": ["antiscalant", "acid", "caustic_soda"],
        "ro": ["antiscalant", "acid", "caustic_soda"],
        "ozonation": [],  # ozone generated on-site
        "bac": [],
        "gac": [],
        "aop": ["h2o2"],
        "chlorination": ["naocl"],
        "chloramination": ["naocl", "ammonia"],
        "uv_disinfection": [],
        "sludge_thickening": ["polymer"],
        "greensand_filtration": ["kmno4"],  # KMnO₄ for media regeneration (continuous)
        "pre_filter_chlorination": ["naocl"],  # free Cl₂ at filter inlet
        "kmno4_pre_oxidation": ["kmno4"],
        "polydadmac": ["polydadmac"],
        "actiflo_carb": ["ferric_chloride", "polymer"],  # PAC handled separately (bulk powder)
        "chemical_softening": ["lime", "soda_ash"],
        "brine_management": [],
    }

    annual_ML = flow_ML_d * 365
    chemicals_used = {}

    for tech in selected_technologies:
        chem_list = tech_chemical_map.get(tech, [])
        for chem_key in chem_list:
            chem = CHEMICAL_DOSES_mg_L[chem_key]
            if chem_key not in chemicals_used:
                # Adjust dose for source water quality where relevant
                dose_typical = chem["typical"]
                toc = source_water.get("toc_mg_l", 5)
                turbidity = source_water.get("turbidity_ntu", 5)

                colour = source_water.get("colour_hu", 10)
                # Alum and PACl: the dose follows raw colour. For turbid water the fixed typical dose,
                # with its 30% step above 20 NTU, stays as a floor.
                if chem_key in ("alum", "pacl"):
                    typical = dose_typical * (1.3 if turbidity > 20 else 1.0)
                    dose_typical = round(min(chem["high"], coagulant_dose_for_colour(chem_key, colour, turbidity, typical)["dose"]), 1)
                # Ferric chloride — higher dose than alum; scales more steeply with turbidity
                if chem_key == "ferric_chloride":
                    # Ferric dose scales with design turbidity (use P99 where available)
                    design_turb = source_water.get("turbidity_p99_ntu", turbidity * 3)
                    if design_turb > 200:
                        dose_typical = min(chem["high"], chem["typical"] * 2.2)   # ~44 mg/L at very high design turbidity
                    elif design_turb > 50:
                        dose_typical = min(chem["high"], chem["typical"] * 1.6)
                    elif turbidity > 20:
                        dose_typical = min(chem["high"], chem["typical"] * 1.3)
                    # The dose follows raw colour; the turbidity steps above stay as a floor for turbid water
                    dose_typical = round(min(chem["high"], coagulant_dose_for_colour(chem_key, colour, turbidity, dose_typical)["dose"]), 1)

                # Lime dose scales with hardness — higher hardness needs more lime
                hardness = source_water.get("hardness_mg_l", 150)
                # Pre-filter chlorination: small Cl₂ dose at filter inlet for Mn oxidation
                # Typical: 0.5–1.5 mg/L free Cl₂ — enough to oxidise residual Mn without
                # breaking through filter or creating excess disinfection by-products
                if chem_key == "naocl" and tech == "pre_filter_chlorination":
                    dose_typical = 1.0  # mg/L free Cl₂ equivalent at filter inlet

                # KMnO₄ dose based on manganese: stoichiometric + 30% excess
                mn = source_water.get("manganese_mg_l", 0.05)
                if chem_key == "kmno4":
                    stoich_dose = mn / 0.27
                    dose_typical = min(chem["high"], max(chem["low"],
                                       round(stoich_dose * 1.3, 1)))

                # PolyDADMAC dose as 8% of FeCl₃ dose (planning range 7–9%)
                if chem_key == "polydadmac":
                    design_turb = source_water.get("turbidity_p99_ntu", turbidity * 3)
                    if design_turb > 200:
                        fecl3_est = min(60, 20 * 2.2)
                    elif design_turb > 50:
                        fecl3_est = min(60, 20 * 1.6)
                    else:
                        fecl3_est = 20.0
                    dose_typical = min(chem["high"], max(chem["low"],
                                       round(fecl3_est * 0.08, 1)))

                if chem_key == "lime":
                    # Approximate: 1 mg/L Ca hardness needs ~1.35 mg/L lime
                    # Softening target ~80 mg/L CaCO3; dose ≈ (hardness - 80) * 1.35
                    target_removal = max(0, hardness - 80)
                    dose_typical = min(chem["high"], max(chem["low"], target_removal * 1.35))
                if chem_key == "soda_ash":
                    # Soda ash for Mg and CO3 hardness — roughly 0.8x lime dose
                    target_removal = max(0, hardness - 80)
                    dose_typical = min(chem["high"], max(chem["low"], target_removal * 0.5))

                annual_kg = dose_typical * annual_ML  # mg/L × ML/yr = kg/yr (1 mg/L × 1 ML = 1 kg)

                # Cost on pure-product basis for consistent comparison
                unit_cost_pure = chem.get("unit_cost_AUD_kg_pure", chem["unit_cost_AUD_kg"])
                annual_cost = annual_kg * unit_cost_pure

                # Commercial product volumes (for storage/delivery sizing)
                conc_pct = chem.get("concentration_pct", 100)
                density = chem.get("density_t_m3", 1.0)
                annual_kg_commercial = annual_kg / (conc_pct / 100)
                annual_m3_commercial = annual_kg_commercial / (density * 1000)
                daily_m3_commercial  = annual_m3_commercial / 365

                chemicals_used[chem_key] = {
                    "label": chem["label"],
                    "dose_mg_L": round(dose_typical, 2),
                    "annual_kg_pure": round(annual_kg, 0),
                    "annual_kg": round(annual_kg, 0),           # kept for backward compat
                    "annual_cost_AUD": round(annual_cost, 0),
                    "unit_cost_AUD_kg_pure": round(unit_cost_pure, 3),
                    "unit_cost_AUD_kg": chem["unit_cost_AUD_kg"],
                    "concentration_pct": conc_pct,
                    "density_t_m3": density,
                    "annual_kg_commercial": round(annual_kg_commercial, 0),
                    "annual_m3_commercial": round(annual_m3_commercial, 1),
                    "daily_m3_commercial": round(daily_m3_commercial, 2),
                }

    total_chemical_cost = sum(v["annual_cost_AUD"] for v in chemicals_used.values())

    return {
        "chemicals": chemicals_used,
        "total_annual_cost_AUD": round(total_chemical_cost, 0),
    }


# ─── CAPEX Assessment ─────────────────────────────────────────────────────────────

def calculate_capex(flow_ML_d: float, selected_technologies: list,
                    contingency_pct: float = 20.0) -> dict:
    """
    Estimate CAPEX for the selected treatment train.
    Returns component-level and total estimates at low/typical/high.
    """
    breakdown = {}
    totals = {"low": 0.0, "typical": 0.0, "high": 0.0}

    # Scale factor: economy of scale (non-linear with flow)
    # Reference: 10 ML/d. Exponent ~0.65 (water industry norm)
    scale_exponent = 0.65
    reference_flow = 10.0
    scale_factor = (flow_ML_d / reference_flow) ** scale_exponent if flow_ML_d != reference_flow else 1.0

    for tech in selected_technologies:
        ref = CAPEX_REFERENCE_AUD_ML_d.get(tech, {"low": 100_000, "typical": 300_000, "high": 700_000})
        breakdown[tech] = {
            "label": TECHNOLOGIES[tech]["label"],
        }
        for scenario in ["low", "typical", "high"]:
            # Base cost = unit rate × reference flow, then scale
            base = ref[scenario] * reference_flow * scale_factor
            breakdown[tech][scenario] = round(base, 0)
            totals[scenario] += base

    # Add contingency
    contingency_factor = 1 + contingency_pct / 100
    totals_with_contingency = {k: round(v * contingency_factor, 0) for k, v in totals.items()}

    return {
        "technology_breakdown_AUD": breakdown,
        "subtotal_AUD": {k: round(v, 0) for k, v in totals.items()},
        "contingency_pct": contingency_pct,
        "total_capex_AUD": totals_with_contingency,
    }


# ─── OPEX Assessment ─────────────────────────────────────────────────────────────

def calculate_opex(flow_ML_d: float, energy_results: dict, chemical_results: dict,
                   selected_technologies: list) -> dict:
    """
    Estimate annual OPEX: energy + chemicals + maintenance + labour + membrane/media replacement.
    """
    annual_ML = flow_ML_d * 365

    energy_cost = energy_results["annual_cost_AUD"]["typical"]
    chemical_cost = chemical_results["total_annual_cost_AUD"]

    # Maintenance: 1.5–3% of CAPEX typical — estimated from unit rates
    capex_proxy = sum(
        CAPEX_REFERENCE_AUD_ML_d.get(t, {}).get("typical", 200_000) * min(flow_ML_d, 50)
        for t in selected_technologies
    )
    maintenance_cost = round(capex_proxy * 0.02, 0)

    # Labour: rule-of-thumb by scale
    if flow_ML_d < 5:
        labour_cost = 250_000
    elif flow_ML_d < 20:
        labour_cost = 500_000
    elif flow_ML_d < 100:
        labour_cost = 1_000_000
    else:
        labour_cost = 2_000_000

    # Membrane replacement (if applicable)
    membrane_techs = [t for t in selected_technologies if t in ["mf_uf", "nf", "ro"]]
    membrane_replacement = 0
    if membrane_techs:
        # ~15% of membrane CAPEX per year amortised over 10 years
        for mt in membrane_techs:
            ref = CAPEX_REFERENCE_AUD_ML_d.get(mt, {}).get("typical", 1_000_000)
            membrane_replacement += ref * min(flow_ML_d, 50) * 0.015

    # GAC/media replacement
    media_techs = [t for t in selected_technologies if t in ["gac", "bac"]]
    media_replacement = 0
    if media_techs:
        for mt in media_techs:
            ref = CAPEX_REFERENCE_AUD_ML_d.get(mt, {}).get("typical", 400_000)
            media_replacement += ref * min(flow_ML_d, 50) * 0.08  # ~12.5 yr life = 8%/yr

    total_opex = (
        energy_cost + chemical_cost + maintenance_cost +
        labour_cost + membrane_replacement + media_replacement
    )

    return {
        "energy_AUD": round(energy_cost, 0),
        "chemicals_AUD": round(chemical_cost, 0),
        "maintenance_AUD": round(maintenance_cost, 0),
        "labour_AUD": round(labour_cost, 0),
        "membrane_replacement_AUD": round(membrane_replacement, 0),
        "media_replacement_AUD": round(media_replacement, 0),
        "total_annual_opex_AUD": round(total_opex, 0),
        "unit_opex_AUD_ML": round(total_opex / annual_ML, 1) if annual_ML > 0 else 0,
    }


# ─── Lifecycle Cost (NPV) ─────────────────────────────────────────────────────────

def calculate_lifecycle_cost(capex_results: dict, opex_results: dict,
                              analysis_period: int = 30,
                              discount_rate_pct: float = 7.0,
                              opex_escalation_pct: float = 2.5) -> dict:
    """
    Calculate 30-year NPV of lifecycle costs (typical scenario).
    """
    capex = capex_results["total_capex_AUD"]["typical"]
    annual_opex = opex_results["total_annual_opex_AUD"]

    r = discount_rate_pct / 100
    g = opex_escalation_pct / 100

    # PV of growing annuity
    if abs(r - g) < 1e-6:
        pv_opex = annual_opex * analysis_period / (1 + r)
    else:
        pv_opex = annual_opex * (1 - ((1 + g) / (1 + r)) ** analysis_period) / (r - g)

    npv_total = capex + pv_opex

    # Unit cost (AUD/kL)
    # Estimate annual production from OPEX results context: need flow
    # Approximate from unit_opex_AUD_ML
    unit_opex_ML = opex_results.get("unit_opex_AUD_ML", 0)

    return {
        "capex_AUD": round(capex, 0),
        "pv_opex_AUD": round(pv_opex, 0),
        "npv_total_AUD": round(npv_total, 0),
        "analysis_period_years": analysis_period,
        "discount_rate_pct": discount_rate_pct,
        "opex_escalation_pct": opex_escalation_pct,
        "capex_fraction_pct": round(capex / npv_total * 100, 1) if npv_total > 0 else 0,
        "opex_fraction_pct": round(pv_opex / npv_total * 100, 1) if npv_total > 0 else 0,
    }


# ─── Risk Assessment ──────────────────────────────────────────────────────────────

def assess_risk(selected_technologies: list, source_water: dict, plant_type: str) -> dict:
    """
    Score implementation, operational, and regulatory risk for the treatment train.
    """
    risk_score_map = {"Low": 1, "Medium": 2, "High": 3}
    score_label_map = {1: "Low", 2: "Medium", 3: "High"}

    tech_risks = {}
    total_impl = total_oper = total_reg = 0
    count = 0

    for tech in selected_technologies:
        risk = TECHNOLOGY_RISK.get(tech, {"implementation": "Medium", "operational": "Medium", "regulatory": "Medium"})
        impl_score = risk_score_map[risk["implementation"]]
        oper_score = risk_score_map[risk["operational"]]
        reg_score = risk_score_map[risk["regulatory"]]

        tech_risks[tech] = {
            "label": TECHNOLOGIES[tech]["label"],
            "implementation": risk["implementation"],
            "operational": risk["operational"],
            "regulatory": risk["regulatory"],
            "composite_score": round((impl_score + oper_score + reg_score) / 3, 1),
        }

        total_impl += impl_score
        total_oper += oper_score
        total_reg += reg_score
        count += 1

    if count == 0:
        return {"technology_risks": {}, "overall": {}}

    avg_impl = total_impl / count
    avg_oper = total_oper / count
    avg_reg = total_reg / count
    overall_score = (avg_impl + avg_oper + avg_reg) / 3

    # Additional source water risk flags
    water_quality_risk_flags = []
    if source_water.get("turbidity_ntu", 5) > 50:
        water_quality_risk_flags.append("High turbidity events increase treatment burden and operational risk")
    if source_water.get("algal_cells_ml", 500) > 10000:
        water_quality_risk_flags.append("High algal counts present taste/odour and cyanotoxin risk")
    if source_water.get("toc_mg_l", 5) > 10:
        water_quality_risk_flags.append("High TOC elevates DBP formation risk requiring careful disinfection management")
    if source_water.get("tds_mg_l", 300) > 1500:
        water_quality_risk_flags.append("High TDS may require periodic membrane cleaning and increased antiscalant doses")

    return {
        "technology_risks": tech_risks,
        "overall": {
            "implementation_score": round(avg_impl, 1),
            "operational_score": round(avg_oper, 1),
            "regulatory_score": round(avg_reg, 1),
            "composite_score": round(overall_score, 1),
            "implementation_label": score_label_map[round(avg_impl)],
            "operational_label": score_label_map[round(avg_oper)],
            "regulatory_label": score_label_map[round(avg_reg)],
            "overall_label": score_label_map[round(overall_score)],
        },
        "water_quality_risk_flags": water_quality_risk_flags,
    }


# ─── Environmental Assessment ─────────────────────────────────────────────────────

def assess_environmental(flow_ML_d: float, selected_technologies: list,
                          energy_results: dict, chemical_results: dict) -> dict:
    """
    Estimate carbon footprint and key environmental indicators.
    """
    EMISSION_FACTOR_kg_CO2_kWh = 0.79  # Australia average grid (Scope 2)

    annual_energy_MWh = energy_results["annual_energy_MWh"]["typical"]
    annual_CO2_tonnes = annual_energy_MWh * EMISSION_FACTOR_kg_CO2_kWh

    # Chemical carbon proxies (kg CO2-e per kg chemical)
    chem_emission_factors = {
        "alum": 0.37,
        "pacl": 2.2,            # per kg Al₂O₃: the alum factor on an equal aluminium basis (alum is 17% Al₂O₃)
        "ferric_chloride": 0.84,
        "polymer": 3.0,
        "lime": 0.75,
        "chlorine": 1.8,
        "naocl": 1.5,
        "ammonia": 2.5,
        "caustic_soda": 1.1,
        "co2": 1.0,
        "h2o2": 1.8,
        "antiscalant": 3.5,
        "acid": 0.5,
    }

    chem_CO2 = 0
    for chem_key, chem_data in chemical_results["chemicals"].items():
        factor = chem_emission_factors.get(chem_key, 1.5)
        chem_CO2 += chem_data["annual_kg"] * factor / 1000  # tonnes

    total_CO2_tonnes = annual_CO2_tonnes + chem_CO2
    annual_ML = flow_ML_d * 365
    unit_CO2 = total_CO2_tonnes * 1000 / (annual_ML * 1000) if annual_ML > 0 else 0  # kg CO2/kL

    # Residuals generation
    residuals_flags = []
    if any(t in selected_technologies for t in ("coagulation_flocculation", "sedimentation", "densadeg", "actiflo")):
        residuals_flags.append("Coagulation sludge requiring thickening and dewatering for disposal")
    if any(t in selected_technologies for t in ["mf_uf", "nf", "ro"]):
        residuals_flags.append("Membrane backwash/cleaning waste requiring treatment or disposal")
    if any(t in selected_technologies for t in ["nf", "ro"]):
        residuals_flags.append("RO/NF concentrate requiring disposal — regulatory approval typically required")
    if "bac" in selected_technologies or "gac" in selected_technologies:
        residuals_flags.append("Spent GAC/BAC requiring reactivation or disposal")

    return {
        "annual_energy_CO2_tonnes": round(annual_CO2_tonnes, 0),
        "annual_chemical_CO2_tonnes": round(chem_CO2, 0),
        "total_annual_CO2_tonnes": round(total_CO2_tonnes, 0),
        "unit_CO2_kg_per_kL": round(unit_CO2, 3),
        "emission_factor_kg_CO2_kWh": EMISSION_FACTOR_kg_CO2_kWh,
        "residuals_considerations": residuals_flags,
    }


# ─── Regulatory Compliance ────────────────────────────────────────────────────────

def assess_regulatory_compliance(selected_technologies: list, treatment_performance: dict,
                                  plant_type: str) -> dict:
    """
    Assess regulatory compliance status for Australian ADWG context.
    """
    compliance_items = []
    issues = []

    # Check ADWG compliance from treatment performance
    for param, comp_data in treatment_performance.get("compliance", {}).items():
        status = "✓ Compliant" if comp_data["compliant"] else "✗ Exceedance"
        compliance_items.append({
            "parameter": param,
            "predicted": comp_data["predicted"],
            "guideline": comp_data["guideline"],
            "unit": comp_data["unit"],
            "type": comp_data["type"],
            "status": status,
            "compliant": comp_data["compliant"],
        })
        if not comp_data["compliant"]:
            issues.append(f"{param}: predicted {comp_data['predicted']} {comp_data['unit']} exceeds ADWG {comp_data['guideline']} {comp_data['unit']}")

    # Disinfection adequacy
    disinfection_ok = treatment_performance.get("disinfection_adequate", False)
    if not disinfection_ok:
        issues.append("No primary disinfection technology selected — ADWG requires demonstrated pathogen inactivation")

    # Special technology regulatory considerations
    regulatory_notes = []
    if "ro" in selected_technologies or "nf" in selected_technologies:
        regulatory_notes.append("RO/NF concentrate disposal requires environmental permit — engage regulator early")
    if "aop" in selected_technologies:
        regulatory_notes.append("AOP systems may require H₂O₂ residual monitoring at point of supply")
    if "ozonation" in selected_technologies:
        regulatory_notes.append("Ozone systems require bromate monitoring where bromide present in source water")
    if "chloramination" in selected_technologies:
        regulatory_notes.append("Chloramine residual must be maintained; nitrification monitoring in distribution required")
    if "brine_management" in selected_technologies:
        regulatory_notes.append("Brine/concentrate disposal to surface water or sewer requires works approval")

    overall_compliant = all(c["compliant"] for c in compliance_items) and disinfection_ok

    return {
        "compliance_items": compliance_items,
        "overall_compliant": overall_compliant,
        "issues": issues,
        "regulatory_notes": regulatory_notes,
        "framework": "Australian Drinking Water Guidelines (ADWG 2011, updated 2025)",
    }


def non_cost_mca_weights(weights: dict) -> dict:
    """Drop the lifecycle cost criterion and renormalise the rest to 1.0."""
    w = {k: v for k, v in (weights or {}).items() if k != "lifecycle_cost"}
    total = sum(w.values())
    return {k: v / total for k, v in w.items()} if total > 0 else w


def active_mca_weights(weights: dict = None) -> dict:
    """The weight set the score actually uses: without cost when costs are switched off."""
    from core.costing.cost_mode import costs_enabled
    weights = weights if weights is not None else MCA_DEFAULT_WEIGHTS
    return weights if costs_enabled() else non_cost_mca_weights(weights)


# ─── MCA Scoring ─────────────────────────────────────────────────────────────────

def _log_scale_score(value: float, best: float, worst: float) -> float:
    """100 at or below `best`, 0 at or above `worst`, logarithmic in between."""
    import math
    if value <= best:
        return 100.0
    if value >= worst:
        return 0.0
    return 100.0 * (math.log(worst) - math.log(value)) / (math.log(worst) - math.log(best))


def calculate_mca_score(treatment_performance: dict, lifecycle_cost: dict,
                         risk_results: dict, energy_results: dict,
                         environmental_results: dict, regulatory_results: dict,
                         weights: dict = None) -> dict:
    """
    Multi-criteria score (0–100) for the treatment train.
    """
    from core.costing.cost_mode import costs_enabled
    weights = active_mca_weights(weights)

    scores = {}

    # Water quality (0–100): based on compliance and predicted quality
    n_compliant = sum(1 for c in treatment_performance.get("compliance", {}).values() if c["compliant"])
    n_total = max(len(treatment_performance.get("compliance", {})), 1)
    disinfect_bonus = MCA_WQ_DISINFECTION_POINTS if treatment_performance.get("disinfection_adequate") else 0
    # Margin: how far each predicted value sits below its guideline (0 at the limit, 1 at zero).
    _margins = [max(0.0, min(1.0, 1.0 - c["predicted"] / c["guideline"]))
                for c in treatment_performance.get("compliance", {}).values()
                if c.get("guideline") and c.get("predicted") is not None]
    _margin = sum(_margins) / len(_margins) if _margins else 0.0
    scores["water_quality"] = min(100, (n_compliant / n_total) * MCA_WQ_COMPLIANCE_POINTS
                                  + _margin * MCA_WQ_MARGIN_POINTS + disinfect_bonus)

    # Lifecycle cost (0–100): lower cost = higher score; normalise against $500M NPV
    if costs_enabled():
        npv = lifecycle_cost.get("npv_total_AUD", 50_000_000)
        scores["lifecycle_cost"] = max(0, 100 - (npv / 500_000_000) * 100)

    # Risk (0–100): lower risk score = higher MCA score
    risk_score = risk_results.get("overall", {}).get("composite_score", 2)  # 1-3
    scores["risk"] = max(0, 100 - (risk_score - 1) * 50)

    # Energy (0–100): log scale between the best and worst practical values
    specific_energy = energy_results.get("specific_energy_kWh_ML", {}).get("typical", 400)
    scores["energy"] = _log_scale_score(specific_energy, MCA_ENERGY_BEST_KWH_ML, MCA_ENERGY_WORST_KWH_ML)

    # Environmental (0–100): lower CO2/kL = higher score, on the same kind of scale
    unit_CO2 = environmental_results.get("unit_CO2_kg_per_kL", 0.5)
    scores["environmental"] = _log_scale_score(unit_CO2, MCA_CO2_BEST_KG_KL, MCA_CO2_WORST_KG_KL)

    # Regulatory (0–100): compliance fraction
    comp_items = regulatory_results.get("compliance_items", [])
    n_reg_compliant = sum(1 for c in comp_items if c["compliant"])
    n_reg_total = max(len(comp_items), 1)
    scores["regulatory_compliance"] = (n_reg_compliant / n_reg_total) * 100

    # Weighted total
    total = sum(scores.get(k, 0) * v for k, v in weights.items())
    total = min(100, max(0, total))

    return {
        "scores": {k: round(v, 1) for k, v in scores.items()},
        "weights": weights,
        "total_score": round(total, 1),
    }


# ─── Master Analysis Runner ───────────────────────────────────────────────────────

def run_full_analysis(inputs: dict) -> dict:
    """
    Run complete AquaPoint analysis for a given set of inputs.
    Returns structured results across all analysis layers.
    """
    plant_type = inputs["plant_type"]
    flow_ML_d = inputs["flow_ML_d"]
    source_water = inputs["source_water"]
    selected_technologies = inputs["selected_technologies"]
    lifecycle_params = inputs.get("lifecycle_params", {})
    electricity_cost = inputs.get("electricity_cost_AUD_kWh", ELECTRICITY_COST_AUD_kWh)
    mca_weights = inputs.get("mca_weights", MCA_DEFAULT_WEIGHTS)
    contingency_pct = lifecycle_params.get("capex_contingency_pct", LIFECYCLE_DEFAULTS["capex_contingency_pct"])
    analysis_period = lifecycle_params.get("analysis_period_years", LIFECYCLE_DEFAULTS["analysis_period_years"])
    discount_rate = lifecycle_params.get("discount_rate_pct", LIFECYCLE_DEFAULTS["discount_rate_pct"])
    escalation = lifecycle_params.get("opex_escalation_pct", LIFECYCLE_DEFAULTS["opex_escalation_pct"])

    results = {}

    # 1. Feasibility
    results["feasibility"] = screen_technology_feasibility(
        plant_type, flow_ML_d, source_water, selected_technologies
    )

    # 2. Treatment Performance & Water Quality
    results["treatment_performance"] = assess_treatment_performance(
        source_water, selected_technologies, manganese_target_ug_l=inputs.get("manganese_target_ug_l"),
        manganese_operating=inputs.get("manganese_operating"))

    # 3. Energy
    results["energy"] = calculate_energy(plant_type, flow_ML_d, selected_technologies, electricity_cost)

    # 4. Chemical Use
    coagulant = inputs.get("coagulant", "alum")
    results["chemical_use"] = calculate_chemical_use(flow_ML_d, selected_technologies, source_water, coagulant)
    results["coagulant"] = coagulant

    # 5. CAPEX
    results["capex"] = calculate_capex(flow_ML_d, selected_technologies, contingency_pct)

    # 6. OPEX
    results["opex"] = calculate_opex(flow_ML_d, results["energy"], results["chemical_use"], selected_technologies)

    # 7. Lifecycle Cost
    results["lifecycle_cost"] = calculate_lifecycle_cost(
        results["capex"], results["opex"], analysis_period, discount_rate, escalation
    )

    # 8. Risk
    results["risk"] = assess_risk(selected_technologies, source_water, plant_type)

    # 9. Environmental
    results["environmental"] = assess_environmental(
        flow_ML_d, selected_technologies, results["energy"], results["chemical_use"]
    )

    # 10. Regulatory Compliance
    results["regulatory"] = assess_regulatory_compliance(
        selected_technologies, results["treatment_performance"], plant_type
    )

    # 10a. Health-based targets: log reduction for the train, where the ADWG source category is given
    results["lrv"] = None
    _cat = inputs.get("adwg_source_category")
    if _cat in (1, 2, 3, 4):
        from .reasoning.lrv import calculate_lrv, ADWG_SOURCE_CATEGORY_LRV, lrv_summary
        _lrv = calculate_lrv(list(selected_technologies), dict(ADWG_SOURCE_CATEGORY_LRV[_cat]), framework="adwg",
                             filter_monitoring=inputs.get("filter_turbidity_monitoring", "individual_online"))
        results["lrv"] = lrv_summary(_lrv, _cat)
        if results["lrv"]["shortfalls"]:
            results["regulatory"]["overall_compliant"] = False
            results["regulatory"].setdefault("issues", []).extend(results["lrv"]["shortfalls"])
            results["risk"].setdefault("water_quality_risk_flags", []).extend(results["lrv"]["shortfalls"])
        from .reasoning.lrv import filtration_credit_condition
        _cond = filtration_credit_condition(
            list(selected_technologies), dict(ADWG_SOURCE_CATEGORY_LRV[_cat]),
            inputs.get("filter_turbidity_monitoring", "individual_online"),
            results["treatment_performance"].get("filtered_turbidity_ntu"), _cat)
        results["lrv"]["condition"] = _cond
        if _cond:
            results["regulatory"].setdefault("issues", []).append(_cond["message"])
            results["risk"].setdefault("water_quality_risk_flags", []).append(_cond["message"])

    for _note in results["treatment_performance"].get("advisories", []):
        results["regulatory"].setdefault("issues", []).append(_note)
        results["risk"].setdefault("water_quality_risk_flags", []).append(_note)

    # 10b. Filter capacity: can the filters carry the solids at the flow required?
    try:
        from .filter_capacity import assess_filter_capacity
        results["filter_capacity"] = assess_filter_capacity(inputs, results)
    except Exception as e:                                   # the check must never stop the analysis
        results["filter_capacity"] = None
        results["filter_capacity_error"] = str(e)
    _cap = results.get("filter_capacity")
    if _cap and _cap.get("status") == "output limited":
        results["risk"].setdefault("water_quality_risk_flags", []).append(_cap["summary"])

    # 10c. Residuals: what the washes and sludge of this train need for no discharge
    try:
        from .residuals_balance import residuals_from_analysis
        results["residuals_balance"] = residuals_from_analysis(inputs, results)
    except Exception as e:                                   # the check must never stop the analysis
        results["residuals_balance"] = None
        results["residuals_balance_error"] = str(e)

    # 11. MCA Score
    results["mca"] = calculate_mca_score(
        results["treatment_performance"],
        results["lifecycle_cost"],
        results["risk"],
        results["energy"],
        results["environmental"],
        results["regulatory"],
        mca_weights,
    )

    # 11a. A train that cannot deliver the flow is not scored as if it could: the score is
    #      scaled by the share of the required flow the filters can deliver.
    results["mca"]["score_before_capacity"] = results["mca"]["total_score"]
    results["mca"]["demand_met_pct"] = 100.0
    if _cap and _cap.get("status") == "output limited":
        _met = float(_cap.get("demand_met_pct") or 0.0)
        results["mca"]["demand_met_pct"] = _met
        results["mca"]["total_score"] = round(results["mca"]["total_score"] * _met / 100.0, 1)
        results["mca"]["capacity_note"] = (
            f"Score scaled to {_met:.0f}% of {results['mca']['score_before_capacity']:.1f}: the filters deliver "
            f"{_cap['net_output_ML_d']:,.0f} of the {_cap['demand_ML_d']:,.0f} ML/d required.")

    # 12. Unpriced quantities (capital scope and annual operating quantities)
    from .quantities import build_quantities
    results["quantities"] = build_quantities(inputs, results)

    # 13. Bill of quantities: units sized from stated design rates (engine/boq.py)
    try:
        from .boq import build_dw_boq
        results["boq"] = build_dw_boq(inputs, results, title=inputs.get("project_name") or "AquaPoint treatment train")
    except Exception as e:                       # the BoQ must never stop the analysis
        results["boq"] = None
        results["boq_error"] = str(e)

    return results
