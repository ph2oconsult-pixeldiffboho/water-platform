"""
AquaPoint — unpriced quantities.

AquaPoint does not report capital cost, operating cost in currency or lifecycle cost
(see core/costing/cost_mode.py). This module sets out what the engine does quantify, so an
estimator with local market and project knowledge can price it:

  A  Design basis
  B  Capital scope — the unit processes in the train and their design duty, and the
     chemical systems with daily and annual product volumes for storage and delivery sizing
  C  Annual operating quantities — energy and chemicals
  D  Not quantified — scope the engine does not size

AquaPoint selects and screens a treatment train; it does not size tanks, filters or
membranes. Section B therefore lists scope and duty, not dimensions.
"""
from .constants import TECHNOLOGIES

NOT_QUANTIFIED = [
    ("Process unit sizing", "Tank volumes, filter and clarifier areas, membrane area, contactor dimensions"),
    ("Civil and structural", "Earthworks, concrete, buildings, pipework, roads, site services"),
    ("Mechanical and electrical", "Equipment lists, installed power, switchboards, instrumentation and control"),
    ("Media and membranes", "First fill and replacement quantities for filter media, GAC and membranes"),
    ("Residuals handling", "Sludge and waste stream volumes beyond the allowances in the residuals assessment"),
    ("Labour and maintenance", "Staffing, spares and maintenance effort"),
    ("Owner's and delivery costs", "Design, approvals, land, contingency, escalation"),
]


def _row(section, item, description, quantity, unit, basis=""):
    return {"Section": section, "Item": item, "Description": description,
            "Quantity": quantity, "Unit": unit, "Basis": basis}


def build_quantities(inputs: dict, results: dict) -> dict:
    """Return {"rows": [...], "sections": {...}} for the current analysis."""
    flow = float(inputs.get("flow_ML_d", 0) or 0)
    peak_factor = float(inputs.get("peak_factor", 0) or 0)
    techs = list(inputs.get("selected_technologies", []) or [])
    rows = []

    # A — design basis
    rows.append(_row("A Design basis", "A1", "Average day flow", round(flow, 2), "ML/d", "Project setup"))
    if peak_factor:
        rows.append(_row("A Design basis", "A2", "Peak day flow", round(flow * peak_factor, 2), "ML/d",
                         f"Peak factor {peak_factor:g}"))
    rows.append(_row("A Design basis", "A3", "Annual production", round(flow * 365, 0), "ML/yr", "Average day flow × 365"))
    rows.append(_row("A Design basis", "A4", "Unit processes in train", len(techs), "No.", "Technology selection"))

    # B — capital scope: unit processes
    for i, t in enumerate(techs, start=1):
        label = TECHNOLOGIES.get(t, {}).get("label", t)
        rows.append(_row("B Capital scope — unit processes", f"B1.{i}", label, round(flow, 2), "ML/d",
                         "Design duty: average day flow; unit not sized"))

    # B — capital scope: chemical systems
    chems = (results.get("chemical_use", {}) or {}).get("chemicals", {}) or {}
    for i, (key, c) in enumerate(chems.items(), start=1):
        conc = c.get("concentration_pct", 100)
        rows.append(_row("B Capital scope — chemical systems", f"B2.{i}",
                         f"{c.get('label', key)} storage and dosing",
                         c.get("daily_m3_commercial", 0), "m³/d product",
                         f"Dose {c.get('dose_mg_L', 0):g} mg/L; product at {conc:g}% w/w"))

    # C — annual operating quantities
    en = results.get("energy", {}) or {}
    mwh = en.get("annual_energy_MWh", {}) or {}
    spec = en.get("specific_energy_kWh_ML", {}) or {}
    rows.append(_row("C Annual operating quantities", "C1", "Electricity (typical)", mwh.get("typical", 0), "MWh/yr",
                     f"{spec.get('typical', 0):g} kWh/ML"))
    rows.append(_row("C Annual operating quantities", "C1a", "Electricity (low to high)",
                     f"{mwh.get('low', 0):g} to {mwh.get('high', 0):g}", "MWh/yr",
                     f"{spec.get('low', 0):g} to {spec.get('high', 0):g} kWh/ML"))
    for i, (key, c) in enumerate(chems.items(), start=2):
        rows.append(_row("C Annual operating quantities", f"C{i}", c.get("label", key),
                         round(c.get("annual_kg_pure", c.get("annual_kg", 0)) / 1000.0, 1), "t/yr (100%)",
                         f"{round(c.get('annual_kg_commercial', 0) / 1000.0, 1):g} t/yr as product; "
                         f"{c.get('annual_m3_commercial', 0):g} m³/yr"))

    # D — not quantified
    for i, (item, desc) in enumerate(NOT_QUANTIFIED, start=1):
        rows.append(_row("D Not quantified", f"D{i}", item, "", "", desc))

    sections = {}
    for r in rows:
        sections.setdefault(r["Section"], []).append(r)
    total_chem_t = round(sum(c.get("annual_kg_pure", c.get("annual_kg", 0)) for c in chems.values()) / 1000.0, 1)
    return {
        "rows": rows,
        "sections": sections,
        "annual_energy_MWh": mwh.get("typical", 0),
        "annual_chemicals_t": total_chem_t,
    }


def quantities_to_csv(q: dict) -> str:
    import csv, io
    buf = io.StringIO()
    cols = ["Section", "Item", "Description", "Quantity", "Unit", "Basis"]
    w = csv.DictWriter(buf, fieldnames=cols)
    w.writeheader()
    for r in q.get("rows", []):
        w.writerow({k: r.get(k, "") for k in cols})
    return buf.getvalue()
