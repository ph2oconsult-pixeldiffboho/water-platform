"""
The register of AquaPoint's values: every guideline value, credit, removal fraction,
sizing rule, score and weight the engine uses, read from the code that uses it.

    python -m apps.drinking_water_app.engine.basis_register            print the register
    python -m apps.drinking_water_app.engine.basis_register --write    write it to docs/

The register is generated, never typed, so it cannot disagree with the engine. A test
fails if the copy in docs/ is not the one this module produces.

Each row carries where the value comes from:

    guideline       a published guideline or regulation, named in the row
    stoichiometry   follows from the chemistry
    standard        a standard water works design value or formula, not specific to any plant
    planning value  an engineering judgement held in the tool, with no cited source
    score           a judgement score on a 1 to 10 scale, with no cited source
    weight          how scores are combined; a choice, not a measurement
"""
from dataclasses import fields
from pathlib import Path
from typing import List, Tuple

REGISTER_PATH = Path(__file__).resolve().parents[3] / "docs" / "domain_engineering_notes" / "aquapoint_values_register.md"

Row = Tuple[str, str, str, str]            # item, value, basis, source

GUIDELINE_HBT = "guideline: process credits for ADWG health-based targets (NSW Health, assessing treatment performance)"
PLANNING = "planning value"
SCORE = "score"
WEIGHT = "weight"
STANDARD = "standard"
STOICH = "stoichiometry"


def _fmt(v) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, (tuple, list)):
        return ", ".join(_fmt(x) for x in v)
    if isinstance(v, dict):
        return "; ".join(f"{k} {_fmt(x)}" for k, x in v.items())
    return str(v)


def sections() -> List[Tuple[str, str, List[Row]]]:
    """(title, where it lives in the code, rows)."""
    from . import constants as K
    from . import calculations as C
    from .boq import DWBasis
    from .solids import SolidsBasis
    from .filter_capacity import CapacityBasis
    from .reasoning import lrv as L
    from .reasoning import scorer as S
    from .reasoning import archetypes as A

    out: List[Tuple[str, str, List[Row]]] = []

    # 1. health-based targets
    rows: List[Row] = []
    for cat, req in L.ADWG_SOURCE_CATEGORY_LRV.items():
        rows.append((f"Required log reduction, {L.ADWG_SOURCE_CATEGORY_LABEL[cat]}",
                     f"protozoa {req['protozoa']:g}, virus {req['virus']:g}, bacteria {req['bacteria']:g}",
                     "log", "guideline: ADWG Appendix 3, source water categories"))
    for proc, val in L.ADWG_PROCESS_CREDITS.items():
        if isinstance(val, dict):
            for mon, c in val.items():
                rows.append((f"Credit, {proc.replace('_', ' ')}, {mon.replace('_', ' ')} monitoring",
                             f"protozoa {c[0]:g}, virus {c[1]:g}, bacteria {c[2]:g}", "log", GUIDELINE_HBT))
        else:
            src = GUIDELINE_HBT + ("; virus credit on the adenovirus basis of US EPA 40 CFR 141.720"
                                   if proc == "uv_disinfection" else "")
            rows.append((f"Credit, {proc.replace('_', ' ')}", f"protozoa {val[0]:g}, virus {val[1]:g}, bacteria {val[2]:g}",
                         "log", src))
    rows.append(("Filtered water turbidity target the filtration credit depends on", _fmt(L.ADWG_FILTERED_TURBIDITY_NTU),
                 "NTU", GUIDELINE_HBT))
    rows.append(("Filtered water turbidity critical limit", _fmt(L.ADWG_FILTERED_TURBIDITY_CRITICAL_NTU), "NTU", GUIDELINE_HBT))
    rows.append(("Most log reduction given to one process unit", _fmt(L.MAX_LRV_PER_PROCESS), "log", GUIDELINE_HBT))
    out.append(("Health-based targets", "engine/reasoning/lrv.py", rows))

    # 2. barrier credit ranges outside the ADWG basis
    rows = []
    for barrier, cred in L.LRV_BARRIER_CREDITS.items():
        rows.append((f"Barrier credit range, {barrier.replace('_', ' ')}",
                     "; ".join(f"{p} {cred[p][0]:g} to {cred[p][1]:g}" for p in ("protozoa", "virus", "bacteria") if p in cred),
                     "log", PLANNING + " (used where no ADWG source category is set)"))
    out.append(("Barrier credit ranges (no source category set)", "engine/reasoning/lrv.py", rows))

    # 3. treated water guidelines and manganese
    rows = []
    for param, g in K.ADWG_GUIDELINES.items():
        value = (f"{g['limit_low']:g} to {g['limit_high']:g}" if "limit_low" in g else
                 "none" if g.get("limit") is None else f"{g['limit']:g}")
        if g.get("aesthetic_limit") is not None:
            value += f" (aesthetic {g['aesthetic_limit']:g})"
        rows.append((f"Treated water guideline, {param}", value, f"{g['unit']}, {g['type']}", "guideline: ADWG"))
    for limit, key, label in K.MANGANESE_TARGET_LADDER_UG_L:
        rows.append((f"Manganese target: {label}", _fmt(limit), "ug/L",
                     "guideline: ADWG manganese fact sheet (2025)" if key in ("health", "aesthetic") else PLANNING))
    rows.append(("Manganese target used where none is chosen", _fmt(K.MANGANESE_DEFAULT_TARGET_UG_L), "ug/L", PLANNING))
    for k, v in K.MANGANESE_COATED_MEDIA.items():
        rows.append((f"Coated media: {k}", _fmt(v), "", PLANNING))
    rows.append(("Steps counted as manganese oxidation", _fmt(K.MANGANESE_OXIDATION_STEPS), "", PLANNING))
    for k, v in K.COAGULATION_OF_COLOUR.items():
        rows.append((f"Coagulation of colour: {k}", _fmt(v), "", PLANNING))
    out.append(("Treated water guidelines and manganese", "engine/constants.py", rows))

    # 4. removal fractions
    rows = []
    for tech, eff in C.REMOVAL_EFFICACY.items():
        for param, frac in eff.items():
            rows.append((f"Removal by {tech}: {param}", _fmt(frac), "fraction", PLANNING))
    for tech, frac in C.IRON_REMOVAL.items():
        rows.append((f"Iron removal by {tech}", _fmt(frac), "fraction", PLANNING))
    rows.append(("Algal cell count above which settling clarifiers are not used", f"{C.HIGH_RATE_CLARIFIER_ALGAE_LIMIT:,}",
                 "cells/mL", PLANNING))
    out.append(("Removal fractions (treated water prediction)", "engine/calculations.py", rows))

    # 5. energy and chemicals
    rows = []
    for tech, e in C.TECH_ENERGY_KWH_ML.items():
        rows.append((f"Specific energy, {tech}", f"{e['low']:g} / {e['typical']:g} / {e['high']:g}",
                     "kWh/ML low / typical / high", PLANNING))
    for chem, d in K.CHEMICAL_DOSES_mg_L.items():
        rows.append((f"Dose, {chem}", f"{d['low']:g} / {d['typical']:g} / {d['high']:g}", "mg/L low / typical / high", PLANNING))
    out.append(("Energy and chemical doses", "engine/calculations.py, engine/constants.py", rows))

    # 6. solids and filter capacity
    rows = []
    stoich = {"iron_factor", "manganese_factor", "pacl_factor"}
    for f in fields(SolidsBasis):
        rows.append((f"Solids: {f.name}", _fmt(f.default), "", STOICH if f.name in stoich else
                     STANDARD + ": water works sludge production formula" if f.name in ("solids_per_ntu", "solids_per_hu", "alum_factor", "ferric_factor")
                     else PLANNING))
    cb = CapacityBasis()
    for f in fields(CapacityBasis):
        rows.append((f"Filter capacity: {f.name}", _fmt(getattr(cb, f.name)), "", PLANNING))
    from .residuals_balance import ResidualsBasis
    rb = ResidualsBasis()
    for f in fields(ResidualsBasis):
        rows.append((f"Residuals balance: {f.name}", _fmt(getattr(rb, f.name)), "", PLANNING))
    out.append(("Solids production, filter capacity and residuals balance",
                "engine/solids.py, engine/filter_capacity.py, engine/residuals_balance.py", rows))

    # 7. sizing rules
    rows = [(f"Sizing: {f.name}", _fmt(f.default), "", STANDARD + " sizing rule, editable") for f in fields(DWBasis)]
    from . import boq as Q
    from core.boq.boq import CivilBasis as _CB
    _cb = _CB(wall_thickness_user_m=0.0, slab_thickness_user_m=0.0)
    for _n in ("wall_thickness_per_m_height", "wall_thickness_min_m", "slab_thickness_per_m_height", "slab_thickness_min_m",
               "circular_floor_base_m", "circular_floor_per_m_diameter"):
        rows.append((f"Structural sections: {_n}", _fmt(getattr(_cb, _n)), "m", PLANNING))
    for text, pct, _of in Q.ADD_ON_ALLOWANCES:
        rows.append((f"Allowance for work not measured: {text}", _fmt(float(pct)), "% of measured works", PLANNING))
    rows.append(("Power factor correction", _fmt(Q.PFC_KVAR_PER_KW), "kVAr per kW of duty motor load", PLANNING))
    rows.append(("Uninterruptible power supply, control and instruments", _fmt(Q.UPS_KVA), "kVA", PLANNING))
    out.append(("Sizing rules for the bill of quantities", "engine/boq.py (DWBasis)", rows))

    # 8. option scores
    rows = []
    for name, table in (("variability robustness", S.VARIABILITY_ROBUSTNESS), ("event response", S.EVENT_RESPONSE),
                        ("barrier redundancy", S.BARRIER_REDUNDANCY), ("capital (used only with costs on)", S.CAPEX_SCORES),
                        ("expandability", S.EXPANDABILITY_SCORES), ("delivery risk", S.DELIVERY_RISK_SCORES)):
        for key in sorted(table):
            rows.append((f"Option {key} ({A.ARCHETYPES[key]['label']}): {name}", _fmt(table[key]), "1 to 10", SCORE))
    for key in sorted(A.ARCHETYPES):
        a = A.ARCHETYPES[key]
        rows.append((f"Option {key} ({a['label']}): classes", f"energy {a.get('energy_class')}, chemical {a.get('chemical_class')}, "
                     f"footprint {a.get('footprint_class')}", "class", SCORE))
    for name, table in (("Energy class score", S.ENERGY_SCORES), ("Chemical class score", S.CHEMICAL_SCORES),
                        ("Footprint class score", S.FOOTPRINT_SCORES), ("Residuals complexity score", S.RESIDUALS_SCORES)):
        rows.append((name, _fmt(table), "1 to 10", SCORE))
    for (load, driver), (var, event) in S.DAF_FIT.items():
        rows.append((f"DAF source fit, solids load {load}, flotation driver {'present' if driver else 'absent'}",
                     f"variability {var}, event response {event}", "1 to 10", SCORE))
    for name, v, unit in (("DAF turbidity comfort level (95th percentile)", S.DAF_TURBIDITY_COMFORT_NTU, "NTU"),
                          ("DAF turbidity limit (95th percentile)", S.DAF_TURBIDITY_LIMIT_NTU, "NTU"),
                          ("Colour that counts as a flotation driver", S.DAF_COLOUR_DRIVER_HU, "HU"),
                          ("TOC that counts as a flotation driver", S.DAF_TOC_DRIVER_MG_L, "mg/L"),
                          ("Algal cell limit for Densadeg and Actiflo", S.HIGH_RATE_CLARIFIER_ALGAE_LIMIT, "cells/mL"),
                          ("DAF building footprint penalty", S.DAF_BUILDING_FOOTPRINT_PENALTY, "points"),
                          ("DAFF combined structure credit", S.DAFF_COMBINED_STRUCTURE_CREDIT, "points"),
                          ("DAFF event response penalty off a normal solids load", S.DAFF_EVENT_PENALTY, "points"),
                          ("Softening residuals penalty", S.SOFTENING_RESIDUALS_PENALTY, "points")):
        rows.append((name, f"{v:,}" if isinstance(v, int) and v > 999 else _fmt(v), unit, PLANNING))
    out.append(("Option scores (source water reasoning)", "engine/reasoning/scorer.py, archetypes.py", rows))

    # 9. weights
    rows = []
    for name, table in (("Tier 2 (performance) weights", S.TIER2_WEIGHTS), ("Tier 3 (resources) weights", S.TIER3_WEIGHTS),
                        ("Tier 4 (delivery) weights", S.TIER4_WEIGHTS), ("Overall weights", S.OVERALL_WEIGHTS),
                        ("Recommendation strength thresholds", S.STRENGTH_THRESHOLDS),
                        ("Train score weights (cost dropped and the rest rescaled when costs are off)", K.MCA_DEFAULT_WEIGHTS)):
        rows.append((name, _fmt(table), "", WEIGHT))
    for name, v, unit in (("Train score: energy that scores 100", K.MCA_ENERGY_BEST_KWH_ML, "kWh/ML"),
                          ("Train score: energy that scores 0", K.MCA_ENERGY_WORST_KWH_ML, "kWh/ML"),
                          ("Train score: carbon that scores 100", K.MCA_CO2_BEST_KG_KL, "kg CO2-e/kL"),
                          ("Train score: carbon that scores 0", K.MCA_CO2_WORST_KG_KL, "kg CO2-e/kL"),
                          ("Train score: water quality points for compliance", K.MCA_WQ_COMPLIANCE_POINTS, "points"),
                          ("Train score: water quality points for margin", K.MCA_WQ_MARGIN_POINTS, "points"),
                          ("Train score: water quality points for disinfection", K.MCA_WQ_DISINFECTION_POINTS, "points")):
        rows.append((name, _fmt(v), unit, WEIGHT))
    out.append(("Weights and scales", "engine/reasoning/scorer.py, engine/constants.py", rows))
    return out


def render() -> str:
    secs = sections()
    n = sum(len(r) for _t, _w, r in secs)
    lines = [
        "# AquaPoint values register",
        "",
        "Generated from the engine by `apps/drinking_water_app/engine/basis_register.py`. Do not edit by hand:",
        "run `python -m apps.drinking_water_app.engine.basis_register --write`. A test fails if this file and the",
        "engine disagree.",
        "",
        f"{n} values in {len(secs)} groups. The basis of calculation document explains how they are used.",
        "",
        "Source column: **guideline** is a published guideline, named; **stoichiometry** follows from the chemistry;",
        "**standard** is a standard water works value, not specific to any plant; **planning value** is an engineering",
        "judgement with no cited source; **score** is a judgement score; **weight** is a choice of how scores combine.",
        "",
    ]
    counts = {}
    for _t, _w, rows in secs:
        for r in rows:
            kind = r[3].split(":")[0].split(" (")[0].split(" sizing")[0]
            counts[kind] = counts.get(kind, 0) + 1
    lines += ["| Source | Values |", "|---|---|"] + [f"| {k} | {v} |" for k, v in sorted(counts.items())] + [""]
    for title, where, rows in secs:
        lines += [f"## {title}", "", f"Code: `{where}`", "", "| Item | Value | Unit or scale | Source |", "|---|---|---|---|"]
        lines += [f"| {i} | {v} | {u} | {s} |".replace("\n", " ") for i, v, u, s in rows]
        lines.append("")
    return "\n".join(lines)


EXAMPLE_INPUTS = {
    "plant_type": "conventional", "flow_ML_d": 50.0, "peak_factor": 1.0, "coagulant": "alum", "project_name": "worked example",
    "adwg_source_category": 3,
    "source_water": {"turbidity_ntu": 10.0, "toc_mg_l": 8.0, "tds_mg_l": 120, "hardness_mg_l": 40, "iron_mg_l": 1.0,
                     "manganese_mg_l": 0.15, "manganese_soluble_mg_l": 0.03, "colour_hu": 30, "algal_cells_ml": 60000},
    "selected_technologies": ["coagulation_flocculation", "daf", "rapid_gravity_filtration", "uv_disinfection",
                              "chlorination", "sludge_thickening"],
}
EXAMPLE_START, EXAMPLE_END = "<!-- worked example: generated, do not edit -->", "<!-- end worked example -->"


def worked_example() -> str:
    """One train followed through the engine, with the hand calculation beside each engine result."""
    import copy
    from core.costing.cost_mode import set_costs_enabled
    from . import run_full_analysis
    from . import calculations as C
    from .boq import DWBasis
    from .solids import SolidsBasis
    from .filter_capacity import CapacityBasis
    set_costs_enabled(False)                 # the example is on the default, no-cost basis whatever the environment
    try:
        inp = copy.deepcopy(EXAMPLE_INPUTS)
        r = run_full_analysis(copy.deepcopy(inp))
    finally:
        set_costs_enabled(None)
    sw, techs = inp["source_water"], inp["selected_technologies"]
    tp, cap, lrv = r["treatment_performance"], r["filter_capacity"], r["lrv"]
    chems = r["chemical_use"]["chemicals"]
    b, sb, cb = DWBasis(), SolidsBasis(), CapacityBasis()
    qh = inp["flow_ML_d"] * inp["peak_factor"] * 1000 / 24
    L = [EXAMPLE_START, "",
         f"Inputs: {inp['flow_ML_d']:g} ML/d, peak factor {inp['peak_factor']:g}, alum, ADWG source category {inp['adwg_source_category']}. "
         f"Raw water: turbidity {sw['turbidity_ntu']:g} NTU, colour {sw['colour_hu']:g} HU, TOC {sw['toc_mg_l']:g} mg/L, iron {sw['iron_mg_l']:g} mg/L, "
         f"manganese {sw['manganese_mg_l'] * 1000:g} ug/L of which {sw['manganese_soluble_mg_l'] * 1000:g} ug/L dissolved, "
         f"{sw['algal_cells_ml']:,} algal cells/mL. Train: " + ", ".join(t.replace("_", " ") for t in techs) + ".", ""]

    # turbidity, step by step
    steps, v = [], sw["turbidity_ntu"]
    for t in techs:
        f = C.REMOVAL_EFFICACY.get(t, {}).get("turbidity_ntu")
        if f:
            v *= (1 - f); steps.append(f"{t.replace('_', ' ')} removes {f:.0%}, leaving {v:.3g}")
    L += ["**Treated turbidity.** " + f"{sw['turbidity_ntu']:g} NTU; " + "; ".join(steps)
          + f". Engine: {tp['predicted_quality']['turbidity_ntu']:g} NTU (filtered water {tp['filtered_turbidity_ntu']:g} NTU).", ""]

    # chemical doses and solids
    alum = chems["alum"]["dose_mg_L"]; poly = chems["polymer"]["dose_mg_L"]
    parts = cap["solids_breakdown_mg_l"]
    from .constants import CHEMICAL_DOSES_mg_L
    from .constants import CHEMICAL_DOSES_mg_L, COAGULATION_OF_COLOUR as CC
    from .calculations import coagulant_dose_for_colour
    typ = CHEMICAL_DOSES_mg_L['alum']['typical'] * (1.3 if sw['turbidity_ntu'] > 20 else 1.0)
    cd = coagulant_dose_for_colour("alum", sw['colour_hu'], sw['turbidity_ntu'], typ)
    L += [f"**Coagulant dose.** The dose follows raw colour: {CC['base_al_mg_l']:g} + {CC['al_mg_l_per_hazen']:g} x {sw['colour_hu']:g} HU = "
          f"{cd['metal_mg_l']:.2f} mg/L as aluminium, which is {cd['colour_dose']:.1f} mg/L of alum at {CC['metal_fraction']['alum'] * 100:g}% aluminium. "
          f"Floor for turbid water at {sw['turbidity_ntu']:g} NTU: {cd['turbidity_floor']:.1f} mg/L. The larger applies. "
          f"Engine: alum {alum:g} mg/L, polymer {poly:g} mg/L.", "",
          "**Solids produced.** "
          f"turbidity {sw['turbidity_ntu']:g} x {sb.solids_per_ntu:g} = {sw['turbidity_ntu'] * sb.solids_per_ntu:.2f}; "
          f"colour {sw['colour_hu']:g} x {sb.solids_per_hu:g} = {sw['colour_hu'] * sb.solids_per_hu:.2f}; "
          f"alum {alum:g} x {sb.alum_factor:g} = {alum * sb.alum_factor:.2f}; polymer {poly:g} x {sb.polymer_factor:g} = {poly * sb.polymer_factor:.2f}; "
          f"iron {sw['iron_mg_l']:g} x {sb.iron_factor:g} = {sw['iron_mg_l'] * sb.iron_factor:.2f}; "
          f"manganese {sw['manganese_mg_l']:g} x {sb.manganese_factor:g} = {sw['manganese_mg_l'] * sb.manganese_factor:.2f}; "
          f"algae {sw['algal_cells_ml']:,} x {sb.algae_pg_per_cell:g} pg = {sw['algal_cells_ml'] * sb.algae_pg_per_cell * 1e-6:.2f}. "
          f"Sum, engine: {cap['solids_total_mg_l']:g} mg/L (" + ", ".join(f"{k.lower()} {v:g}" for k, v in parts.items()) + ").", ""]

    # filters and capacity
    area_req = qh / b.rgf_rate_m_h
    L += [f"**Solids reaching the filters.** {cb.clarifier_carryover['daf']:.0%} passes DAF: {cap['solids_total_mg_l']:g} x "
          f"{cb.clarifier_carryover['daf']:g} = {cap['solids_total_mg_l'] * cb.clarifier_carryover['daf']:.2f}. Engine: {cap['solids_to_filters_mg_l']:g} mg/L.", "",
          f"**Filters.** {qh:,.0f} m3/h at {b.rgf_rate_m_h:g} m/h needs {area_req:.0f} m2 with one filter out; cells up to {b.rgf_max_cell_m2:g} m2, "
          f"at least {b.rgf_min_filters}. Engine: {cap['filters']['number']} filters of {cap['filters']['area_m2']:g} m2, "
          f"running at {cap['filtration_rate_m_h']:g} m/h with all in service.", "",
          f"**Filter capacity.** Forward solids model run length {cap['run_h']:g} h (ended by {cap.get('run_limit')}); "
          f"runs are ended at {cb.longest_run_h:g} h at the latest, so the run as operated is {cap['scheduled_run_h']:g} h. Washes: "
          f"{cap['filters']['number']} x 24 / ({cap['scheduled_run_h']:g} + {cb.wash_minutes_offline / 60:g}) = "
          f"{cap['filters']['number'] * 24 / (cap['scheduled_run_h'] + cb.wash_minutes_offline / 60):.2f} a day on average, "
          f"taken as {cap['backwashes_needed_per_day']:g} whole washes a day against a capacity of "
          f"{cap['backwash_capacity_per_day']:g}. Wash water {cap['backwashes_taken_per_day']:g} x {cap['backwash_volume_m3']:g} m³ = "
          f"{cap['wash_water_ML_d']:g} ML/d, {cap['washwater_pct']:g}% of the {cap['gross_filtered_ML_d']:g} ML/d filtered. "
          f"Engine: {cap['status']}, {cap['net_output_ML_d']:g} ML/d delivered ({cap['demand_met_pct']:g}% of demand).", ""]

    # manganese
    rem, lad = tp["manganese_removal"], tp["manganese_ladder"]
    frac = 1.0
    for t in techs:
        frac *= 1 - C.REMOVAL_EFFICACY.get(t, {}).get("manganese_mg_l", 0.0)
    turb_left = tp["predicted_quality"]["turbidity_ntu"] / sw["turbidity_ntu"]
    sol, part = sw["manganese_soluble_mg_l"] * 1000, (sw["manganese_mg_l"] - sw["manganese_soluble_mg_l"]) * 1000
    L += [f"**Manganese ({rem['mode']}).** Dissolved {sol:g} ug/L x {frac:g} left by the train's removal fractions = {sol * frac:.2f}; "
          f"particulate {part:g} ug/L x {min(frac, turb_left):.3g} (the turbidity fraction left) = {part * min(frac, turb_left):.2f}. "
          f"Engine: {lad['predicted_ug_l']:g} ug/L. Lowest target met: {lad['lowest_rung_met']['limit_ug_l']:g} ug/L "
          f"({lad['lowest_rung_met']['label'].lower()}).", ""]

    # log reduction
    L += ["**Log reduction.** " + "; ".join(
            f"{x['barrier']} {x['protozoa'][1]:g}/{x['virus'][1]:g}/{x['bacteria'][1]:g}" for x in lrv["barriers"])
          + " (protozoa/virus/bacteria). Engine total: "
          f"{lrv['credited_high']['protozoa']:g}/{lrv['credited_high']['virus']:g}/{lrv['credited_high']['bacteria']:g} against "
          f"{lrv['required']['protozoa']:g}/{lrv['required']['virus']:g}/{lrv['required']['bacteria']:g} required: "
          f"{'met' if lrv['meets'] else 'not met'}. Filtration credit condition: "
          + ("none, filtered water is inside 0.2 NTU." if not lrv["condition"] else lrv["condition"]["message"]), ""]

    # energy and score
    e = r["energy"]["specific_energy_kWh_ML"]["typical"]
    L += ["**Energy.** " + " + ".join(f"{C.TECH_ENERGY_KWH_ML[t]['typical']:g}" for t in techs) + f" = {e:g} kWh/ML. Engine: {e:g} kWh/ML.", "",
          "**Train score.** " + "; ".join(f"{k.replace('_', ' ')} {v:g} x {r['mca']['weights'][k]:.3f}" for k, v in r["mca"]["scores"].items()
                                           if k in r["mca"]["weights"])
          + f". Engine: {r['mca']['total_score']:g} of 100.", "", EXAMPLE_END]
    return "\n".join(L)


BASIS_PATH = REGISTER_PATH.with_name("aquapoint_basis_of_calculation.md")


def basis_with_example(text: str) -> str:
    """The basis document with its worked example block replaced by the one the engine produces now."""
    i, j = text.index(EXAMPLE_START), text.index(EXAMPLE_END) + len(EXAMPLE_END)
    return text[:i] + worked_example() + text[j:]


if __name__ == "__main__":
    import logging
    import sys
    logging.disable(logging.CRITICAL)
    text = render()
    if "--write" in sys.argv:
        REGISTER_PATH.write_text(text)
        BASIS_PATH.write_text(basis_with_example(BASIS_PATH.read_text()))
        print(f"wrote {REGISTER_PATH.name} and the worked example in {BASIS_PATH.name}")
    else:
        print(text)
