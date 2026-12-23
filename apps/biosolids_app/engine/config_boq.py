"""
BioPoint — bill of quantities per digestion configuration.

The configuration comparison (engine/mad_compare.py) works on an existing digestion plant
and compares upgrades to it. Each configuration carries a list of the equipment it adds.
This module turns that list into an unpriced bill of quantities in the sections WaterPoint
uses (core/boq), attaching the duty the comparison calculated to each item: throughput,
steam demand, generation, cake output, polymer use and the sidestream nitrogen load.

The existing digesters are retained in every configuration, so the only new tankage is
cake storage and, where the return load needs it, sidestream nitrogen treatment, which is
sized from the centrate ammonia load (engine/sidestream.py) with its electrical and civil
quantities. Other equipment is given by duty, not by supplier model or size.

No rates, amounts or currency appear anywhere in a BoQ.
"""
from __future__ import annotations

import re
from typing import Dict, List

import math

from core.boq.boq import BillOfQuantities, BoQItem, CivilBasis
from core.boq.me_scope import MEBasis, MotorGroup, electrical_scope, std_motor

try:
    from engine.sidestream import SidestreamBasis, size_sidestream, sidestream_scope
except ImportError:                                        # imported as a package
    from .sidestream import SidestreamBasis, size_sidestream, sidestream_scope

CAKE_STORAGE_DAYS = 3.0
CAKE_DENSITY_T_M3 = 1.05

EXCLUSIONS = [
    "Existing digesters, gas system and dewatering plant, and any refurbishment they need",
    "Buildings, structures, foundations and civil works for the new equipment, other than the sidestream tanks",
    "Interconnecting pipework, steam and condensate systems, valves and supports",
    "Cable, cable ladder and conduit, earthing, and integration with the existing control system",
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


def build_config_boq(cr, site, base=None, sidestream_basis=None, civil_basis=None, me_basis=None) -> BillOfQuantities:
    """
    cr: mad_compare.ConfigResult; site: mad_compare.ComparisonSiteInputs;
    base: the base-case ConfigResult, to find the electrical load this configuration adds.
    """
    cb = civil_basis or CivilBasis()
    mb = me_basis or MEBasis()
    sb = sidestream_basis or SidestreamBasis(o2_per_kg_n=site.o2_per_kg_n_nitrified, alkalinity_per_kg_n=site.alk_per_kg_n)
    motors = []
    instruments = []
    conc_total = 0.0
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
    sidestream_f = []
    if cr.sidestream_treatment_reqd and cr.centrate_nh4_kg_per_d > 0:
        sz = size_sidestream(n_load_kg_d=cr.centrate_nh4_kg_per_d, basis=sb)
        sc = sidestream_scope(sz, sb, cb)
        add("C", "Sidestream nitrogen treatment plant", 1, "No.",
            f"{cr.centrate_nh4_kg_per_d:,.0f} kg ammonia-N/d ({cr.centrate_pct_of_plant_tkn:.0f}% of plant TKN); "
            "sized in the lines that follow")
        for sec in ("B", "C", "E"):
            for line in sc[sec]:
                add(sec, *line)
        conc_total += sc["concrete"]
        motors.extend(sc["motors"])
        instruments.extend(sc["instruments"])
        sidestream_f = sc["F"]
        boq.process_assumptions.extend(sb.notes())
        boq.warnings.append(
            f"{title}: the return liquor carries {cr.centrate_pct_of_plant_tkn:.0f}% of plant TKN. Sidestream treatment is "
            "sized here; whether it is needed depends on the mainstream plant's spare nitrification capacity.")

    # the electrical load this configuration adds to the plant, from the comparison's own parasitic power
    parasitic = max(cr.elec_gross_kw - cr.elec_net_kw, 0.0)
    base_parasitic = max(base.elec_gross_kw - base.elec_net_kw, 0.0) if base is not None else 0.0
    added = max(parasitic - base_parasitic, 0.0)
    if added > 0.5:
        rating = std_motor(added * 1.10)
        motors.append(MotorGroup("New process equipment (configuration total)", 1, 0, rating, added, True,
                                 "from the comparison's parasitic power, against the base case"))
        add("C", f"Electrical load added by the new process equipment: {rating:g} kW", 1, "lot",
            f"{added:,.0f} kW running, the comparison's parasitic power less the base case; the supplier's motor list replaces this")

    # D — electrical, instrumentation and control
    add("D", "Net electricity generated", cr.elec_net_kw, "kW", "after parasitic loads; positive is export")
    if motors:
        for desc, qty, unit, basis_text in electrical_scope(motors, {"valves": 0}, [cr.config_id], mb):
            if desc.startswith(("Field instruments", "PLC")):
                continue
            add("D", desc, qty, unit, basis_text)
        n_inst = 0
        for name, n, why in instruments:
            add("D", name, n, "No.", why)
            n_inst += n
        io = (sum(m.n for m in motors if m.vsd) * mb.io_per_vsd + sum(m.n for m in motors if not m.vsd) * mb.io_per_dol
              + n_inst * mb.io_per_instrument) * mb.io_spare
        add("D", "PLC input/output points", math.ceil(io / 10.0) * 10, "No.",
            f"{sum(m.n for m in motors)} drives and {n_inst} instruments, with spare; supplier package controls are separate")
        add("D", "Controller or remote I/O panel linked to the existing control system", 1, "No.", "")
        boq.me_basis_notes = [
            f"Maximum demand = duty ratings × {mb.demand_factor:g} + {mb.small_power_allowance:.0%} small power, at power "
            f"factor {mb.power_factor:g}. Transformer lines are the capacity the additions need; check the existing supply first.",
        ]
    else:
        add("D", "No new electrical load", None, "", "this configuration adds no powered plant")

    if conc_total > 0:
        add("E", "Total structural concrete, all structures", conc_total, "m³", "sum of the wall and slab lines above")
        boq.civil_basis_notes = [
            f"Sidestream tanks: walls {cb.wall_thickness_m} m, base slab {cb.base_slab_thickness_m} m, freeboard "
            f"{cb.freeboard_m} m, {cb.buried_fraction:.0%} buried, length:width 2:1; reinforcement {cb.reinforcement_kg_per_m3:g} kg/m³.",
        ]

    # F — annual operating quantities
    add("F", "Wet cake to disposal", cr.wet_cake_t_per_year, "wet t/yr", f"at {cr.cake_ds_pct:g}% dry solids")
    add("F", "Truck loads", cr.trucks_per_day * 365.0, "loads/yr", f"{cr.trucks_per_day:.1f} per day")
    add("F", "Haulage", cr.wet_cake_t_per_year * site.transport_km, "t·km/yr", f"{site.transport_km:g} km to disposal")
    add("F", "Net electricity", cr.elec_annual_mwh, "MWh/yr", "positive is export")
    dose = cr.polymer_kg_per_tds or site.polymer_dose_kg_per_tds
    add("F", "Dewatering polymer", dose * ds * 365.0 / 1000.0, "t/yr", f"{dose:g} kg per t dry solids")
    add("F", "Centrate ammonia-N returned", cr.centrate_nh4_kg_per_d * 365.0 / 1000.0, "t N/yr", "to the mainstream plant or sidestream treatment")
    add("F", "Net greenhouse gas emissions", cr.net_ghg_t_co2e_per_yr, "t CO₂e/yr", "scopes 1 to 3, from the comparison")
    for line in sidestream_f:
        add("F", *line)

    for text in EXCLUSIONS:
        add("G", text, None, "", "not quantified by BioPoint")
    return boq


def build_config_boqs(result) -> List[BillOfQuantities]:
    base = result.configs.get("base")
    return [build_config_boq(result.configs[k], result.site, base=base) for k in result.included_ids]
