"""
BioPoint — unpriced quantities per pathway.

For each evaluated pathway this sets out what the engine quantifies, on an annual basis,
so an estimator with local market and project knowledge can price it:

  capital scope     the duty the plant must be built for (throughput, evaporative duty,
                    CHP capacity); equipment is not sized
  operating         residuals to disposal, haulage, purchased energy and fuel, energy
                    recovered, product tonnage, carbon

Nothing here is in currency.
"""

TRUCK_PAYLOAD_T = 20.0      # wet tonnes per load, as in engine/logistics.py
DAYS = 365.0

COLUMNS = [
    ("Pathway", ""),
    ("Feed (tDS/d)", "capital"),
    ("Dryer duty (kg water/h)", "capital"),
    ("Dryer type", "capital"),
    ("CHP capacity (kWe)", "capital"),
    ("Residual to disposal (wet t/yr)", "operating"),
    ("Residual solids (tDS/yr)", "operating"),
    ("Truck loads (/yr)", "operating"),
    ("Haulage (t·km/yr)", "operating"),
    ("Purchased drying energy (MWh/yr)", "operating"),
    ("Process power (MWh/yr)", "operating"),
    ("Auxiliary fuel (GJ/yr)", "operating"),
    ("Energy recovered (MWh/yr)", "operating"),
    ("Net energy (MWh/yr)", "operating"),
    ("Product", "operating"),
    ("Product (t/yr)", "operating"),
    ("CO₂e emitted (t/yr)", "operating"),
    ("CO₂e stored or avoided (t/yr)", "operating"),
]

NOT_QUANTIFIED = [
    "Equipment sizing, buildings, civil works and site services",
    "Labour, maintenance and consumables other than energy and fuel",
    "Polymer and chemical use (see the Config Comparison page for digestion options)",
    "Disposal gate fees, product prices, energy tariffs and carbon prices",
]


def _g(obj, name, default=0.0):
    v = getattr(obj, name, default) if obj is not None else default
    return default if v is None else v


def pathway_quantities(fs) -> dict:
    """Annual quantities for one flowsheet."""
    mb, dc, eb = fs.mass_balance, fs.drying_calc, fs.energy_balance
    cb, pp = fs.carbon_balance, fs.product_pathway
    km = _g(getattr(fs.inputs, "assets", None), "average_transport_distance_km", 0.0) if fs.inputs else 0.0
    residual_wet_yr = _g(mb, "residual_wet_mass_tpd") * DAYS
    return {
        "Pathway": fs.name,
        "Feed (tDS/d)": round(_g(mb, "ds_in_tpd"), 2),
        "Dryer duty (kg water/h)": round(_g(dc, "water_removed_kg_per_day") / 24.0, 0) if _g(dc, "drying_required", False) else 0,
        "Dryer type": (_g(dc, "dryer_type", "") or "—") if _g(dc, "drying_required", False) else "—",
        "CHP capacity (kWe)": round(_g(eb, "chp_capacity_kwe"), 0),
        "Residual to disposal (wet t/yr)": round(residual_wet_yr, 0),
        "Residual solids (tDS/yr)": round(_g(mb, "residual_ds_tpd") * DAYS, 0),
        "Truck loads (/yr)": round(residual_wet_yr / TRUCK_PAYLOAD_T, 0),
        "Haulage (t·km/yr)": round(residual_wet_yr * km, 0),
        "Purchased drying energy (MWh/yr)": round(_g(dc, "net_external_drying_energy_kwh_per_day") * DAYS / 1000.0, 0),
        "Process power (MWh/yr)": round(_g(eb, "process_parasitic_kwh_per_day") * DAYS / 1000.0, 0),
        "Auxiliary fuel (GJ/yr)": round(_g(eb, "auxiliary_fuel_kwh_per_day") * DAYS * 0.0036, 0),
        "Energy recovered (MWh/yr)": round(_g(eb, "energy_recovered_kwh_per_day") * DAYS / 1000.0, 0),
        "Net energy (MWh/yr)": round(_g(eb, "net_energy_kwh_per_day") * DAYS / 1000.0, 0),
        "Product": _g(pp, "product_type", "") or "—",
        "Product (t/yr)": round(_g(pp, "product_quantity_tpd") * DAYS, 0),
        "CO₂e emitted (t/yr)": round(_g(cb, "co2e_emitted_t_per_day") * DAYS, 0),
        "CO₂e stored or avoided (t/yr)": round((_g(cb, "co2e_sequestered_t_per_day") + _g(cb, "co2e_avoided_t_per_day")) * DAYS, 0),
    }


def all_quantities(flowsheets) -> list:
    return [pathway_quantities(fs) for fs in flowsheets]


def columns(kind: str) -> list:
    """Column names for 'capital' or 'operating', with Pathway first."""
    return ["Pathway"] + [c for c, k in COLUMNS if k == kind]


def quantities_to_csv(rows: list) -> str:
    import csv, io
    buf = io.StringIO()
    cols = [c for c, _ in COLUMNS]
    w = csv.DictWriter(buf, fieldnames=cols)
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in cols})
    return buf.getvalue()
