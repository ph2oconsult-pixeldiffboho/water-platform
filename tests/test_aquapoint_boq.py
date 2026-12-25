"""
AquaPoint bill of quantities: unit sizing from stated design rates, hand-checked.

Reference case: conventional train, 10 ML/d average, peak factor 1.5 (design 15 ML/d = 625 m³/h),
turbidity 5 NTU, alum.
"""
import logging
import math
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from core.boq import boq_to_csv, boqs_to_xlsx
from apps.drinking_water_app.engine import run_full_analysis
from apps.drinking_water_app.engine.boq import build_dw_boq, DWBasis, ro_feed_bar, EXCLUSIONS
from apps.drinking_water_app.engine.constants import TECHNOLOGIES

SW = {"turbidity_ntu": 5, "toc_mg_l": 5, "tds_mg_l": 300, "hardness_mg_l": 150,
      "iron_mg_l": 0.1, "manganese_mg_l": 0.02, "colour_hu": 10, "algal_cells_ml": 500}
TRAIN = ["screening", "coagulation_flocculation", "sedimentation", "rapid_gravity_filtration",
         "uv_disinfection", "chlorination", "sludge_thickening"]
CURRENCY = re.compile(r"\$|AUD|CAPEX|OPEX|NPV|\bcost", re.I)


def _case(techs=TRAIN, flow=10.0, pf=1.5, **sw):
    inp = {"plant_type": "conventional", "flow_ML_d": flow, "source_water": dict(SW, **sw),
           "selected_technologies": list(techs), "coagulant": "alum", "peak_factor": pf}
    res = run_full_analysis(dict(inp))
    return inp, res, res["boq"]


def _q(boq, text, section=None):
    i = boq.find(text, section)
    assert i is not None, text
    return i.quantity


def test_boq_is_part_of_the_analysis_and_has_all_sections():
    _, res, boq = _case()
    assert boq is not None and "boq_error" not in res
    for s in "ABCDEFG":
        assert boq.section(s), s
    assert len(boq.section("G")) == len(EXCLUSIONS) + 5          # the exclusions, and five typical allowances


def test_design_flow():
    _, _, boq = _case()
    assert _q(boq, "Design flow", "A") == 15.0
    assert abs(boq.section("A")[2].quantity - 625.0) < 1e-6


def test_coagulation_and_clarification_sizing():
    _, _, boq = _case()
    assert abs(_q(boq, "Flocculation basins", "B") - 625 * 20 / 60) < 0.1            # 208.3 m³
    assert abs(_q(boq, "Sedimentation basins: surface area", "B") - 625 / 1.5) < 0.1  # 416.7 m²
    basins = [i for i in boq.section("B") if i.description == "Sedimentation basins"][0]
    assert abs(basins.quantity - 625 / 1.5 * 4.0) < 0.5                              # 1,667 m³ at 4 m
    # rapid mixer: G² μ V = 800² × 0.001 × 5.21 m³ = 3.33 kW → × 1.1 → 4 kW
    assert boq.find("Rapid mixers: 4 kW each", "C") is not None
    assert _q(boq, "Flocculators", "C") == 6                                          # 2 trains × 3 stages


def test_filter_sizing_with_one_out_of_service():
    _, _, boq = _case()
    area = _q(boq, "Rapid gravity filters: filtering area installed", "B")
    n, cell = 4, 625 / 8.0 / 3
    assert abs(area - n * cell) < 0.1                                                  # 104.2 m²
    assert abs(625 / ((n - 1) * cell) - 8.0) < 1e-6                                    # 8 m/h with one out
    assert abs(_q(boq, "anthracite", "C") - area * 0.6) < 0.1
    assert abs(_q(boq, "Filter media: sand", "C") - area * 0.3) < 0.1
    assert _q(boq, "Actuated filter valves", "C") == 24
    # backwash: 26.04 m² × 45 m/h = 1,172 m³/h at 12 m, 70% → 54.7 kW → × 1.1 → 75 kW standard
    assert boq.find("Backwash pumps: 75 kW each", "C") is not None
    kw = cell * 45 / 3600 * 9.81 * 12 / 0.70
    assert 54 < kw < 56


def test_filter_count_scales_and_cells_stay_within_the_limit():
    for flow in (2.0, 10.0, 50.0, 100.0, 300.0):
        _, _, boq = _case(flow=flow)
        b = DWBasis()
        area_req = flow * 1.5 * 1000 / 24 / b.rgf_rate_m_h
        item = boq.find("Rapid gravity filters: filtering area installed", "B")
        n = int(re.search(r"(\d+) filters of", item.basis).group(1))
        cell = item.quantity / n
        assert n >= b.rgf_min_filters
        assert cell <= b.rgf_max_cell_m2 + 1e-6, (flow, cell)
        assert (n - 1) * cell >= area_req - 1e-6


def test_reservoir_return_adds_its_pumps_only_when_selected():
    from apps.drinking_water_app.engine import run_full_analysis
    from apps.drinking_water_app.engine.boq import build_dw_boq
    inp = {"plant_type": "conventional", "flow_ML_d": 50.0, "peak_factor": 1.0,
           "source_water": {"turbidity_ntu": 8.0, "true_colour_hu": 20.0, "toc_mg_l": 4.0},
           "selected_technologies": ["coagulation_flocculation", "densadeg", "rapid_gravity_filtration", "chlorination", "sludge_thickening"]}
    res = run_full_analysis(inp)
    assert build_dw_boq(inp, res).find("Reservoir return pumps", "C") is None
    inp2 = dict(inp, residuals_reservoir_return=True)
    res2 = run_full_analysis(inp2)
    boq = build_dw_boq(inp2, res2)
    need = res2["residuals_balance"]["requirement"]
    assert boq.find("Reservoir return pumps", "C") is not None
    assert abs(_q(boq, "Supernatant return to the raw water reservoir", "B") - need["return_kl_d"] / 24.0) < 0.05
    assert "raw water reservoir" in res2["residuals_balance"]["summary"]


def test_disinfection_sizing():
    _, _, boq = _case()
    assert abs(_q(boq, "Chlorine contact tank", "B") - 625 * 0.5 / 0.6) < 0.1          # 520.8 m³
    uv = boq.find("UV disinfection reactors", "C")
    assert uv.quantity == 2 and "18.5 kW" in uv.basis                                  # 25 × 15 / 24 = 15.6 kW


def test_residuals():
    _, res, boq = _case()
    alum = res["chemical_use"]["chemicals"]["alum"]["dose_mg_L"]
    polymer = res["chemical_use"]["chemicals"]["polymer"]["dose_mg_L"]
    # turbidity, colour, alum, polymer, iron to Fe(OH)3, manganese to MnO2, 500 algal cells/mL at 100 pg
    mg_l = 1.3 * 5 + 0.2 * 10 + 0.44 * alum + 1.0 * polymer + 1.91 * 0.1 + 1.58 * 0.02 + 500 * 100e-6
    solids = mg_l * 10.0                                                               # kg/d
    assert abs(_q(boq, "Dry solids in sludge", "F") - solids * 0.365) < 0.15
    assert abs(_q(boq, "Dewatered cake to disposal", "F") - solids * 0.365 / 0.20) < 0.75
    # the residuals units are those of the system selected to match the main process, at design flow
    need, system = res["residuals_balance"]["requirement"], res["residuals_balance"]["system"]
    thick = boq.find("Gravity thickeners: surface area", "B")
    assert abs(thick.quantity - max(need["thickener_area_m2"], need["thickener_feed_dry_solids_kg_d"] / 20.0)) < 0.1
    assert abs(thick.quantity - solids * 1.5 / 20.0) < 0.1 * thick.quantity and "the larger governs" in thick.basis   # the solids, with the centrate recycle
    wash = res["residuals_balance"]["case"]["wash_volume_kl"]
    assert abs(_q(boq, "Wash water recovery tank", "B") - 2.0 * wash) < 0.1
    assert abs(_q(boq, "Wash water lamella: plan area", "B") - need["lamella_feed_with_centrate_kl_d"] / 24.0 / 5.0) < 0.05
    assert abs(_q(boq, "Sludge tank", "B") - 3.0 * need["sludge_tank_feed_kl_d"]) < 0.1           # three days of feed
    assert abs(_q(boq, "Supernatant return to the head of the plant", "B") - need["return_kl_d"] / 24.0) < 0.05
    assert "capped at 10% of raw water" in boq.find("Supernatant return to the head of the plant", "B").basis
    assert boq.find("Centrifuges", "C").quantity == 2 and boq.find("Supernatant return tank", "B") is not None
    assert system["description"] == boq.find("Residuals system", "A").basis


def test_allowances_for_work_not_measured_and_filter_controls():
    _, _, boq = _case()
    allow = [i for i in boq.items if i.section == "G" and i.description.startswith("Typical allowance: ")]
    assert len(allow) == 5 and all(i.unit == "%" and 0 < i.quantity <= 40 for i in allow)
    pipe = next(i for i in allow if "interconnecting pipework" in i.description)
    assert pipe.quantity == 11.0 and "measured civil, mechanical, electrical and control works" in pipe.basis
    assert all("replace with project values" in i.basis for i in allow)
    plain = [i for i in boq.items if i.section == "G" and not i.description.startswith("Typical allowance")]
    assert len(plain) == len(EXCLUSIONS) and all(i.quantity is None for i in plain)
    # no allowance is applied and no currency appears
    assert not any(c in " ".join(i.description + i.basis + i.unit for i in boq.items) for c in ("$", "£", "AUD"))
    n = int(boq.find("Filtered water turbidity meters", "D").quantity)
    assert boq.find("Filter control panels", "D").quantity == math.ceil(n / 2) and boq.find("Wash sequence control panel", "D").quantity == 1
    assert boq.find("Filter high level switches", "D").quantity == n and boq.find("Filter inlet channel level instruments", "D").quantity == 3
    assert boq.find("Power factor correction", "D").unit == "kVAr" and boq.find("Uninterruptible power supply for control and instruments", "D").quantity == 15
    gal = boq.find("Filter pipe gallery and channels", "B")
    assert gal is not None and boq.find("Rapid gravity filter boxes", "B").quantity > 0


def test_sections_follow_wall_height_and_the_user_can_enter_them():
    from apps.drinking_water_app.engine.boq import section_thicknesses, _circular
    from core.boq.boq import CivilBasis
    cb = CivilBasis()
    w4, s4, how = section_thicknesses(4.5, cb)
    w6, s6, _ = section_thicknesses(6.0, cb)
    assert how == "by wall height" and abs(w4 - 0.54) < 1e-9 and abs(s4 - 0.675) < 1e-9 and w6 > w4 and s6 > s4
    assert section_thicknesses(1.0, cb)[:2] == (0.30, 0.40)                          # the minimums
    assert w4 >= cb.wall_thickness_m and s4 >= cb.base_slab_thickness_m                  # no thinner than the suite's fixed values at this depth
    small, big = _circular(2 * math.pi * 8 ** 2 / 4, cb), _circular(2 * math.pi * 30 ** 2 / 4, cb)
    assert big["slab_t"] > small["slab_t"] >= cb.clarifier_floor_thickness_m and abs(big["slab_t"] - (0.30 + 0.045 * 30)) < 1e-6
    inputs, res, auto = _case()
    entered = build_dw_boq(dict(inputs, civil_wall_thickness_m=0.9, civil_slab_thickness_m=1.2), res)
    slab = entered.find("Rapid gravity filter boxes: base slab concrete", "E")
    assert "1.20 m slab, walls 0.90 m (entered)" in slab.basis
    assert _q(entered, "Total structural concrete, all structures", "E") > 1.2 * _q(auto, "Total structural concrete, all structures", "E")
    assert "by wall height" in auto.find("Rapid gravity filter boxes: base slab concrete", "E").basis
    assert any("not a structural design" in n and "Piling" in n for n in auto.civil_basis_notes)
    assert any(i.description.startswith("Piling, ground improvement and anti-flotation") for i in auto.section("G"))


def test_carbon_contact_time_is_fifteen_minutes_with_all_contactors_in_service():
    b = DWBasis()
    assert b.gac_ebct_min == 15.0 and b.bac_ebct_min == 15.0 and b.carbon_ebct_all_in_service
    for tech, name in (("gac", "GAC contactors"), ("bac", "BAC contactors")):
        inputs, res, boq = _case(techs=["coagulation_flocculation", "sedimentation", "rapid_gravity_filtration", tech, "chlorination"], flow=60.0, pf=1.0)
        area = boq.find(f"{name}: bed area installed", "B")
        vol = _q(boq, f"{name}: granular activated carbon, first fill", "C")
        qh = 60.0 * 1000.0 / 24.0
        assert abs(vol / qh * 60.0 - 15.0) < 0.01                                     # bed volume over flow, every contactor running
        n = int(re.search(r"(\d+) contactors", area.basis).group(1))
        assert n >= 3 and f"15 min contact with all {n} in service" in area.basis
        with_one_out = float(re.search(r"([\d.]+) min with one out", area.basis).group(1))
        assert abs(with_one_out - 15.0 * (n - 1) / n) < 0.06 and with_one_out >= 10.0   # never below ten minutes with a contactor out
    held = build_dw_boq(inputs, res, basis=DWBasis(carbon_ebct_all_in_service=False))
    assert _q(held, "BAC contactors: granular activated carbon, first fill", "C") > vol


def test_carbon_contactors_have_a_gallery_and_contact_tanks_have_baffles():
    from apps.drinking_water_app.engine import run_full_analysis
    from apps.drinking_water_app.engine.boq import build_dw_boq
    inp = {"plant_type": "conventional", "flow_ML_d": 30.0, "peak_factor": 1.0,
           "source_water": {"turbidity_ntu": 8.0, "toc_mg_l": 4.0},
           "selected_technologies": ["coagulation_flocculation", "sedimentation", "ozonation", "rapid_gravity_filtration",
                                     "gac", "chlorination"]}
    boq = build_dw_boq(inp, run_full_analysis(inp))
    bed = _q(boq, "GAC contactors: bed area installed", "B")
    conc = sum(i.quantity for i in boq.section("E") if i.description.startswith("GAC contactors") and "concrete" in i.description)
    assert boq.find("GAC contactors: pipe gallery and channels", "B") is not None
    # benchmarked against a built estimate at about 6 m³ of concrete per m² of bed, gallery and channels included
    assert 3.5 < conc / bed < 7.0, conc / bed
    total = _q(boq, "Total structural concrete", "E")
    for tank in ("Chlorine contact tank (baffled)", "Ozone contact tank (covered, baffled)"):
        w = _q(boq, f"{tank}: baffle wall concrete", "E")
        assert w > 0 and abs(_q(boq, f"{tank}: baffle wall formwork", "E") - 2.0 * w / 0.2) < 0.5
    parts = sum(i.quantity for i in boq.section("E") if i.unit == "m³" and "concrete" in i.description and not i.description.startswith("Total"))
    assert abs(parts - total) < 0.5                                   # baffles and gallery are in the total


def test_carbon_is_in_pressure_vessels_at_small_scale_and_large_cells_above():
    from apps.drinking_water_app.engine import run_full_analysis
    from apps.drinking_water_app.engine.boq import build_dw_boq, DWBasis

    def run(flow, **extra):
        inp = {"plant_type": "conventional", "flow_ML_d": flow, "peak_factor": 1.0,
               "source_water": {"turbidity_ntu": 8.0, "toc_mg_l": 4.0},
               "selected_technologies": ["coagulation_flocculation", "sedimentation", "ozonation", "bac", "chlorination"]}
        inp.update(extra)
        return build_dw_boq(inp, run_full_analysis(inp))

    b = DWBasis()
    assert b.carbon_vessel_max_diameter_m == 4.5 and max(b.carbon_vessel_diameters_m) == 4.5 and b.carbon_max_cell_m2 == 110.0
    small = run(20.0)                                         # 833 m³/h at 10 m/h = 83.3 m²: six 4.5 m vessels and one spare
    v = small.find("BAC contactors: steel pressure vessels, 4.5 m diameter", "C")
    assert v is not None and v.quantity == 7
    assert small.find("BAC contactors: wall concrete", "E") is None and small.find("BAC contactors: pipe gallery", "B") is None
    assert small.find("BAC contactors: underdrain floor", "C") is None
    assert _q(small, "BAC contactors: vessel plinth slab concrete", "E") > 0
    tiny = run(1.0)                                           # smaller vessels, never fewer than two in service
    t = [i for i in tiny.section("C") if "steel pressure vessels" in i.description][0]
    assert "1.5 m diameter" in t.description and t.quantity >= 3
    # large scale: six open cells of about 100 m² at 120 ML/d, the size built at large plants
    big = run(120.0)
    bed = big.find("BAC contactors: bed area installed", "B")
    assert "6 contactors of 100 m²" in bed.basis and big.find("BAC contactors: pipe gallery and channels", "B") is not None
    assert not [i for i in big.section("C") if "pressure vessels" in i.description]
    # either can be chosen at any size
    assert run(20.0, carbon_contactor_type="concrete").find("BAC contactors: wall concrete", "E") is not None
    assert [i for i in run(60.0, carbon_contactor_type="pressure").section("C") if "steel pressure vessels, 4.5 m" in i.description]


def test_membrane_recovery_falls_on_turbid_raw_water():
    from apps.drinking_water_app.engine import run_full_analysis
    from apps.drinking_water_app.engine.boq import build_dw_boq, uf_recovery_for, DWBasis
    b = DWBasis()
    direct, clarified = ["mf_uf", "chlorination"], ["coagulation_flocculation", "sedimentation", "mf_uf", "chlorination"]
    assert uf_recovery_for(direct, 5.0, b)[0] == 0.95 and uf_recovery_for(direct, 10.0, b)[0] == 0.95
    assert abs(uf_recovery_for(direct, 30.0, b)[0] - 0.91) < 1e-9          # halfway between 10 and 50 NTU
    assert abs(uf_recovery_for(direct, 50.0, b)[0] - 0.87) < 1e-9 and abs(uf_recovery_for(direct, 400.0, b)[0] - 0.87) < 1e-9
    assert uf_recovery_for(clarified, 400.0, b)[0] == 0.95 and uf_recovery_for(direct, None, b)[0] == 0.95

    def run(techs, ntu):
        inp = {"plant_type": "membrane", "flow_ML_d": 20.0, "peak_factor": 1.0,
               "source_water": {"turbidity_ntu": ntu, "toc_mg_l": 2.0}, "selected_technologies": techs}
        return build_dw_boq(inp, run_full_analysis(inp))

    clean, dirty, clar = run(direct, 5.0), run(direct, 50.0), run(clarified, 50.0)
    a0, a1 = _q(clean, "MF/UF membrane area installed", "C"), _q(dirty, "MF/UF membrane area installed", "C")
    assert a1 > a0                                                           # more membrane and more feed for the same product
    assert abs(_q(dirty, "Feed water required at design flow", "A") - 20.0 / 0.87) < 0.05
    assert any("straight to the membranes" in w for w in dirty.warnings) and not any("straight to the membranes" in w for w in clean.warnings)
    assert not any("straight to the membranes" in w for w in clar.warnings)
    assert abs(_q(clar, "MF/UF membrane area installed", "C") - a0) / a0 < 0.01


def test_ozone_feed_gas_is_lox_psa_or_dried_air():
    from apps.drinking_water_app.engine import run_full_analysis
    from apps.drinking_water_app.engine.boq import build_dw_boq
    inp = {"plant_type": "conventional", "flow_ML_d": 100.0, "peak_factor": 1.0,
           "source_water": {"turbidity_ntu": 5.0, "toc_mg_l": 3.0},
           "selected_technologies": ["coagulation_flocculation", "sedimentation", "ozonation", "bac",
                                     "rapid_gravity_filtration", "chlorination"]}
    res = run_full_analysis(inp)
    lox = build_dw_boq(inp, res)                                    # LOX unless PSA is chosen
    assert lox.find("Liquid oxygen (LOX) storage and vaporiser", "C") is not None
    assert lox.find("On-site oxygen generators", "C") is None and lox.find("Liquid oxygen (LOX)", "F") is not None
    psa = build_dw_boq(dict(inp, ozone_oxygen_source="psa"), res)
    assert _q(psa, "On-site oxygen generators", "C") == 2 and psa.find("Liquid oxygen (LOX) storage", "C") is None
    assert psa.find("Liquid oxygen (LOX)", "F") is None and psa.find("Oxygen made on site (PSA)", "F") is not None
    assert psa.find("PSA feed air compressors", "C") is not None
    # ozone 3 mg/L x 100 ML/d = 12.5 kg/h; oxygen at 10% by weight = 125 kg/h; 1.2 kWh/kg = 150 kW more running load
    extra = _q(psa, "Running load at average conditions", "D") - _q(lox, "Running load at average conditions", "D")
    assert abs(extra - 150.0) < 1.0, extra
    assert any("pressure swing adsorption" in n for n in psa.process_assumptions)
    air = build_dw_boq(dict(inp, ozone_oxygen_source="air"), res)
    assert _q(air, "Feed air preparation", "C") == 2 and air.find("Ozone feed air compressors", "C") is not None
    for gone in ("Liquid oxygen (LOX) storage", "On-site oxygen generators"):
        assert air.find(gone, "C") is None
    assert air.find("Liquid oxygen (LOX)", "F") is None and air.find("Oxygen made on site (PSA)", "F") is None
    # 12.5 kg/h of ozone: generator 18 instead of 10 kWh/kg, plus 6 for air preparation = 14 kWh/kg more = 175 kW
    extra_air = _q(air, "Running load at average conditions", "D") - _q(lox, "Running load at average conditions", "D")
    assert abs(extra_air - 175.0) < 1.0, extra_air
    assert any("dried air" in n and "LOX, PSA or dried air" in n for n in air.process_assumptions)


def test_ozone_ahead_of_biological_carbon_is_dosed_on_organic_carbon():
    train = ["coagulation_flocculation", "sedimentation", "ozonation", "rapid_gravity_filtration", "bac", "chlorination"]
    def kg_h(toc, techs=train):
        _, _, boq = _case(techs=techs, flow=60.0, pf=1.0, toc_mg_l=toc)
        gen = boq.find("Ozone generators", "C")
        return float(re.search(r"([\d.]+) kg O₃/h", gen.basis).group(1)), gen.basis, boq
    qh = 60.0 * 1000.0 / 24.0
    low, basis, boq = kg_h(3.0)
    assert abs(low - 3.0 * qh / 1000.0) < 0.06 and "1 mg per mg of raw water organic carbon (3 mg/L)" in basis
    high, basis, _ = kg_h(9.0)
    assert abs(high - 4.0 * qh / 1000.0) < 0.06 and "held at the 4 mg/L maximum" in basis               # capped
    alone, basis, _ = kg_h(9.0, [t for t in train if t != "bac"])
    assert abs(alone - 2.5 * qh / 1000.0) < 0.06 and "2.5 mg/L applied dose" in basis                   # no biological carbon after it
    assert abs(_q(boq, "Ozone", "F") - 3.0 * 60.0 * 365.0 / 1000.0) < 0.1
    # a sand layer under the carbon, 0.3 m, for biological carbon only
    sand = boq.find("BAC contactors: sand support layer, first fill", "C")
    area = _q(boq, "BAC contactors: bed area installed", "B")
    assert abs(sand.quantity - 0.3 * area) < 0.01 and "over 0.3 m of sand" in boq.find("BAC contactors", "B").basis + " ".join(
        i.basis for i in boq.items if i.description == "BAC contactors")
    _, _, gac = _case(techs=["coagulation_flocculation", "sedimentation", "rapid_gravity_filtration", "gac", "chlorination"], flow=60.0, pf=1.0)
    assert gac.find("sand support layer", "C") is None


def test_residuals_units_follow_the_clarifier():
    from apps.drinking_water_app.engine import run_full_analysis
    def build(clar):
        inp = {"plant_type": "conventional", "flow_ML_d": 50.0, "peak_factor": 1.5,
               "source_water": {"turbidity_ntu": 8.0, "true_colour_hu": 20.0, "toc_mg_l": 4.0},
               "selected_technologies": ["coagulation_flocculation", clar, "rapid_gravity_filtration", "chlorination", "sludge_thickening"]}
        return build_dw_boq(inp, run_full_analysis(inp))
    sed, den, act = build("sedimentation"), build("densadeg"), build("actiflo")
    direct = den.find("Clarifier sludge straight to the sludge tank", "B")
    assert direct is not None and direct.quantity > 0 and "3% solids" in direct.basis
    assert sed.find("Clarifier sludge straight to the sludge tank", "B") is None
    assert act.find("Clarifier sludge straight to the sludge tank", "B") is None
    area = lambda b: b.find("Gravity thickeners: surface area", "B").quantity
    assert area(den) < 0.3 * area(sed) and area(act) > area(den)
    assert "fed with lamella sludge:" in den.find("Gravity thickeners: surface area", "B").basis
    assert "lamella sludge and clarifier sludge" in sed.find("Gravity thickeners: surface area", "B").basis


def test_electrical_follows_the_motor_list():
    _, _, boq = _case()
    duty = _q(boq, "Duty motor load", "D")
    kva = _q(boq, "Estimated maximum demand", "D")
    assert abs(kva - duty * 0.85 * 1.10 / 0.90) < 0.5
    starters = _q(boq, "Motor control centre", "D")
    assert starters == _q(boq, "Variable speed drives", "D") + _q(boq, "Direct-on-line", "D")
    assert _q(boq, "PLC input/output points", "D") % 10 == 0


def test_civil_total_is_the_sum_of_its_lines():
    _, _, boq = _case()
    parts = sum(i.quantity for i in boq.section("E")
                if i.unit == "m³" and ("wall concrete" in i.description or "slab concrete" in i.description))
    assert abs(_q(boq, "Total structural concrete", "E") - parts) < 0.01
    # reinforcement follows the kind of structure: 145 kg/m³ in rectangular tanks, 120 in filters, 60 in circular tanks
    rates = {"rectangular process tank": 0.145, "filter or contactor": 0.120, "circular tank": 0.060}
    seen = set()
    for line in [i for i in boq.section("E") if i.unit == "t" and i.description.endswith(": reinforcement")]:
        name = line.description[:-len(": reinforcement")]
        conc = sum(i.quantity for i in boq.section("E") if i.unit == "m³" and i.description.startswith(name + ": ")
                   and ("wall concrete" in i.description or "slab concrete" in i.description) and "baffle wall" not in i.description)
        kind = [k for k in rates if k in line.basis][0]
        seen.add(kind)
        assert abs(line.quantity - conc * rates[kind]) < 0.01, line.description
    assert "rectangular process tank" in seen and "filter or contactor" in seen


def test_membrane_sizing():
    _, _, boq = _case(techs=["screening", "mf_uf", "ro", "chlorination", "brine_management"], tds_mg_l=3000)
    uf = _q(boq, "MF/UF membrane area installed", "C")
    req = 15e6 / 24 / 60 / 0.95 / 0.75                                                 # UF feeds the RO: 14,620 m²
    assert abs(_q(boq, "Feed water required at design flow", "A") - 15 / 0.75 / 0.95) < 0.01
    item = boq.find("MF/UF membrane area installed", "C")
    n = int(re.search(r"(\d+) trains of", item.basis).group(1))
    assert abs(uf - req * n / (n - 1)) < 1.0
    assert abs(ro_feed_bar(3000, 0.75) - (0.0007 * 3000 / 0.25 + 7)) < 1e-9            # 15.4 bar
    assert ro_feed_bar(300, 0.75) == 10.0
    elements = _q(boq, "RO membrane elements", "C")
    vessels = _q(boq, "RO pressure vessels", "C")
    assert elements == vessels * 7
    assert elements * 37.0 >= 15e6 / 24 / 20                                           # ≥ 31,250 m²
    assert abs(_q(boq, "Concentrate to brine management", "B") - 10000 * (1 / 0.75 - 1)) < 0.5


def test_units_upstream_of_a_membrane_are_sized_for_its_feed():
    from apps.drinking_water_app.engine.boq import flow_factors
    f = flow_factors(["coagulation_flocculation", "rapid_gravity_filtration", "ro", "chlorination"], DWBasis())
    assert f["chlorination"] == 1.0 and f["ro"] == 1.0
    assert abs(f["rapid_gravity_filtration"] - 1 / 0.75) < 1e-9
    _, _, with_ro = _case(techs=["coagulation_flocculation", "rapid_gravity_filtration", "ro", "chlorination"], tds_mg_l=3000)
    _, _, without = _case(techs=["coagulation_flocculation", "rapid_gravity_filtration", "chlorination"])
    a = _q(with_ro, "Rapid gravity filters: filtering area installed", "B")
    b = _q(without, "Rapid gravity filters: filtering area installed", "B")
    assert abs(a / b - 1 / 0.75) < 0.01
    # downstream of the membrane nothing changes
    assert _q(with_ro, "Chlorine contact tank", "B") == _q(without, "Chlorine contact tank", "B")


def test_every_technology_sizes_without_error():
    inp, res, boq = _case(techs=list(TECHNOLOGIES), tds_mg_l=3000, hardness_mg_l=350)
    assert boq is not None, res.get("boq_error")
    text = " ".join(i.description + " " + i.basis for i in boq.items)
    for word in ("DAF cells", "Ballasted clarifier", "Softening clarifiers", "Slow sand", "Greensand",
                 "GAC contactors", "BAC contactors", "MF/UF", "NF membrane", "RO membrane", "Ozone generators",
                 "UV advanced oxidation", "Chlorine contact tank", "Gravity thickeners"):
        assert word in text, word
    for i in boq.items:
        assert i.quantity is None or (math.isfinite(i.quantity) and i.quantity >= 0), (i.ref, i.description, i.quantity)


def test_no_currency_and_exports_work():
    _, _, boq = _case()
    csv = boq_to_csv(boq)
    assert "Bill of quantities" in csv and not CURRENCY.search(csv)
    with tempfile.TemporaryDirectory() as d:
        path = boqs_to_xlsx([boq], os.path.join(d, "boq.xlsx"))
        assert os.path.getsize(path) > 5000
    assert any("generic concept-stage" in n for n in boq.process_assumptions)


def test_basis_is_editable():
    inp, res, _ = _case()
    a = build_dw_boq(inp, res)
    b = build_dw_boq(inp, res, basis=DWBasis(rgf_rate_m_h=6.0, sed_surface_loading_m_h=1.0))
    assert _q(b, "Sedimentation basins: surface area", "B") == 625.0
    assert _q(b, "Rapid gravity filters: filtering area installed", "B") > \
        _q(a, "Rapid gravity filters: filtering area installed", "B")


def test_results_page_and_report_show_the_boq():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "tests" / "support" / "aquapoint_harness.py"), default_timeout=180)
    at.session_state["ap_page"] = "results"
    at.run()
    assert not at.exception, [str(e.value)[:200] for e in at.exception]
    assert "📦 Bill of Quantities" in [t.label for t in at.tabs]
    labels = [e.label for e in at.expander]
    assert any(l.startswith("C. Mechanical equipment") for l in labels)
    assert any(l.startswith("E. Civil breakdown") for l in labels)
    at.session_state["ap_page"] = "report"
    at.run()
    body = " ".join(m.value for m in at.markdown)
    assert "5. Bill of Quantities" in body and "Rapid gravity filter boxes" in body


if __name__ == "__main__":
    fns = [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn(); print(f"  PASS {fn.__name__}")
        except Exception as e:  # noqa: BLE001
            failed += 1; print(f"  FAIL {fn.__name__}: {str(e)[:400]}")
    print(f"{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
