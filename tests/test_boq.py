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
        assert b.section("A") and b.section("G"), code
        assert b.section("C") or b.section("B"), code
        assert b.section("F"), code


def test_no_currency_anywhere():
    for code in TECHNOLOGY_REGISTRY:
        _, b = _boq([code])
        text = boq_to_csv(b)
        assert "$" not in text, code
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
    assert b.find("Process air blowers", "C").unit == "No."


def test_civil_breakdown_geometry():
    r, b = _boq(["bnr"])
    vol = r.engineering_summary["bnr_performance"]["reactor_volume_m3"]
    cb = CivilBasis()
    plan = b.find("BNR reactor tankage: plan area", "B").quantity
    assert abs(plan - vol / cb.side_water_depth_m) < 1.0
    # two free-standing trains at 3:1
    w = math.sqrt(vol / 2 / cb.side_water_depth_m / 3.0)
    wall_h = cb.side_water_depth_m + cb.freeboard_m
    assert abs(cb.wall_t(wall_h) - 0.12 * wall_h) < 1e-9 and abs(cb.slab_t(wall_h) - 0.15 * wall_h) < 1e-9     # sections follow wall height
    walls = 2 * 2 * (3 * w + w) * wall_h * cb.wall_t(wall_h)
    assert abs(b.find("BNR reactor tankage: wall concrete", "E").quantity - walls) < 0.5
    conc = b.find("wall concrete", "E").quantity + b.find("base slab concrete", "E").quantity
    assert abs(b.find("BNR reactor tankage: reinforcement", "E").quantity - conc * 0.145) < 0.1      # reactor or aeration tank
    clar = [i for i in b.section("E") if "larifier" in i.description]
    c_conc = sum(i.quantity for i in clar if i.unit == "m³" and "concrete" in i.description)
    c_steel = sum(i.quantity for i in clar if i.unit == "t")
    assert c_conc > 0 and abs(c_steel - c_conc * 0.060) < 0.1                                         # circular tank on a thick floor
    assert cb.rebar("tank") == 145.0 and cb.rebar("filter") == 120.0 and cb.rebar("circular") == 60.0 and cb.rebar("other") == 110.0 and cb.rebar("water_tank") == 110.0
    total = b.find("Total structural concrete", "E").quantity
    parts = sum(i.quantity for i in b.section("E") if "concrete" in i.description and "Total" not in i.description)
    assert abs(total - parts) < 0.01
    # clarifiers: two circular units covering the calculated area
    clar = b.find("Secondary clarifiers", "B")
    assert "2 circular units" in clar.basis
    assert b.find("scraper bridge", "C").quantity == 2


def test_civil_basis_is_editable():
    _, base = _boq(["bnr"])
    _, deep = _boq(["bnr"], civil_basis=CivilBasis(side_water_depth_m=6.0))
    assert deep.find("plan area", "B").quantity < base.find("plan area", "B").quantity
    _, thin = _boq(["bnr"], civil_basis=CivilBasis(wall_thickness_user_m=0.30, slab_thickness_user_m=0.40))
    assert thin.find("wall concrete", "E").quantity < base.find("wall concrete", "E").quantity
    assert any("walls 0.3 m as entered" in n and "not a structural design" in n and "Piling" in n for n in thin.civil_basis_notes)
    assert "0.40 m slab, walls 0.30 m (entered)" in thin.find("base slab concrete", "E").basis
    assert "by wall height" in base.find("base slab concrete", "E").basis
    # a thickness the user enters on a page applies to every bill built afterwards, in any module
    from core.boq.sections import set_user_sections
    try:
        set_user_sections(0.9, 1.2)
        _, entered = _boq(["bnr"])
        assert entered.find("wall concrete", "E").quantity > base.find("wall concrete", "E").quantity
        assert "1.20 m slab, walls 0.90 m (entered)" in entered.find("base slab concrete", "E").basis
    finally:
        set_user_sections(None, None)
    _, again = _boq(["bnr"])
    assert abs(again.find("wall concrete", "E").quantity - base.find("wall concrete", "E").quantity) < 1e-6


def test_operating_quantities_are_annual_and_unpriced():
    r, b = _boq(["mbr"])
    t = r.technology_results["mbr"]
    kwh = b.total("F", "kWh/yr")
    assert abs(kwh - r.engineering_summary["total_energy_kwh_day"] * 365.0) / kwh < 0.01
    sludge = b.find("Sludge disposal", "F")
    assert sludge.unit == "t DS/yr" and abs(sludge.quantity - t.sludge.biological_sludge_kgds_day * 0.365) < 1.0
    ferric = b.find("Ferric chloride", "F")
    assert ferric.unit == "kg/yr" and abs(ferric.quantity - t.chemical_consumption["ferric_chloride_kg_day"] * 365) < 1.0
    assert len([i for i in b.section("F") if "Ferric" in i.description]) == 1      # not double-listed
    repl = b.find("Membrane replacement", "F")
    area = b.find("MBR membrane cassettes", "C").quantity
    assert repl.unit == "m²" and abs(repl.quantity - area) < 1.0 and "membrane life" in repl.basis


def test_membrane_option_has_no_clarifier_lines():
    _, b = _boq(["mbr"])
    assert not [i for i in b.items if "clarifier" in i.description.lower() and i.section in "BCDE"]
    assert b.find("MBR membrane cassettes", "C").quantity > 0
    assert "5.0 m water depth" in b.find("plan area", "B").basis


def test_treatment_train_combines_technologies():
    _, single = _boq(["bnr"])
    _, train = _boq(["bnr", "cpr", "tertiary_filt"])
    assert len(train.section("C")) > len(single.section("C"))
    assert train.find("RSF filter cells", "C") and train.find("Ferric chloride", "F")
    assert train.find("Total structural concrete", "E").quantity > single.find("Total structural concrete", "E").quantity


def test_exclusions_listed_unquantified():
    _, b = _boq(["bnr"])
    f = b.section("G")
    assert len(f) >= 10 and all(i.quantity is None for i in f)
    joined = " ".join(i.description for i in f)
    for word in ("Cable", "pipework", "contingency", "Inlet works", "Buildings"):
        assert word in joined


def test_mechanical_scope_is_countable():
    r, b = _boq(["bnr"])
    t = r.technology_results["bnr"]
    c = b.section("C")
    assert not [i for i in c if i.unit.lower().startswith("kw")]          # no bare power lines
    blowers = b.find("Process air blowers", "C")
    assert blowers.quantity == 3 and "2 duty + 1 standby" in blowers.basis and "variable speed" in blowers.description
    rating = float(blowers.description.split(": ")[1].split(" kW")[0])
    absorbed = t.energy.aeration_kwh_day / 24.0
    assert 2 * rating >= absorbed * 1.5                                    # duty units cover the peak
    assert rating in (55.0, 75.0, 90.0)                                    # a standard motor size
    for name in ("Return activated sludge pumps", "Internal (nitrate) recycle pumps", "Waste activated sludge pumps",
                 "Submersible mixers", "Clarifier scraper drives", "Fine bubble diffusers", "Actuated penstocks",
                 "Actuated air control valves"):
        assert b.find(name, "C") is not None, name
    assert "87 L/s each" in b.find("Return activated sludge pumps", "C").basis   # 10 ML/d x 1.5 / 2
    diff = b.find("Fine bubble diffusers", "C").quantity
    air = b.find("Peak process air flow", "C").quantity
    assert abs(diff - air / 4.0) <= 10


def test_membrane_mechanical_scope():
    _, b = _boq(["mbr"])
    for name in ("Membrane scour air blowers", "Permeate pumps", "Mixed liquor return pumps", "Membrane trains",
                 "Membrane cleaning (CIP)", "Cassette lifting", "Fine screen drives"):
        assert b.find(name, "C") is not None, name
    assert not b.find("Clarifier scraper", "C") and not b.find("Sludge blanket", "D")
    scour = b.find("Membrane scour air blowers", "C")
    rating = float(scour.description.split(": ")[1].split(" kW")[0])
    assert rating >= 55.0                                                  # 6,900 Nm3/h at 40 kPa needs ~105 kW over two duty units
    assert not any("scour" in w for w in b.warnings)                     # process model and blower sizing agree
    r, _ = _boq(["mbr"])
    absorbed = float(scour.basis.split("; ")[-1].split(" kW absorbed")[0])
    assert abs(r.technology_results["mbr"].energy.membrane_kwh_day / 24.0 - absorbed) / absorbed < 0.05
    assert b.find("Permeate turbidity", "D").quantity == 2


def test_electrical_scope_follows_the_motor_list():
    from core.boq.me_scope import STANDARD_KVA
    _, b = _boq(["bnr"])
    connected = b.find("Connected motor load", "D").quantity
    duty = b.find("Duty motor load", "D").quantity
    running = b.find("Running load at average", "D").quantity
    assert connected > duty > running > 0
    kva = b.find("Estimated maximum demand", "D").quantity
    assert abs(kva - duty * 0.85 * 1.10 / 0.90) < 0.5
    tx = b.find("Supply transformers", "D")
    assert tx.quantity == 2 and float(tx.basis.split(" kVA")[0].replace(",", "")) in STANDARD_KVA
    assert float(tx.basis.split(" kVA")[0].replace(",", "")) >= kva * 1.25
    motors = sum(i.quantity for i in b.section("C") if " kW each" in i.description)
    assert b.find("outgoing motor starters", "D").quantity == motors
    assert b.find("Variable speed drives", "D").quantity + b.find("Direct-on-line", "D").quantity == motors
    assert b.find("Dissolved oxygen probes", "D").quantity == 4 and b.find("Sludge blanket", "D").quantity == 2
    assert b.find("PLC input/output", "D").quantity >= 100


def test_me_basis_is_editable():
    from core.boq import MEBasis
    _, base = _boq(["bnr"])
    _, big = _boq(["bnr"], me_basis=MEBasis(process_air_peak_factor=2.0, blower_standby=2))
    bb, gb = base.find("Process air blowers", "C"), big.find("Process air blowers", "C")
    assert gb.quantity == bb.quantity + 1
    assert big.find("Connected motor load", "D").quantity > base.find("Connected motor load", "D").quantity
    assert any("2 ×" in n or "2 × average" in n for n in big.me_basis_notes)


def test_generic_technology_gets_duty_standby_motors():
    _, b = _boq(["adv_reuse"])
    hp = b.find("RO high-pressure pumps", "C")
    assert hp.quantity == 2 and "1 duty + 1 standby" in hp.basis
    assert b.find("Field instruments", "D") is not None and b.find("Estimated maximum demand", "D").quantity > 0


def test_exports():
    _, b1 = _boq(["bnr"])
    _, b2 = _boq(["mbr"])
    csv_text = boq_to_csv(b1)
    assert "A. Design basis" in csv_text and "E. Civil breakdown" in csv_text and "Civil basis" in csv_text
    assert "D. Electrical, instrumentation and control" in csv_text and "Mechanical and electrical basis" in csv_text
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
