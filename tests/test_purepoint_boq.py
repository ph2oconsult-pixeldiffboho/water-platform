"""
PurePoint bill of quantities per reuse class, hand-checked.

Reference case: 10 ML/d product water, peak factor 1.2 (design 12 ML/d = 500 m³/h), default effluent.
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
from apps.prw_app.engine.reasoning import EffluentInputs, run_reasoning_engine
from apps.prw_app.engine.boq import build_prw_boq, build_all_prw_boqs, ReuseBasis, TRAIN_TECHNOLOGIES, EXCLUSIONS

CURRENCY = re.compile(r"\$|AUD|CAPEX|OPEX|NPV|\bcost|\bprice", re.I)
HARNESS = str(ROOT / "tests" / "support" / "purepoint_harness.py")


def _inp(**kw):
    return EffluentInputs(project_name="Test scheme", product_flow_mld=10.0, peak_factor=1.2, **kw)


def _q(boq, text, section=None):
    i = boq.find(text, section)
    assert i is not None, text
    return i.quantity


def test_engine_attaches_a_boq_to_every_class():
    res = run_reasoning_engine(_inp())
    assert list(res.classes) == ["C", "A", "A+", "PRW"]
    for cls, cr in res.classes.items():
        assert cr.boq is not None, (cls, cr.boq_error)
        for s in "ABCDEFG":
            assert cr.boq.section(s), (cls, s)
        assert len(cr.boq.section("G")) == len(EXCLUSIONS)
        refs = [i.ref for i in cr.boq.items]
        assert len(refs) == len(set(refs)), cls
        for i in cr.boq.items:
            assert i.quantity is None or (math.isfinite(i.quantity) and i.quantity >= 0), (cls, i.description)


def test_the_flow_basis_does_not_change_the_class_assessment():
    a = run_reasoning_engine(_inp())
    b = run_reasoning_engine(EffluentInputs(project_name="Test scheme", product_flow_mld=80.0, peak_factor=1.5))
    for cls in a.classes:
        assert a.classes[cls].status == b.classes[cls].status
        assert a.classes[cls].lrv_achieved == b.classes[cls].lrv_achieved


def test_potable_reuse_train_sizing():
    boq = build_prw_boq(_inp(), "PRW")
    assert _q(boq, "Design flow", "A") == 12.0
    assert abs(_q(boq, "Feed water required at design flow", "A") - 12 / 0.80 / 0.92) < 0.01      # 16.3 ML/d
    # MF/UF delivers the RO feed: 500 ÷ 0.80 = 625 m³/h → 625,000 ÷ 45 ÷ 0.92 = 15,097 m², 5 trains with one out
    assert abs(_q(boq, "MF/UF membrane area installed", "C") - 625000 / 45 / 0.92 * 5 / 4) < 1.0
    # RO: 500,000 L/h ÷ 18 = 27,778 m² → 751 elements → 108 vessels of 7
    assert _q(boq, "RO pressure vessels", "C") == 108
    assert _q(boq, "RO membrane elements", "C") == 756
    assert abs(_q(boq, "Concentrate to brine management", "B") - 10000 * (1 / 0.80 - 1)) < 0.5     # 2,500 m³/d
    assert abs(_q(boq, "product water storage", "B") - 10000 * 12 / 24) < 0.1                      # 5,000 m³
    assert abs(_q(boq, "Hydrated lime", "F") - 40 * 10 * 365 / 1000) < 0.01                        # 146 t/yr
    assert boq.find("Re-mineralisation: carbon dioxide", "C") is not None
    assert boq.find("UV advanced oxidation reactors", "C") is not None


def test_ro_antiscalant_is_listed_and_scales_with_feed():
    boq = build_prw_boq(_inp(), "PRW")
    assert boq.find("RO antiscalant storage and dosing system", "C") is not None
    # 3 mg/L on the RO feed: 10 ML/d average product ÷ 0.80 recovery = 12.5 ML/d → 37.5 kg/d → 13.7 t/yr
    assert abs(_q(boq, "Membrane antiscalant", "F") - 3.0 * 10 / 0.80 * 365 / 1000) < 0.01
    assert build_prw_boq(_inp(), "A").find("Membrane antiscalant", "F") is None


def test_ozone_dose_follows_dissolved_organic_carbon():
    a = build_prw_boq(_inp(doc_med=10.0), "A")
    gen = a.find("Ozone generators", "C")
    assert "4.0 kg O₃/h" in gen.basis and "8 mg/L" in gen.basis                                    # 0.8 × 10 × 500 / 1000
    low = build_prw_boq(_inp(doc_med=2.0), "A")
    assert "3 mg/L" in low.find("Ozone generators", "C").basis                                     # floor


def test_class_c_filtration_and_class_a_plus_peroxide():
    c = build_prw_boq(_inp(), "C")
    area = _q(c, "Rapid gravity filters: filtering area installed", "B")
    assert abs(area - 500 / 6.0 / 3 * 4) < 0.1                                                     # 6 m/h, 4 filters
    assert c.find("Gravity thickeners", "B") is not None
    ap = build_prw_boq(_inp(), "A+")
    assert abs(_q(ap, "Hydrogen peroxide (ozone-AOP)", "F") - 0.5 * 8 * 10 * 365 / 1000) < 0.01    # 14.6 t/yr
    assert ap.find("GAC contactors: bed area installed", "B") is not None
    assert ap.find("UV disinfection reactors", "C") is not None


def test_civil_total_includes_the_storage_tank():
    boq = build_prw_boq(_inp(), "A")
    parts = sum(i.quantity for i in boq.section("E")
                if i.unit == "m³" and ("wall concrete" in i.description or "slab concrete" in i.description))
    assert abs(_q(boq, "Total structural concrete", "E") - parts) < 0.01
    assert boq.section("E")[-1].description.startswith("Total structural concrete")


def test_electricity_comes_from_the_equipment_list_only():
    boq = build_prw_boq(_inp(), "PRW")
    assert boq.find("Electricity, process model") is None
    kw = _q(boq, "Running load at average conditions", "D")
    assert abs(_q(boq, "Electricity, from the equipment list", "F") - kw * 8.76) < 0.5


def test_basis_is_editable_and_scales_with_flow():
    base = build_prw_boq(_inp(), "PRW")
    tight = build_prw_boq(_inp(), "PRW", basis=ReuseBasis(ro_recovery=0.70))
    assert _q(tight, "Concentrate to brine management", "B") > _q(base, "Concentrate to brine management", "B")
    big = build_prw_boq(EffluentInputs(product_flow_mld=50.0, peak_factor=1.2), "PRW")
    assert abs(_q(big, "RO membrane elements", "C") / _q(base, "RO membrane elements", "C") - 5.0) < 0.05


def test_no_currency_and_workbook_of_all_classes():
    boqs = build_all_prw_boqs(_inp())
    assert set(boqs) == set(TRAIN_TECHNOLOGIES)
    for cls, boq in boqs.items():
        assert not CURRENCY.search(boq_to_csv(boq)), cls
        assert any("generic concept-stage" in n for n in boq.process_assumptions)
    with tempfile.TemporaryDirectory() as d:
        from openpyxl import load_workbook
        path = boqs_to_xlsx(list(boqs.values()), os.path.join(d, "boq.xlsx"))
        assert len(load_workbook(path).sheetnames) == 4


def test_pages_and_report_show_the_boq():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(HARNESS, default_timeout=180)
    at.session_state["pp_page"] = "treatment_trains"
    at.run()
    assert not at.exception, [str(e.value)[:200] for e in at.exception]
    labels = [e.label for e in at.expander]
    for cls in ("C", "A", "A+", "PRW"):
        assert f"Bill of quantities — Class {cls}" in labels
    at.session_state["pp_page"] = "project_setup"
    at.run()
    assert not at.exception
    assert any("Product water flow" in n.label for n in at.number_input)
    from apps.prw_app.pages.page_07_report import _build_report
    text = _build_report(run_reasoning_engine(_inp()))
    assert "## 11. Bill of Quantities" in text and "RO pressure vessels" in text
    assert not re.search(r"\$\s?\d|CAPEX|OPEX", text)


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
