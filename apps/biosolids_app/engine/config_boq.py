"""
BioPoint — bill of quantities per digestion configuration.

The configuration comparison (engine/mad_compare.py) works on an existing digestion plant
and compares upgrades to it. Each configuration carries a list of the equipment it adds.
This module turns that list into an unpriced bill of quantities in the sections WaterPoint
uses (core/boq), attaching the duty the comparison calculated to each item: throughput,
steam demand, generation, cake output, polymer use and the sidestream nitrogen load.

The existing digesters are retained in every configuration, so no new tankage is listed
beyond cake storage. Equipment is given by duty, not by supplier model or size.

No rates, amounts or currency appear anywhere in a BoQ.
"""
from __future__ import annotations

import re
from typing import Dict, List

from core.boq.boq import BillOfQuantities, BoQItem

CAKE_STORAGE_DAYS = 3.0
CAKE_DENSITY_T_M3 = 1.05

EXCLUSIONS = [
    "Existing digesters, gas system and dewatering plant, and any refurbishment they need",
    "Buildings, structures, foundations and civil works for the new equipment",
    "Interconnecting pipework, steam and condensate systems, valves and supports",
    "Electrical supply, switchgear, cabling and control system integration",
    "Odour control beyond the items listed, and hazardous-area equipment",
    "Upgrades to the mainstream plant to take the return load, unless sidestream treatment is listed",
    "Staging, temporary works and bypass arrangements on an operating plant",
    "Commissioning, performance testing, spares and training",
    "Labour, maintenance and consumables other than those in section F",
]


def _clean(label: str) -> str:
    return " ".join(str(label).split())


def _no_cost(text: str) -> str:
    """Scope text was written when BioPoint estimated cost: drop any sentence that talks about it."""
    try:
        from engine.report_filter import scrub
    except ImportError:
        from .report_filter import scrub
    return scrub(_clean(text)) or ""


def build_config_boq(cr, site) -> BillOfQuantities:
    """cr: mad_compare.ConfigResult; site: mad_compare.ComparisonSiteInputs."""
    ds = float(site.ps_ds_tpd + site.was_ds_tpd)
    title = _clean(cr.config_label)
    boq = BillOfQuantities(
        title=title, technology_codes=[cr.config_id],
        process_assumptions=[
            "The existing digesters are retained; no new digester volume is added in any configuration.",
            "Equipment comes from the configuration's scope list, with the duty calculated by the comparison attached. "
            "Items marked duty + standby are counted as two.",
            f"Cake storage: {CAKE_STORAGE_DAYS:g} days at {CAKE_DENSITY_T_M3:g} t/m³ where the scope includes a silo.",
            "Duties are screening-grade (±20%). Supplier selection sets the real unit sizes.",
        ])
    counters: Dict[str, int] = {}

    def add(section, description, quantity, unit, basis=""):
        counters[section] = counters.get(section, 0) + 1
        q = None if quantity is None else float(quantity)
        boq.items.append(BoQItem(section, f"{section}{counters[section]:02d}", description, q, unit, basis))

    # A — design basis
    add("A", "Primary sludge", site.ps_ds_tpd, "t dry solids/d", "input")
    add("A", "Waste activated sludge", site.was_ds_tpd, "t dry solids/d", "input")
    add("A", "Total sludge to digestion", ds, "t dry solids/d", "sum")
    add("A", "Configuration", None, "", _no_cost(getattr(cr, "capex_scope_summary", "") or "") or title)
    add("A", "Biosolids class", None, "", cr.pathogen_class)
    add("A", "Biogas", cr.biogas_m3_per_d, "m³/d", f"{cr.biogas_uplift_pct:+.1f}% against the base case")
    add("A", "Dewatered cake", cr.cake_ds_pct, "% dry solids", "from the comparison")

    # B — tankage
    add("B", "Existing primary sludge digester volume, retained", site.ps_volume_m3, "m³", "existing asset, no new work")
    add("B", "Existing waste activated sludge digester volume, retained", site.was_volume_m3, "m³", "existing asset, no new work")

    # C — mechanical: the configuration's own scope list with duties attached
    for raw in (cr.equipment_list or []):
        text = _no_cost(raw)
        if not text:
            continue
        low = text.lower()
        if low.startswith(("no new", "possible")):
            add("C", text, None, "", "optional or not required")
            continue
        qty = 2 if re.search(r"duty\s*(?:\+|and)\s*standby", low) else 1
        basis = "from the configuration scope"
        if "hydrolysis reactors" in low or "thp" in low and "boiler" not in low:
            basis = f"thermal hydrolysis of {ds:,.1f} t dry solids/d"
        if "boiler" in low:
            basis = (f"steam demand {cr.thp_steam_demand_kw:,.0f} kW thermal" if cr.thp_steam_demand_kw > 0
                     else "steam demand not calculated for this configuration")
        if "centrifuge" in low:
            basis = f"{ds / 24.0:,.2f} t dry solids/h continuous" + ("; final cake " + f"{cr.wet_cake_t_per_day:,.1f} wet t/d" if "final" in low else "")
        if "polymer" in low:
            dose = cr.polymer_kg_per_tds or site.polymer_dose_kg_per_tds
            basis = f"{dose * ds:,.0f} kg polymer/d at {dose:g} kg per t dry solids"
        if "silo" in low or "storage" in low:
            v = cr.wet_cake_t_per_day * CAKE_STORAGE_DAYS / CAKE_DENSITY_T_M3
            basis = f"{v:,.0f} m³ for {CAKE_STORAGE_DAYS:g} days of {cr.wet_cake_t_per_day:,.1f} wet t/d"
            add("B", "Cake storage silo", v, "m³", f"{CAKE_STORAGE_DAYS:g} days of cake at {CAKE_DENSITY_T_M3:g} t/m³")
        if "conveyor" in low:
            basis = f"{cr.wet_cake_t_per_day:,.1f} wet t/d"
        add("C", re.sub(r"\s*(?:[—-]\s*|\()duty\s*\+\s*standby\)?", "", text).strip(), qty, "No.",
            basis + ("; duty + standby" if qty == 2 else ""))
    add("C", "Combined heat and power capacity required", cr.elec_gross_kw, "kWe",
        f"gross generation from {cr.biogas_m3_per_d:,.0f} m³/d of biogas; check against the installed units")
    if cr.sidestream_treatment_reqd:
        o2 = cr.centrate_nh4_kg_per_d * site.o2_per_kg_n_nitrified
        add("C", "Sidestream nitrogen treatment plant", 1, "No.",
            f"{cr.centrate_nh4_kg_per_d:,.0f} kg ammonia-N/d ({cr.centrate_pct_of_plant_tkn:.0f}% of plant TKN); "
            f"up to {o2:,.0f} kg O2/d if fully nitrified; tankage and aeration not sized")

    # D — electrical
    add("D", "Net electricity generated", cr.elec_net_kw, "kW", "after parasitic loads; positive is export")
    add("D", "Electrical and control scope for the new equipment", None, "",
        "not itemised: take the connected load from the supplier's motor list")

    # F — annual operating quantities
    add("F", "Wet cake to disposal", cr.wet_cake_t_per_year, "wet t/yr", f"at {cr.cake_ds_pct:g}% dry solids")
    add("F", "Truck loads", cr.trucks_per_day * 365.0, "loads/yr", f"{cr.trucks_per_day:.1f} per day")
    add("F", "Haulage", cr.wet_cake_t_per_year * site.transport_km, "t·km/yr", f"{site.transport_km:g} km to disposal")
    add("F", "Net electricity", cr.elec_annual_mwh, "MWh/yr", "positive is export")
    dose = cr.polymer_kg_per_tds or site.polymer_dose_kg_per_tds
    add("F", "Dewatering polymer", dose * ds * 365.0 / 1000.0, "t/yr", f"{dose:g} kg per t dry solids")
    add("F", "Centrate ammonia-N returned", cr.centrate_nh4_kg_per_d * 365.0 / 1000.0, "t N/yr", "to the mainstream plant or sidestream treatment")
    add("F", "Net greenhouse gas emissions", cr.net_ghg_t_co2e_per_yr, "t CO₂e/yr", "scopes 1 to 3, from the comparison")

    for text in EXCLUSIONS:
        add("G", text, None, "", "not quantified by BioPoint")
    return boq


def build_config_boqs(result) -> List[BillOfQuantities]:
    return [build_config_boq(result.configs[k], result.site) for k in result.included_ids]
