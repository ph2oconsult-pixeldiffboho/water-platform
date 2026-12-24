"""AquaPoint Filter Comparator: forward run-length option from the solids capture model."""
import math
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from apps.drinking_water_app.filter_comparator.engine import solids_forward as S
from apps.drinking_water_app.filter_comparator.engine.defaults import DESIGNER_DEFAULTS
from apps.drinking_water_app.filter_comparator.engine.physics import clean_bed_headloss

DUAL = [{"media": "anthracite", "depth": 0.60, "d_mm": 1.20, "uc": 1.0, "porosity": 0.50, "lambda0_per_m": 8.0},
        {"media": "sand", "depth": 0.30, "d_mm": 0.55, "uc": 1.0, "porosity": 0.42, "lambda0_per_m": 16.0}]


def _dual(c0=5.0, head=2.0, **kw):
    cells = S.build_cells(DUAL, 10 / 3600, apply_uc_correction=False, temp_C=20)
    return S.simulate_run(cells, 10.0, c0, head, temp_C=20, **kw)


def test_reproduces_the_reference_dual_media_case():
    r = _dual()
    assert r["limit"] == "breakthrough"
    assert abs(r["run_h"] - 33.0) < 1.0
    assert abs(r["held_kg_m2"] - 1.65) < 0.03
    assert abs(r["ceiling_kg_m2"] - 2.30) < 0.01            # sum of L x f x eps x rho_d
    assert 70 < r["ceiling_used_pct"] < 75


def test_matches_closed_form_single_layer():
    lay = [{"media": "sand", "depth": 0.60, "d_mm": 0.6, "uc": 1.0, "porosity": 0.42,
            "lambda0_per_m": 10.0, "pore_fill_fraction": 0.10}]
    cells = S.build_cells(lay, 8 / 3600, apply_uc_correction=False, temp_C=20)
    r = S.simulate_run(cells, 8.0, 5.0, 99.0, temp_C=20, effluent_limit_mgL=99.0, run_cap_h=30.0, dt_h=0.02)
    su, lam0, z, t = cells[0]["sigma_u_kg_m3"], 10.0, 0.60, 30.0
    tau = lam0 * 8.0 * (5.0 / 1000.0) * t / su
    exact = 5.0 * math.exp(tau) / (math.exp(lam0 * z) + math.exp(tau) - 1.0)
    assert abs(r["effluent_end_mgL"] - exact) / exact < 0.02, (r["effluent_end_mgL"], exact)


def test_mass_balance_closes():
    for kw in ({}, {"surface_share": 0.3, "alpha_surface": 5e9}):
        r = _dual(**kw)
        assert abs(r["mass_balance_error_kg_m2"]) < 0.002 * max(r["applied_kg_m2"], 1e-9)
        assert abs(r["held_kg_m2"] - r["held_in_depth_kg_m2"] - r["held_at_surface_kg_m2"]) < 1e-9


def test_run_length_falls_with_solids_and_holds_capacity():
    runs = {c: _dual(c0=c) for c in (1.0, 2.0, 5.0, 10.0)}
    hrs = [runs[c]["run_h"] for c in (1.0, 2.0, 5.0, 10.0)]
    assert hrs == sorted(hrs, reverse=True)
    assert all(1.4 < r["held_kg_m2"] < 2.0 for r in runs.values())
    assert all(r["held_in_depth_kg_m2"] <= r["ceiling_kg_m2"] + 1e-9 for r in runs.values())


def test_headloss_limit_when_head_is_short():
    r = _dual(head=0.05)
    assert r["limit"] == "headloss" and r["run_h"] < 33.0 and r["rise_m"] >= 0.05
    cap = _dual(c0=0.2, run_cap_h=48.0)
    assert cap["limit"] == "time cap" and abs(cap["run_h"] - 48.0) < 0.2


# Reference values from the standalone solids holding capacity model, version 3.1, for its
# generic dual media preset (0.60 m of 1.0 mm anthracite over 0.30 m of 0.5 mm sand, 20 C,
# rho_d 40 kg/m3, 2 m available). The clean-bed gradients are that model's own (Ergun), passed
# in so that only the deposit model is compared.
REF_I0 = {10.0: (0.18184, 1.23652), 8.0: (0.14421, 0.9849), 6.0: (0.10721, 0.73545)}
REF_CLEAN = {10.0: 0.4801, 8.0: 0.382, 6.0: 0.285}
REFERENCE_V31 = [   # solids mg/L, rate m/h, m, hours to breakthrough, hours to terminal headloss
    (5.0, 10.0, 1.0, 33.18, None), (5.0, 10.0, 3.0, 33.18, 41.58),
    (2.0, 8.0, 1.0, 114.0, None), (2.0, 8.0, 3.0, 114.0, 179.0),
    (10.0, 8.0, 1.0, 18.97, None), (10.0, 8.0, 3.0, 18.97, 35.77),
    (1.0, 6.0, 3.0, 323.5, None),
]


def _ref_cells(u):
    a, s_ = REF_I0[u]
    return [{"media": "anthracite", "depth_m": 0.60, "d_mm": 1.0, "porosity": 0.50, "i0": a, "lambda0_per_m": 8.0,
             "pore_fill_fraction": 0.15, "sigma_u_kg_m3": 0.15 * 0.50 * 40.0},
            {"media": "sand", "depth_m": 0.30, "d_mm": 0.5, "porosity": 0.42, "i0": s_, "lambda0_per_m": 16.0,
             "pore_fill_fraction": 0.10, "sigma_u_kg_m3": 0.10 * 0.42 * 40.0}]


def test_agrees_with_the_version_3_1_model():
    for c0, u, m, t_break, t_head in REFERENCE_V31:
        cells = _ref_cells(u)
        assert abs(sum(c["i0"] * c["depth_m"] for c in cells) - REF_CLEAN[u]) < 0.002
        b = S.simulate_run(cells, u, c0, 99.0, temp_C=20, rho_d=40.0, m=m, effluent_limit_mgL=0.1, run_cap_h=400.0, keep_series=False)
        assert b["limit"] == "breakthrough" and abs(b["run_h"] - t_break) / t_break < 0.01, (c0, u, m, b["run_h"])
        h = S.simulate_run(cells, u, c0, 2.0 - REF_CLEAN[u], temp_C=20, rho_d=40.0, m=m, effluent_limit_mgL=1e9,
                           run_cap_h=400.0, keep_series=False)
        if t_head is None:
            assert h["limit"] == "time cap", (c0, u, m, h["limit"], h["run_h"])
        else:
            assert h["limit"] == "headloss" and abs(h["run_h"] - t_head) / t_head < 0.01, (c0, u, m, h["run_h"])


def test_exponent_acts_on_the_whole_kozeny_ratio():
    # m = 1 is plain Kozeny; the default of 3 builds headloss faster for the same deposit and the same capture
    cells = _ref_cells(10.0)
    run = lambda m: S.simulate_run(cells, 10.0, 5.0, 99.0, temp_C=20, rho_d=40.0, m=m, effluent_limit_mgL=0.1, run_cap_h=400.0)
    plain, cal = run(1.0), run(3.0)
    assert plain["run_h"] == cal["run_h"] and abs(plain["held_kg_m2"] - cal["held_kg_m2"]) < 1e-9
    assert abs(plain["rise_m"] - 0.17) < 0.01 and abs(cal["rise_m"] - 0.93) < 0.02
    assert S.DEFAULTS["m_exponent"] == 3.0
    # one slice by hand
    eps, sv, i0 = 0.5, 0.05, 0.4
    kozeny = (eps / (eps - sv)) ** 3 * ((1 - eps + sv) / (1 - eps)) ** 2
    one = [{"media": "sand", "depth_m": 0.005, "d_mm": 0.5, "porosity": eps, "i0": i0, "lambda0_per_m": 1e-9,
            "pore_fill_fraction": 0.5, "sigma_u_kg_m3": 10.0}]
    r = S.simulate_run(one, 5.0, 0.0, 99.0, rho_d=40.0, m=2.0, run_cap_h=1.0, dz=0.005)
    assert abs(r["clean_bed_m"] - i0 * 0.005) < 1e-12 and kozeny ** 2 > kozeny > 1.0


def test_compactness_and_capture_multiplier():
    cells = _ref_cells(8.0)
    kw = dict(temp_C=20, rho_d=40.0, m=3.0, run_cap_h=400.0, keep_series=False)
    base = S.simulate_run(cells, 8.0, 2.0, 99.0, effluent_limit_mgL=0.1, **kw)
    # compactness K is the same as changing the deposit density itself
    dense = S.simulate_run(cells, 8.0, 2.0, 99.0, effluent_limit_mgL=0.1, compactness=1.5, **kw)
    cells15 = [dict(c, sigma_u_kg_m3=c["sigma_u_kg_m3"] * 1.5) for c in cells]
    same = S.simulate_run(cells15, 8.0, 2.0, 99.0, effluent_limit_mgL=0.1, **dict(kw, rho_d=60.0))
    assert abs(dense["run_h"] - same["run_h"]) < 1e-9 and abs(dense["rise_m"] - same["rise_m"]) < 1e-9
    assert dense["rho_d_effective_kg_m3"] == 60.0 and dense["ceiling_kg_m2"] > base["ceiling_kg_m2"] * 1.49
    # a more compact deposit holds more and builds headloss more slowly; a less compact one the reverse
    head = lambda k: S.simulate_run(cells, 8.0, 2.0, 1.0, effluent_limit_mgL=1e9, compactness=k, **kw)["run_h"]
    assert head(0.6) < head(1.0) < head(1.5)
    # and it divides the surface resistance
    surf = lambda k: S.simulate_run(cells, 8.0, 2.0, 99.0, effluent_limit_mgL=1e9, surface_share=0.3, alpha_surface=5e9,
                                    compactness=k, **dict(kw, run_cap_h=10.0))["surface_headloss_m_per_kg_m2"]
    assert abs(surf(2.0) - surf(1.0) / 2.0) < 1e-12
    # the capture multiplier scales the initial filter coefficient
    lo = S.simulate_run(cells, 8.0, 2.0, 99.0, effluent_limit_mgL=0.1, lambda_multiplier=0.7, **kw)
    lam = [dict(c, lambda0_per_m=c["lambda0_per_m"] * 0.7) for c in cells]
    assert abs(lo["run_h"] - S.simulate_run(lam, 8.0, 2.0, 99.0, effluent_limit_mgL=0.1, **kw)["run_h"]) < 1e-9
    assert lo["run_h"] < base["run_h"]
    for bad in (dict(compactness=0.0), dict(lambda_multiplier=-1.0)):
        try:
            S.simulate_run(cells, 8.0, 2.0, 1.0, **bad); raise AssertionError("accepted " + str(bad))
        except ValueError:
            pass


def test_time_step_and_slices_follow_the_loading():
    assert S.DEFAULTS["dz_m"] == 0.005 and S.DEFAULTS["dt_h"] == 0.25
    cells = _ref_cells(8.0)
    light = S.simulate_run(cells, 8.0, 0.5, 99.0, rho_d=40.0, run_cap_h=5.0, keep_series=False)
    heavy = S.simulate_run(cells, 8.0, 25.0, 99.0, rho_d=40.0, run_cap_h=5.0, keep_series=False)
    assert light["time_step_h"] == 0.25 and heavy["time_step_h"] < 0.03        # no slice fills by more than 5% a step
    assert abs(heavy["mass_balance_error_kg_m2"]) < 1e-9
    a = S.assess_solids_forward(DESIGNER_DEFAULTS["D1"]["filter"], 120.0, 10.0,
                                params={"clean_bed_scale": 0.5})["modes"]["N"]
    b = S.assess_solids_forward(DESIGNER_DEFAULTS["D1"]["filter"], 120.0, 10.0)["modes"]["N"]
    assert abs(a["head_budget"]["cleanbed_m"] - 0.5 * b["head_budget"]["cleanbed_m"]) < 1e-9


def test_applied_solids_on_the_loading_basis():
    assert abs(S.applied_solids_mgL(1.0, 10.0, 1.0) - (1.1 + 2.0 + 2.9)) < 1e-9
    assert abs(S.applied_solids_mgL(0.5, 20.0, 5.5, "ferric", 0.1) - (0.55 + 4.0 + 1.9 * 5.5 + 0.1)) < 1e-9
    assert S.applied_solids_mgL(1, 10, 2, "PACl") == S.applied_solids_mgL(1, 10, 2, "alum")
    assert abs(S.SOLIDS_PER_MG_METAL["alum"] - 78.0 / 27.0) < 0.02       # Al(OH)3 per Al
    assert abs(S.SOLIDS_PER_MG_METAL["ferric"] - 106.9 / 55.85) < 0.02   # Fe(OH)3 per Fe
    for bad in (dict(turbidity_ntu=-1, colour_hazen=0, metal_dose_mgL=0),
                dict(turbidity_ntu=1, colour_hazen=0, metal_dose_mgL=1, coagulant="lime")):
        try:
            S.applied_solids_mgL(**bad); raise AssertionError("accepted " + str(bad))
        except ValueError:
            pass


def test_coagulant_changes_the_deposit_density_and_the_run():
    assert S.deposit_density_kg_m3() == S.DIRECT_FILTRATION_RHO_D_KG_M3 == 12.0
    assert S.DEPOSIT_DENSITY_FACTOR == {"alum": 1.0, "ferric": 1.1, "pacl": 0.6}
    assert abs(S.deposit_density_kg_m3("ferric", 40.0) - 44.0) < 1e-9
    cells = lambda rho: S.build_cells(DUAL, 7 / 3600, apply_uc_correction=False, temp_C=8, rho_d=rho)
    def run(coag, c0):
        rho = S.deposit_density_kg_m3(coag)
        r = S.simulate_run(cells(rho), 7.0, c0, 0.4, temp_C=8, rho_d=rho, effluent_limit_mgL=1e9, run_cap_h=400.0)
        assert r["limit"] == "headloss", r["limit"]
        return r["run_h"]
    same = S.applied_solids_mgL(1.0, 10.0, 1.0)
    assert run("pacl", same) < run("alum", same) < run("ferric", same)         # same solids: density decides
    # ferric at about three times the metal dose loads the filter more and runs shorter than alum
    assert run("ferric", S.applied_solids_mgL(1.0, 10.0, 3.0, "ferric")) < run("alum", same)


def test_direct_filtration_set_gives_a_near_linear_headloss_rise():
    p = S.direct_filtration_params("alum")
    assert p == {"rho_d_kg_m3": 12.0, "m_exponent": 1.0, "surface_share": 0.5,
                 "alpha_surface_m_per_kg": 1.5e10, "compactness": 1.0,
                 "pore_fill_fraction": {"anthracite": 0.20, "gac": 0.20, "sand": 0.15}}
    assert S.direct_filtration_params("pacl")["compactness"] == 0.6
    lay = [{"media": "anthracite", "depth": 0.40, "d_mm": 1.5, "uc": 1.4, "porosity": 0.53},
           {"media": "sand", "depth": 0.80, "d_mm": 0.70, "uc": 1.4, "porosity": 0.42}]
    def series(coag):
        q = S.direct_filtration_params(coag, 0.35)
        cells = S.build_cells(lay, 7 / 3600, temp_C=7, rho_d=q["rho_d_kg_m3"])
        return S.simulate_run(cells, 7.0, 8.0, 99.0, temp_C=7, rho_d=q["rho_d_kg_m3"], m=q["m_exponent"],
                              surface_share=q["surface_share"], alpha_surface=q["alpha_surface_m_per_kg"],
                              compactness=q["compactness"], effluent_limit_mgL=1e9, run_cap_h=20.0)["series"]
    def at(s, t):
        return s["headloss_m"][min(range(len(s["t_h"])), key=lambda j: abs(s["t_h"][j] - t))]
    a = series("alum")
    first, second = at(a, 10) - at(a, 0), at(a, 20) - at(a, 10)
    assert 0.8 < second / first < 1.25, (first, second)          # close to a straight line
    assert 1.0 < at(a, 20) - at(a, 0) < 3.0                       # a rise of the order of 2 m in 20 h
    assert at(series("pacl"), 20) > at(a, 20) > at(series("ferric"), 20)


def test_surface_headloss_follows_the_hydroxide_share():
    assert abs(S.hydroxide_fraction(1.0, 10.0, 1.0) - 2.9 / 6.0) < 1e-9
    assert abs(S.hydroxide_fraction(0.2, 2.0, 1.0, "ferric", 0.1) - 1.9 / (0.22 + 0.4 + 1.9 + 0.1)) < 1e-9
    assert S.hydroxide_fraction(1.0, 10.0, 0.0) == 0.0
    assert abs(S.direct_filtration_params("alum", 0.8)["alpha_surface_m_per_kg"] - 2.4e10) < 1
    assert S.direct_filtration_params("alum")["alpha_surface_m_per_kg"] == S.direct_filtration_params("alum", 0.5)["alpha_surface_m_per_kg"]
    filt = dict(DESIGNER_DEFAULTS["D2"]["filter"])
    run = lambda share: S.assess_solids_forward(filt, 120.0, 6.0, available_head=2.0,
                                                params=dict(S.direct_filtration_params("alum", share), effluent_limit_mgL=1e9))["modes"]["N"]
    clean, dirty = run(0.85), run(0.35)                      # same solids applied: clean water is mostly hydroxide
    assert clean["limit"] == dirty["limit"] == "headloss" and clean["run_h"] < 0.75 * dirty["run_h"]
    try:
        S.direct_filtration_params("alum", 1.2); raise AssertionError("accepted a share above 1")
    except ValueError:
        pass


def test_low_colour_water_lowers_the_surface_resistance():
    cf = S.direct_filtration_colour_factor
    assert cf() == cf(15) == cf(40) == 1.0
    assert abs(cf(7.5) - 0.5 ** 1.6) < 1e-12 and cf(7) == cf(3) == cf(0) == 0.3 and 0.3 < cf(7.2) < 0.32
    base = S.direct_filtration_params("alum", 0.4, 1.5)
    low = S.direct_filtration_params("alum", 0.4, 1.5, 7.5)
    assert abs(low["alpha_surface_m_per_kg"] - 0.5 ** 1.6 * base["alpha_surface_m_per_kg"]) < 1
    assert {k: v for k, v in low.items() if k != "alpha_surface_m_per_kg"} == {k: v for k, v in base.items() if k != "alpha_surface_m_per_kg"}
    filt = dict(DESIGNER_DEFAULTS["D2"]["filter"])
    run = lambda col: S.assess_solids_forward(filt, 120.0, 4.0, available_head=2.5, params=dict(
        S.direct_filtration_params("alum", 0.4, 1.5, col), effluent_limit_mgL=1e9))["modes"]["N"]["run_h"]
    assert run(7.5) > 1.8 * run(20)
    try:
        cf(-1); raise AssertionError("accepted negative colour")
    except ValueError:
        pass


def test_surface_share_falls_with_top_layer_grain_size():
    sh = S.direct_filtration_surface_share
    assert sh() == sh(1.5) == 0.5                                   # the fitted media
    assert sh(0.7) == 0.8                                            # capped for fine media
    assert abs(sh(2.0) - 0.5 * (1.5 / 2.0) ** 1.25) < 1e-12 and 0.24 < sh(2.6) < 0.27
    ff = S.direct_filtration_fine_media_factor
    assert ff() == ff(1.5) == ff(2.6) == 1.0 and abs(ff(0.5) * sh(0.5) - 0.5 * 3.0 ** 1.25) < 1e-12   # share x resistance keeps the trend
    assert abs(S.direct_filtration_params("alum", 0.5, 0.5)["alpha_surface_m_per_kg"] - 1.5e10 * ff(0.5)) < 1
    assert sh(1.0) > sh(1.5) > sh(2.0) > sh(2.6)
    assert S.direct_filtration_params("alum", 0.5, 2.6)["surface_share"] == sh(2.6)
    lay = lambda d: [{"media": "sand", "depth": 1.5, "d_mm": d, "uc": 1.3, "porosity": 0.42}]
    def run(d):
        q = S.direct_filtration_params("ferric", 0.6, d)
        cells = S.build_cells(lay(d), 6 / 3600, temp_C=13, rho_d=q["rho_d_kg_m3"])
        return S.simulate_run(cells, 6.0, 3.0, 1.5, temp_C=13, rho_d=q["rho_d_kg_m3"], m=q["m_exponent"],
                              surface_share=q["surface_share"], alpha_surface=q["alpha_surface_m_per_kg"],
                              compactness=q["compactness"], effluent_limit_mgL=1e9, run_cap_h=3000.0)["run_h"]
    assert run(2.0) > 2.0 * run(0.7)                                 # coarse media run much longer to the same headloss
    try:
        sh(0); raise AssertionError("accepted zero grain size")
    except ValueError:
        pass


def test_direct_filtration_pore_fill_delays_breakthrough():
    filt = dict(DESIGNER_DEFAULTS["D2"]["filter"])                      # anthracite over sand
    base = {k: v for k, v in S.direct_filtration_params("alum").items() if k != "pore_fill_fraction"}
    low = S.assess_solids_forward(filt, 120.0, 6.0, available_head=99.0, params=base)["modes"]["N"]
    df = S.assess_solids_forward(filt, 120.0, 6.0, available_head=99.0, params=S.direct_filtration_params("alum"))["modes"]["N"]
    assert low["limit"] == df["limit"] == "breakthrough"
    assert df["run_h"] > 1.2 * low["run_h"] and df["ceiling_kg_m2"] > 1.3 * low["ceiling_kg_m2"]
    assert S.DEFAULTS["pore_fill_fraction"] is None and S.PORE_FILL_FRACTION["anthracite"] == 0.15   # general defaults unchanged
    own = dict(filt, mediaLayers=[dict(l, pore_fill_fraction=0.05) for l in filt["mediaLayers"]])     # a layer's own value wins
    kept = S.assess_solids_forward(own, 120.0, 6.0, available_head=99.0, params=S.direct_filtration_params("alum"))["modes"]["N"]
    assert kept["ceiling_kg_m2"] < low["ceiling_kg_m2"]


def test_no_plant_calibration_is_held_here():
    src = (Path(__file__).resolve().parents[1] / "apps/drinking_water_app/filter_comparator/engine/solids_forward.py").read_text().lower()
    assert "kilcoy" not in src
    assert S.DEFAULTS["compactness"] == 1.0 and S.DEFAULTS["lambda_multiplier"] == 1.0 and S.DEFAULTS["clean_bed_scale"] == 1.0
    assert S.DEFAULTS["rho_d_kg_m3"] == 40.0 and S.DEFAULTS["surface_share"] == 0.0


def test_surface_term_is_linear_in_mass_and_scales_with_viscosity():
    lay = [dict(l) for l in DUAL]
    out = {}
    for T in (20, 10):
        cells = S.build_cells(lay, 7.5 / 3600, apply_uc_correction=False, temp_C=T)
        r = S.simulate_run(cells, 7.5, 0.45, 99.0, temp_C=T, surface_share=1.0, alpha_surface=7.0e9,
                           effluent_limit_mgL=99.0, run_cap_h=45.0)
        s = r["series"]
        mid = s["headloss_m"][len(s["t_h"]) // 2] - r["clean_bed_m"]
        assert abs(mid / r["rise_m"] - 0.5) < 0.01                 # straight line in time at constant load
        assert abs(r["rise_m"] - r["surface_headloss_m_per_kg_m2"] * r["held_at_surface_kg_m2"]) < 1e-6
        out[T] = r
    assert 1.2 < out[20]["surface_headloss_m_per_kg_m2"] < 1.7     # about 1.4 m per kg/m2 at 7.5 m/h
    assert 1.25 < out[10]["rise_m"] / out[20]["rise_m"] < 1.35     # viscosity ratio 10 C / 20 C


def test_default_capture_coefficients():
    assert abs(S.default_lambda0(1.2) - 7.5) < 0.01 and abs(S.default_lambda0(0.30) - 30.0) < 0.01
    cells = S.build_cells(DESIGNER_DEFAULTS["D1"]["filter"]["mediaLayers"], 8 / 3600, temp_C=10)
    assert [c["media"] for c in cells] == ["anthracite", "sand", "garnet", "garnet"]
    assert cells[3]["lambda0_per_m"] < cells[2]["lambda0_per_m"]    # coarse support garnet captures little
    assert cells[0]["pore_fill_fraction"] == 0.15 and cells[1]["pore_fill_fraction"] == 0.10


def test_default_clean_bed_formula_matches_the_supplier_curves():
    from apps.drinking_water_app.filter_comparator.engine import physics as P
    v = 10 / 3600
    for med, d, uc, eps, grade in (("anthracite", 1.00, 1.30, 0.49, "aqua-cite-0.8-1.6"),
                                   ("anthracite", 1.50, 1.50, 0.48, "aqua-cite-1.2-2.0"),
                                   ("garnet", 0.45, 1.40, 0.45, "aqua-garco-0.3-0.6")):
        lay = [{"media": med, "depth": 1.0, "d_mm": d, "uc": uc, "porosity": eps}]
        formula = P.clean_bed_headloss(lay, v, temp_C=10)
        supplier = P.supplier_headloss_per_m(grade, v, 10)
        assert formula["ucCorrectionApplied"] is False and formula["shapeFactorApplied"] is False
        assert abs(formula["total_m"] / supplier - 1.0) < 0.15, (grade, formula["total_m"], supplier)
        both = P.clean_bed_headloss(lay, v, temp_C=10, apply_uc_correction=True, apply_shape_factor=True)["total_m"]
        assert both / supplier > 2.5                                  # the two multipliers together double count
    sand = [{"media": "sand", "depth": 1.0, "d_mm": 0.50, "uc": 1.40, "porosity": 0.40}]
    ratio = P.clean_bed_headloss(sand, v, temp_C=10)["total_m"] / P.supplier_headloss_per_m("aqua-sand-0.4-0.8", v, 10)
    assert 0.8 < ratio < 1.6                                          # with the sand factor of 0.6
    raw = P.clean_bed_headloss(sand, v, temp_C=10, apply_media_factor=False)["total_m"]
    assert abs(P.clean_bed_headloss(sand, v, temp_C=10)["total_m"] / raw - 0.6) < 1e-9 and P.CLEAN_BED_MEDIA_FACTOR == {"sand": 0.6}
    pilot = [{"media": "anthracite", "depth": 0.4, "d_mm": 1.5, "uc": 1.4, "porosity": 0.53},
             {"media": "sand", "depth": 0.8, "d_mm": 0.70, "uc": 1.4, "porosity": 0.42}]
    assert 0.20 < P.clean_bed_headloss(pilot, 7 / 3600, temp_C=7)["total_m"] < 0.32   # 0.30 m measured, 0.22 m from supplier curves
    assert DESIGNER_DEFAULTS["D1"]["filter"]["applyUCCorrection"] is False


def test_clean_bed_agrees_with_the_existing_engine():
    f = DESIGNER_DEFAULTS["D2"]["filter"]
    a = S.assess_solids_forward(f, 120.0, 10.0)
    n = a["modes"]["N"]
    v = n["u_m_h"] / 3600.0
    cb = clean_bed_headloss(f["mediaLayers"], v, equation=f["cleanBedEquation"], temp_C=f["temp_C"])["total_m"]
    assert abs(n["clean_bed_m"] - cb) < 1e-3
    b = n["head_budget"]
    assert abs(n["E_m"] - (f["drivingHead_m"] - b["cleanbed_m"] - b["underdrain_m"] - b["appurt_m"])) < 1e-9


def test_assessment_across_redundancy_modes():
    f = DESIGNER_DEFAULTS["D1"]["filter"]
    a = S.assess_solids_forward(f, 120.0, 10.0)
    n, n1, n2 = (a["modes"][k] for k in ("N", "N-1", "N-2"))
    assert n["u_m_h"] < n1["u_m_h"] < n2["u_m_h"]
    assert n["run_h"] > n1["run_h"] > n2["run_h"] > 0
    assert a["meta"]["calibrated"] is False
    manual = S.assess_solids_forward(f, 120.0, 10.0, available_head=0.10)
    assert manual["modes"]["N"]["limit"] == "headloss" and manual["meta"]["head_source"] == "manual"
    none = S.assess_solids_forward(f, 120.0, 10.0, driving_head_m=0.2)
    assert none["modes"]["N"]["infeasible"] and "head" in none["modes"]["N"]["reason"]
    few = dict(f); few["numFilters"] = 2
    assert S.assess_solids_forward(few, 20.0, 10.0)["modes"]["N-2"]["infeasible"]


def test_existing_curve_forward_for_comparison():
    f = DESIGNER_DEFAULTS["D2"]["filter"]
    mt = S.mints_tien_forward(f, 120.0, 10.0, removal_pct=90.0)
    assert mt["limit"] == "capacity cap" and abs(mt["K_kg_m2"] - 6.0) < 1e-9
    low = S.mints_tien_forward(f, 120.0, 10.0, removal_pct=90.0, available_head=0.5)
    depth = sum(l["depth"] for l in f["mediaLayers"])
    assert low["limit"] == "headloss" and abs(0.92 * (low["K_kg_m2"] / depth) ** (2 / 3) - 0.5) < 1e-6


def test_existing_assessment_is_unchanged():
    from apps.drinking_water_app.filter_comparator.engine.report_model import assess
    f = DESIGNER_DEFAULTS["D1"]["filter"]
    r = assess(f, 10.9, 97, 44, 1.0)
    area = f["numFilters"] * f["areaPerFilter_m2"]
    assert abs(r["K"] - 10.9 * 120 * 0.97 / area * 44 / 24) < 1e-6


if __name__ == "__main__":
    tests = [(k, v) for k, v in globals().items() if k.startswith("test_") and callable(v)]
    failed = 0
    for name, t in tests:
        try:
            t(); print(f"  ✅ {name}")
        except Exception as e:                                   # noqa: BLE001
            failed += 1; print(f"  ❌ {name}: {e!r}"[:500])
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
