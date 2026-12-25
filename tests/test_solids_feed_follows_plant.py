"""Digestion and thermal treatment take their feed from the plant, not a fixed default (Blue Team finding W5)."""
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from core.project.project_model import DomainType                      # noqa: E402
from core.assumptions.assumptions_manager import AssumptionsManager    # noqa: E402
from domains.wastewater.domain_interface import WastewaterDomainInterface, STANDALONE_SLUDGE_YIELD_KGDS_PER_KG_BOD  # noqa: E402
from domains.wastewater.input_model import WastewaterInputs            # noqa: E402


def _run(flow, seq, params=None, **kw):
    iface = WastewaterDomainInterface(AssumptionsManager().load_defaults(DomainType.WASTEWATER))
    return iface.run_scenario(WastewaterInputs(design_flow_mld=flow, **kw), seq, params or {})


def _feed(r, code):
    return r.technology_results[code].performance.additional


def test_standalone_feed_scales_with_flow_and_strength():
    for code in ("ad_chp", "thermal_biosolids"):
        small, big = _run(2.0, [code]), _run(20.0, [code])
        s, b = small.technology_results[code].sludge.total_kgds_day, big.technology_results[code].sludge.total_kgds_day
        assert s > 0 and abs(b / s - 10.0) < 0.05, (code, s, b)
        assert "estimated" in _feed(big, code)["feed_basis"]
        strong = _run(20.0, [code], influent_bod_mg_l=500.0)
        assert strong.technology_results[code].sludge.total_kgds_day > b * 1.9
    assert STANDALONE_SLUDGE_YIELD_KGDS_PER_KG_BOD == 0.85


def test_feed_is_the_liquid_stream_sludge_when_one_is_in_the_scenario():
    r = _run(10.0, ["bnr", "ad_chp"])
    made = r.technology_results["bnr"].sludge.total_kgds_day
    note = _feed(r, "ad_chp")["feed_basis"]
    assert f"{made:,.0f} kg DS/day" in note and "liquid stream" in note
    # digestion destroys solids: what leaves is less than what went in
    assert 0 < r.technology_results["ad_chp"].sludge.total_kgds_day < made


def test_thermal_after_digestion_takes_the_digested_sludge():
    r = _run(10.0, ["bnr", "ad_chp", "thermal_biosolids"])
    digested = r.technology_results["ad_chp"].sludge.total_kgds_day
    assert f"{digested:,.0f} kg DS/day" in _feed(r, "thermal_biosolids")["feed_basis"]


def test_a_feed_the_user_enters_is_kept():
    r = _run(10.0, ["bnr", "ad_chp"], {"ad_chp": {"feed_kgds_day": 4000.0}})
    assert "feed_basis" not in _feed(r, "ad_chp")
    assert r.technology_results["ad_chp"].sludge.total_kgds_day > 0


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    bad = 0
    for fn in fns:
        try:
            fn(); print(f"  PASS {fn.__name__}")
        except Exception as e:                                           # noqa: BLE001
            bad += 1; print(f"  FAIL {fn.__name__}: {e!r}")
    print(f"{len(fns) - bad}/{len(fns)} passed")
    sys.exit(1 if bad else 0)
