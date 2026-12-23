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


def test_clean_bed_agrees_with_the_existing_engine():
    f = DESIGNER_DEFAULTS["D2"]["filter"]
    a = S.assess_solids_forward(f, 120.0, 10.0)
    n = a["modes"]["N"]
    v = n["u_m_h"] / 3600.0
    cb = clean_bed_headloss(f["mediaLayers"], v, equation=f["cleanBedEquation"], apply_uc_correction=True,
                            temp_C=f["temp_C"])["total_m"]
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
