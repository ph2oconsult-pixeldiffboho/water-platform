"""
tests/test_purepoint_engine.py

PurePoint (Purified Recycled Water) reasoning engine — regression suite
=======================================================================

First automated coverage for apps/prw_app/engine. Pins the engine's
structural contract and its documented threshold logic:

  1. Result structure for every effluent preset and every class
  2. LRV arithmetic: achieved = sum of barrier credits, margin = achieved - required
  3. P99 turbidity / TSS event penalty (-0.5 log protozoa)
  4. Effluent classifier thresholds and governing constraints
  5. Class-specific warnings (PRW nitrate / ammonia / conductivity, PFAS)
  6. Status logic: LRV shortfall -> not feasible; warnings -> conditions apply
  7. WaterPoint interface sensitivities
  8. CCP table and failure-mode coverage
  9. target_classes is respected

Deliberately NOT asserted: whether any given class is feasible on the
default presets. That is an engineering calibration question, not a
structural one (see the Class C note in the housekeeping hand-over).

The engine is imported from the app folder directly so the suite runs
without Streamlit installed (apps/prw_app/__init__.py imports the UI).
"""
from __future__ import annotations
import sys
from dataclasses import fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "apps" / "prw_app"))

from engine import (  # noqa: E402
    run_full_analysis, EffluentInputs, PurePointResult, ClassResult,
    CLASSES, LRV_REQUIRED, BARRIER_CREDITS, TREATMENT_TRAINS, EFFLUENT_PRESETS,
)
from engine.reasoning.classifier import classify_effluent  # noqa: E402
from engine.reasoning.lrv import calculate_lrv, _resolve_barrier  # noqa: E402

ALL_CLASSES = ["C", "A", "A+", "PRW"]
PATHOGENS = ("protozoa", "bacteria", "virus")
_FIELD_NAMES = {f.name for f in fields(EffluentInputs)}


def _from_preset(key: str, **overrides) -> EffluentInputs:
    kw = {k: v for k, v in EFFLUENT_PRESETS[key].items() if k in _FIELD_NAMES}
    kw.update(overrides)
    return EffluentInputs(effluent_type=key, **kw)


def _clean(**overrides) -> EffluentInputs:
    """A clean, MBR-like effluent that trips no thresholds."""
    base = dict(
        turb_med=0.2, turb_p95=0.5, turb_p99=1.0,
        tss_med=1.0, tss_p95=2.0, tss_p99=4.0,
        doc_med=6.0, doc_p95=8.0, doc_p99=10.0,
        uv254_med=0.08, uv254_p95=0.12, uv254_p99=0.15,
        aoc=100.0, nh3=2.0, no3=5.0, pfas=10.0, cond=700.0,
        cec_risk="low", nitrosamine_risk="low",
    )
    base.update(overrides)
    return EffluentInputs(**base)


# ── 1. Structure ──────────────────────────────────────────────────────────

def test_constants_cover_all_classes():
    for cls in ALL_CLASSES:
        assert cls in LRV_REQUIRED, cls
        assert cls in TREATMENT_TRAINS, cls
        assert set(LRV_REQUIRED[cls]) == set(PATHOGENS)
        assert TREATMENT_TRAINS[cls]["lrv_barriers"], f"{cls}: no LRV barriers"
    assert set(ALL_CLASSES) <= set(CLASSES)


def test_lrv_requirements_tighten_with_class():
    for p in PATHOGENS:
        vals = [LRV_REQUIRED[c][p] for c in ALL_CLASSES]
        assert vals == sorted(vals), f"{p} requirement not monotonic: {vals}"


def test_every_train_barrier_has_a_credit():
    for cls in ALL_CLASSES:
        for name in TREATMENT_TRAINS[cls]["lrv_barriers"]:
            assert _resolve_barrier(name) in BARRIER_CREDITS, (
                f"{cls}: barrier '{name}' has no LRV credit (would silently score 0)")


def test_all_presets_run_with_complete_structure():
    assert EFFLUENT_PRESETS, "no presets defined"
    for key in EFFLUENT_PRESETS:
        r = run_full_analysis(_from_preset(key))
        assert isinstance(r, PurePointResult)
        assert list(r.classes) == ALL_CLASSES, key
        for cls, c in r.classes.items():
            assert isinstance(c, ClassResult)
            assert c.cls == cls
            assert isinstance(c.feasible, bool)
            assert c.status
            for d in (c.lrv_achieved, c.lrv_required, c.lrv_margin):
                assert set(d) == set(PATHOGENS), f"{key}/{cls}"
            assert c.lrv_barriers and c.train.get("steps")
            assert c.chem_matrix and c.failure_modes
        assert r.ccp_table and r.wp_sensitivities
        assert set(r.upgrade_deltas) == set(ALL_CLASSES)


# ── 2/3. LRV arithmetic and event penalty ─────────────────────────────────

def test_lrv_is_sum_of_barrier_credits():
    inp = _clean()
    for cls in ALL_CLASSES:
        lrv = calculate_lrv(inp, cls)
        assert lrv["penalty_note"] == ""
        for i, p in enumerate(PATHOGENS):
            expected = sum(BARRIER_CREDITS[_resolve_barrier(n)][i]
                           for n in TREATMENT_TRAINS[cls]["lrv_barriers"])
            assert abs(lrv["achieved"][p] - round(expected, 1)) < 1e-9, (cls, p)
            assert abs(lrv["margin"][p] - (lrv["achieved"][p] - lrv["required"][p])) < 0.051
        assert lrv["passes"] == all(lrv["achieved"][p] >= lrv["required"][p] for p in PATHOGENS)


def test_event_penalty_reduces_protozoa_only():
    for cls in ALL_CLASSES:
        base = calculate_lrv(_clean(), cls)
        for hit in (dict(turb_p99=5.1), dict(tss_p99=10.1)):
            pen = calculate_lrv(_clean(**hit), cls)
            assert pen["penalty_note"], (cls, hit)
            assert abs(base["achieved"]["protozoa"] - pen["achieved"]["protozoa"] - 0.5) < 1e-9
            assert pen["achieved"]["bacteria"] == base["achieved"]["bacteria"]
            assert pen["achieved"]["virus"] == base["achieved"]["virus"]
    # at the threshold: no penalty
    assert calculate_lrv(_clean(turb_p99=5.0, tss_p99=10.0), "A")["penalty_note"] == ""


# ── 4. Classifier ─────────────────────────────────────────────────────────

def test_classifier_clean_effluent_has_no_constraints():
    constraints, flags = classify_effluent(_clean())
    assert constraints == []
    assert set(flags.values()) == {"good"}


def test_classifier_thresholds():
    cases = [  # (field, flag key, marginal value, poor value)
        ("turb_p99", "turbidity", 10.0, 10.1),
        ("tss_p99", "tss", 15.0, 15.1),
        ("doc_med", "doc", 12.0, 12.1),
        ("uv254_p95", "uv254", 0.25, 0.26),
        ("pfas", "pfas", 100.0, 100.1),
        ("no3", "no3", 11.3, 11.4),
        ("cond", "cond", 1200.0, 1201.0),
        ("nh3", "nh3", 30.0, 30.1),
    ]
    for fld, key, marginal, poor in cases:
        c, f = classify_effluent(_clean(**{fld: marginal}))
        assert f[key] == "marginal" and c == [], (fld, f[key], c)
        c, f = classify_effluent(_clean(**{fld: poor}))
        assert f[key] == "poor" and len(c) == 1, (fld, f[key], c)


def test_classifier_risk_flags_raise_constraints():
    c, _ = classify_effluent(_clean(cec_risk="high", nitrosamine_risk="high"))
    assert len(c) == 2
    assert any("CEC" in x for x in c) and any("nitrosamine" in x.lower() for x in c)


# ── 5/6. Warnings and status ──────────────────────────────────────────────

def test_prw_only_warnings():
    r = run_full_analysis(_clean(no3=12.0, nh3=31.0, cond=1600.0))
    prw = " | ".join(r.classes["PRW"].warnings)
    assert "NO₃-N" in prw and "NH₃-N" in prw and "Conductivity" in prw
    for cls in ("C", "A", "A+"):
        assert r.classes[cls].warnings == [], cls


def test_pfas_warnings_escalate_and_skip_prw():
    lo = run_full_analysis(_clean(pfas=150.0))
    hi = run_full_analysis(_clean(pfas=250.0))
    assert len(lo.classes["A"].warnings) == 1
    assert len(hi.classes["A"].warnings) == 2
    assert lo.classes["PRW"].warnings == [] and hi.classes["PRW"].warnings == []


def test_status_follows_lrv_and_warnings():
    for inp in (_clean(), _clean(pfas=250.0, tss_p99=20.0, nitrosamine_risk="high")):
        r = run_full_analysis(inp)
        for cls, c in r.classes.items():
            lrv_ok = all(c.lrv_achieved[p] >= c.lrv_required[p] for p in PATHOGENS)
            assert c.feasible == lrv_ok, cls
            if not lrv_ok:
                assert c.status == "Requires additional barriers"
            elif c.warnings:
                assert c.status == "Feasible — conditions apply"
            else:
                assert c.status == "Feasible"


# ── 7/8/9. Interface sensitivities, CCPs, failure modes, class selection ──

def test_wp_sensitivities():
    clean = run_full_analysis(_clean()).wp_sensitivities
    assert len(clean) == 1 and clean[0]["severity"] == "Low"
    dirty = run_full_analysis(_clean(
        doc_p95=13.0, tss_p99=16.0, turb_p99=11.0, pfas=201.0, nh3=31.0,
        no3=12.0, cond=1501.0, cec_risk="high", nitrosamine_risk="high", aoc=401.0,
    )).wp_sensitivities
    assert len(dirty) == 10
    assert all(s["severity"] in ("High", "Medium") for s in dirty)
    assert all(s["parameter"] and s["impact"] for s in dirty)


def test_ccp_table_and_failure_modes():
    r = run_full_analysis(_clean())
    for row in r.ccp_table:
        for k in ("barrier", "mechanism", "ccp", "envelope", "failure"):
            assert row.get(k), f"CCP row missing '{k}': {row}"
    for cls, c in r.classes.items():
        assert {"uf_failure", "ozone_failure", "influent_spike", "uv_failure"} <= set(c.failure_modes), cls


def test_target_classes_respected():
    r = run_full_analysis(_clean(target_classes=["A+", "PRW"]))
    assert list(r.classes) == ["A+", "PRW"]


def test_potable_requirement_is_the_guideline_less_secondary_treatment():
    from engine.constants import AGWR_POTABLE_FROM_SEWAGE, SECONDARY_TREATMENT_CREDIT
    assert AGWR_POTABLE_FROM_SEWAGE == {"protozoa": 8.0, "bacteria": 8.1, "virus": 9.5}
    assert LRV_REQUIRED["PRW"] == {"protozoa": 7.5, "bacteria": 7.1, "virus": 9.0}
    # the train meets it, with half a log on protozoa only when there is no turbidity or solids event
    quiet = run_full_analysis(_clean(target_classes=["PRW"])).classes["PRW"]
    assert quiet.feasible and quiet.lrv_achieved == {"protozoa": 8.0, "bacteria": 10.0, "virus": 10.0}
    event = run_full_analysis(_clean(target_classes=["PRW"], turb_p99=12.0)).classes["PRW"]
    assert event.lrv_achieved["protozoa"] == 7.5 and event.feasible            # no margin left


def test_ro_is_credited_by_class_of_chemical_not_as_an_absolute_barrier():
    from engine.constants import (RO_CHEMICAL_CLASSES, RO_CREDIT_MIN_SALT_REJECTION, ro_chemical_class,
                                               CHEMICAL_MATRIX, TREATMENT_TRAINS, CCP_FRAMEWORK)
    assert [c["class"] for c in RO_CHEMICAL_CLASSES] == list(range(1, 11)) and RO_CREDIT_MIN_SALT_REJECTION == 0.965
    assert [c["lrv"] for c in RO_CHEMICAL_CLASSES] == [2.0, 1.5, 1.0, 0.5, 1.5, 1.0, 0.5, 0.0, 1.4, 0.6]
    # bigger and charged is better rejected; small and uncharged passes
    assert ro_chemical_class(450, charged=True)["lrv"] == 2.0 and ro_chemical_class(200.3, charged=True)["class"] == 2
    assert ro_chemical_class(133, charged=False)["class"] == 7 and ro_chemical_class(205, charged=False)["lrv"] == 1.0
    small = ro_chemical_class(75, charged=False)                     # a small uncharged molecule
    assert small["class"] == 8 and small["lrv"] == 0.0
    assert ro_chemical_class(charged=True, organic=False)["lrv"] == 1.4 and ro_chemical_class(charged=False, organic=False)["lrv"] == 0.6
    for mv in (60, 150, 300, 500):
        assert ro_chemical_class(mv, charged=True)["lrv"] >= ro_chemical_class(mv, charged=False)["lrv"]
    # the matrix no longer claims more than the classes support
    prw = {k: v["PRW"] for k, v in CHEMICAL_MATRIX.items()}
    assert "no credit" in prw["Nitrosamines"]["mechanism"] and "UV-AOP" in prw["Nitrosamines"]["mechanism"]
    assert prw["Nitrosamines"]["residual_risk"] == "Low" and "conductivity" not in prw["Nitrosamines"]["surrogate"]
    assert "1.0 to 2.0 log" in prw["PFAS"]["mechanism"] and "definitive" not in prw["Industrial organics"]["mechanism"].lower()
    note = TREATMENT_TRAINS["PRW"]["note"]
    assert "not an absolute one" in note and "ammonia" in note
    ro = next(r for r in CCP_FRAMEWORK if r["barrier"] == "RO")
    assert "96.5%" in ro["envelope"] and "flux and recovery" in ro["envelope"] and "chemical credit" in ro["ccp"]
    r = run_full_analysis(_clean(nh3=40.0, target_classes=["PRW"]))
    text = " ".join(r.classes["PRW"].warnings)
    assert "nitrification required" in text and "or RO required" not in text


def _run_all():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    passed = failed = 0
    print("\nPurePoint Engine — Test Suite")
    print("=" * 55)
    for fn in tests:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
            passed += 1
        except Exception as exc:
            print(f"  FAIL  {fn.__name__}: {exc!r}")
            failed += 1
    print(f"\n  {passed} passed, {failed} failed")
    if failed == 0:
        print("  ✅ ALL PUREPOINT ENGINE TESTS PASSED")
    else:
        print("  ❌ FAILURES DETECTED")
    return failed == 0


if __name__ == "__main__":
    sys.exit(0 if _run_all() else 1)
