"""Bill of quantities output: unpriced quantities for an estimator."""
import math
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.project.project_model import DomainType
from core.assumptions.assumptions_manager import AssumptionsManager
from domains.wastewater.domain_interface import WastewaterDomainInterface, TECHNOLOGY_REGISTRY
from domains.wastewater.input_model import WastewaterInputs
from core.boq import build_boq, boq_to_csv, boqs_to_xlsx, CivilBasis

INP = WastewaterInputs(design_flow_mld=10.0)


def _boq(codes, params=None, inp=INP, **kw):
    a = AssumptionsManager().load_defaults(DomainType.WASTEWATER)
    r = WastewaterDomainInterface(a).run_scenario(inp, codes, params or {c: {} for c in codes})
    return r, build_boq(r, inp, **kw)


def test_every_technology_produces_a_boq():
    for code in TECHNOLOGY_REGISTRY:
        _, b = _boq([code])
        assert b.section("A") and b.section("F"), code
        assert b.section("C") or b.section("B"), code
        assert b.section("E"), code


def test_no_currency_anywhere():
    for code in ("bnr", "mbr", "mabr_bnr", "adv_reuse"):
        _, b = _boq([code])
        text = boq_to_csv(b)
        body = text.split("Process assumptions")[0]          # quantities, basis and civil notes
        for token in ("$", "AUD", "capex", "CAPEX", "opex", "OPEX", "per_m2", "per_kw"):
            assert token not in body, (code, token)
        assert not any("$" in i.unit or "$" in i.description for i in b.items)


def test_process_quantities_match_the_model():
    r, b = _boq(["bnr"])
    p = r.engineering_summary["bnr_performance"]
    assert abs(b.find("BNR reactor tankage", "B").quantity - p["reactor_volume_m3"]) < 1.0
    zones = sum(i.quantity for i in b.section("B") if "of which" in i.description)
    assert abs(zones - p["reactor_volume_m3"]) < 3.0
    assert abs(b.find("Secondary clarifiers", "B").quantity - p["clarifier_area_m2"]) < 1.0
    assert b.find("Blower", "C").unit.startswith("kW")


def test_civil_breakdown_geometry():
    r, b = _boq(["bnr"])
    vol = r.engineering_summary["bnr_performance"]["reactor_volume_m3"]
    cb = CivilBasis()
    plan = b.find("BNR reactor tankage: plan area", "B").quantity
    assert abs(plan - vol / cb.side_water_depth_m) < 1.0
    # two free-standing trains at 3:1
    w = math.sqrt(vol / 2 / cb.side_water_depth_m / 3.0)
    walls = 2 * 2 * (3 * w + w) * (cb.side_water_depth_m + cb.freeboard_m) * cb.wall_thickness_m
    assert abs(b.find("BNR reactor tankage: wall concrete", "D").quantity - walls) < 0.5
    conc = b.find("wall concrete", "D").quantity + b.find("base slab concrete", "D").quantity
    assert abs(b.find("BNR reactor tankage: reinforcement", "D").quantity - conc * 0.110) < 0.1
    total = b.find("Total structural concrete", "D").quantity
    parts = sum(i.quantity for i in b.section("D") if "concrete" in i.description and "Total" not in i.description)
    assert abs(total - parts) < 0.01
    # clarifiers: two circular units covering the calculated area
    clar = b.find("Secondary clarifiers", "B")
    assert "2 circular units" in clar.basis
    assert b.find("scraper bridge", "C").quantity == 2


def test_civil_basis_is_editable():
    _, base = _boq(["bnr"])
    _, deep = _boq(["bnr"], civil_basis=CivilBasis(side_water_depth_m=6.0))
    assert deep.find("plan area", "B").quantity < base.find("plan area", "B").quantity
    _, thin = _boq(["bnr"], civil_basis=CivilBasis(wall_thickness_m=0.30))
    assert thin.find("wall concrete", "D").quantity < base.find("wall concrete", "D").quantity
    assert any("0.3 m thick" in n for n in thin.civil_basis_notes)


def test_operating_quantities_are_annual_and_unpriced():
    r, b = _boq(["mbr"])
    t = r.technology_results["mbr"]
    kwh = b.total("E", "kWh/yr")
    assert abs(kwh - r.engineering_summary["total_energy_kwh_day"] * 365.0) / kwh < 0.01
    sludge = b.find("Sludge disposal", "E")
    assert sludge.unit == "t DS/yr" and abs(sludge.quantity - t.sludge.biological_sludge_kgds_day * 0.365) < 1.0
    ferric = b.find("Ferric chloride", "E")
    assert ferric.unit == "kg/yr" and abs(ferric.quantity - t.chemical_consumption["ferric_chloride_kg_day"] * 365) < 1.0
    assert len([i for i in b.section("E") if "Ferric" in i.description]) == 1      # not double-listed
    repl = b.find("Membrane replacement", "E")
    area = b.find("MBR membrane cassettes", "C").quantity
    assert repl.unit == "m²" and abs(repl.quantity - area) < 1.0 and "membrane life" in repl.basis


def test_membrane_option_has_no_clarifier_lines():
    _, b = _boq(["mbr"])
    assert not [i for i in b.items if "clarifier" in i.description.lower() and i.section in "BCD"]
    assert b.find("MBR membrane cassettes", "C").quantity > 0
    assert "5.0 m water depth" in b.find("plan area", "B").basis


def test_treatment_train_combines_technologies():
    _, single = _boq(["bnr"])
    _, train = _boq(["bnr", "cpr", "tertiary_filt"])
    assert len(train.section("C")) > len(single.section("C"))
    assert train.find("RSF filter cells", "C") and train.find("Ferric chloride", "E")
    assert train.find("Total structural concrete", "D").quantity > single.find("Total structural concrete", "D").quantity


def test_exclusions_listed_unquantified():
    _, b = _boq(["bnr"])
    f = b.section("F")
    assert len(f) >= 10 and all(i.quantity is None for i in f)
    joined = " ".join(i.description for i in f)
    for word in ("Electrical", "pipework", "contingency", "Inlet works", "Buildings"):
        assert word in joined


def test_exports():
    _, b1 = _boq(["bnr"])
    _, b2 = _boq(["mbr"])
    csv_text = boq_to_csv(b1)
    assert "A. Design basis" in csv_text and "D. Civil breakdown" in csv_text and "Civil basis" in csv_text
    from openpyxl import load_workbook
    with tempfile.TemporaryDirectory() as d:
        path = boqs_to_xlsx([b1, b2], str(Path(d) / "boq.xlsx"))
        wb = load_workbook(path)
        assert len(wb.sheetnames) == 2
        cells = [c.value for ws in wb for row in ws.iter_rows() for c in row if c.value is not None]
        assert not any(isinstance(v, str) and "$" in v for v in cells[:400])
        assert any(v == "Quantity" for v in cells) and not any(v in ("Rate", "Amount") for v in cells)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t(); print(f"  ✅ {t.__name__}")
        except Exception as e:                                   # noqa: BLE001
            failed += 1; print(f"  ❌ {t.__name__}: {e!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
