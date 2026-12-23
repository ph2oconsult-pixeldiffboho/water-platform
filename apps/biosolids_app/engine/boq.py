"""
BioPoint — bill of quantities per pathway.

BioPoint works out the mass and energy balance of each biosolids pathway. This module
turns that balance into an unpriced bill of quantities in the sections WaterPoint uses
(core/boq):

  A  Design basis
  B  Process tankage and storage
  C  Mechanical equipment
  D  Electrical, instrumentation and control
  E  Civil breakdown
  F  Annual operating quantities
  G  Not quantified

Thermal plant (dryers, pyrolysis, gasification, incineration, HTC, THP) is supplied as
packages. The BoQ therefore gives each package as a number of lines with its design duty
and the balance-of-plant around it, not the internals of the package.

Every sizing rule is a field of BPBasis and is printed with the BoQ. The rules are generic
concept-stage values, not confirmed for any site or supplier.

No rates, amounts or currency appear anywhere in a BoQ.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional

from core.boq.boq import BillOfQuantities, BoQItem, CivilBasis
from core.boq.me_scope import MEBasis, MotorGroup, electrical_scope, std_motor

try:
    from engine.quantities import pathway_quantities, TRUCK_PAYLOAD_T
    from engine.sidestream import SidestreamBasis, size_sidestream, sidestream_scope
except ImportError:                                        # imported as a package
    from .quantities import pathway_quantities, TRUCK_PAYLOAD_T
    from .sidestream import SidestreamBasis, size_sidestream, sidestream_scope

THERMAL = ("pyrolysis", "gasification", "incineration", "thp_incineration", "centralised")
HTC = ("HTC", "HTC_sidestream")
DIGESTION = ("AD", "incineration", "thp_incineration")


@dataclass
class BPBasis:
    """Sizing rules for biosolids pathways. All editable."""
    availability: float = 0.85                    # thermal and drying plant: design duty = average / availability
    cake_density_t_m3: float = 1.05
    cake_storage_days: float = 3.0
    cake_bunker_depth_m: float = 4.0
    # digestion (sized only where the site has none)
    digester_hrt_d: float = 20.0
    digester_feed_ts_pct: float = 5.0
    digester_max_volume_m3: float = 6000.0
    digester_height_to_diameter: float = 0.7
    digester_mixing_w_m3: float = 6.0
    chp_max_unit_kwe: float = 1000.0
    # drying
    dryer_max_evaporation_kg_h: float = 4000.0
    dryer_electrical_kwh_per_kg_water: float = 0.08
    dried_product_bulk_density_t_m3: float = 0.70
    product_storage_days: float = 7.0
    # thermal conversion: maximum dry solids per line, t/d
    pyrolysis_max_line_tds_d: float = 25.0
    gasification_max_line_tds_d: float = 50.0
    incineration_max_line_tds_d: float = 100.0
    thermal_electrical_kwh_per_tds: float = 150.0  # fans, feeders, flue gas treatment
    biochar_bulk_density_t_m3: float = 0.30
    ash_bulk_density_t_m3: float = 0.80
    # hydrothermal carbonisation
    htc_residence_h: float = 4.0
    htc_max_reactor_m3: float = 20.0
    htc_electrical_kwh_per_wet_t: float = 20.0
    hydrochar_cake_ds_pct: float = 55.0
    # thermal hydrolysis
    thp_max_line_tds_d: float = 60.0
    # general
    motor_margin: float = 1.10

    def notes(self) -> List[str]:
        return [
            f"Drying and thermal plant are sized for the average duty ÷ {self.availability:g} availability. "
            "No standby line is included: outages are covered by cake storage and the fallback disposal route.",
            f"Cake reception: {self.cake_storage_days:g} days at {self.cake_density_t_m3:g} t/m³ in two concrete bunkers "
            f"{self.cake_bunker_depth_m:g} m deep.",
            f"Digesters are sized only where the site has no anaerobic digestion: {self.digester_hrt_d:g} days at "
            f"{self.digester_feed_ts_pct:g}% feed solids, tanks up to {self.digester_max_volume_m3:,.0f} m³, at least two, "
            f"mixing at {self.digester_mixing_w_m3:g} W/m³. CHP in units up to {self.chp_max_unit_kwe:,.0f} kWe.",
            f"Dryers: lines up to {self.dryer_max_evaporation_kg_h:,.0f} kg water/h; electrical load "
            f"{self.dryer_electrical_kwh_per_kg_water:g} kWh per kg water evaporated; heat demand from the energy balance.",
            f"Thermal conversion lines: pyrolysis up to {self.pyrolysis_max_line_tds_d:g} t dry solids/d, gasification "
            f"{self.gasification_max_line_tds_d:g}, incineration {self.incineration_max_line_tds_d:g}; electrical load "
            f"{self.thermal_electrical_kwh_per_tds:g} kWh per t dry solids including flue gas treatment.",
            f"HTC: {self.htc_residence_h:g} h residence, reactors up to {self.htc_max_reactor_m3:g} m³, "
            f"{self.htc_electrical_kwh_per_wet_t:g} kWh per wet tonne; hydrochar pressed to {self.hydrochar_cake_ds_pct:g}% dry solids.",
            f"Product storage: {self.product_storage_days:g} days at bulk density {self.dried_product_bulk_density_t_m3:g} "
            f"(dried sludge), {self.biochar_bulk_density_t_m3:g} (biochar) and {self.ash_bulk_density_t_m3:g} t/m³ (ash).",
            "Line capacities, electrical loads and availability are generic. Package suppliers set the real numbers: "
            "replace these before the quantities are relied on.",
        ]


EXCLUSIONS = [
    "Internals of supplier packages: dryers, pyrolysis, gasification, incineration, HTC, THP, CHP and flue gas treatment",
    "Buildings and enclosures: dryer hall, thermal plant building, control room, workshop, amenities",
    "Interconnecting pipework, ducting, conveyors beyond those listed, steam, thermal oil and condensate systems",
    "Cable, cable ladder and conduit, earthing, lightning protection, lighting and small power installation",
    "High-voltage supply, grid export connection and supply authority works",
    "Gas supply connection, fuel storage, fire protection, explosion protection and hazardous-area equipment",
    "Stack, emissions monitoring to licence requirements and odour control beyond the items listed",
    "Return liquor treatment unless the pathway includes sidestream treatment, and upgrades to the mainstream plant",
    "Dewatering equipment ahead of the pathway (feed is taken as dewatered cake)",
    "Site works: roads, weighbridge, drainage, fencing, services, piling and ground improvement",
    "Approvals, emissions testing, commissioning, performance trials, spares and training",
    "Labour, maintenance and consumables other than those in section F",
]


def _lines(duty: float, max_each: float) -> int:
    return max(1, int(math.ceil(duty / max_each - 1e-9)))


def _box(n: int, plan_each_m2: float, depth_m: float, cb: CivilBasis) -> Dict[str, float]:
    w = math.sqrt(plan_each_m2 / 2.0)
    l = 2.0 * w
    wall_h = depth_m + cb.freeboard_m
    wall_len = 2.0 * (l + w)
    wall = wall_len * wall_h * cb.wall_thickness_m
    sl, sw = l + 2 * cb.wall_thickness_m, w + 2 * cb.wall_thickness_m
    slab = sl * sw * cb.base_slab_thickness_m
    exc = (sl + 2 * cb.working_space_m) * (sw + 2 * cb.working_space_m) * (cb.buried_fraction * wall_h + cb.base_slab_thickness_m)
    return dict(length=l, width=w, wall=wall * n, slab=slab * n, formwork=2.0 * wall_len * wall_h * n, excavation=exc * n)


def _cylinder(n: int, volume_each_m3: float, h_to_d: float, cb: CivilBasis) -> Dict[str, float]:
    d = (4.0 * volume_each_m3 / (math.pi * h_to_d)) ** (1.0 / 3.0)
    h = h_to_d * d
    wall_h = h + cb.freeboard_m
    wall_len = math.pi * (d + cb.wall_thickness_m)
    wall = wall_len * wall_h * cb.wall_thickness_m
    outer = d + 2 * cb.wall_thickness_m
    slab = math.pi * outer ** 2 / 4.0 * cb.base_slab_thickness_m
    exc = math.pi * (outer + 2 * cb.working_space_m) ** 2 / 4.0 * (0.2 * wall_h + cb.base_slab_thickness_m)
    return dict(diameter=d, height=h, wall=wall * n, slab=slab * n, formwork=2.0 * wall_len * wall_h * n, excavation=exc * n)


def build_pathway_boq(fs, basis: Optional[BPBasis] = None, civil_basis: Optional[CivilBasis] = None,
                      me_basis: Optional[MEBasis] = None,
                      sidestream_basis: Optional["SidestreamBasis"] = None) -> BillOfQuantities:
    b = basis or BPBasis()
    cb = civil_basis or CivilBasis()
    mb = me_basis or MEBasis()
    m, dc, eb, pp = fs.mass_balance, fs.drying_calc, fs.energy_balance, fs.product_pathway
    assets = getattr(fs.inputs, "assets", None)
    ptype = fs.pathway_type
    T = fs.name

    boq = BillOfQuantities(
        title=fs.name, technology_codes=[ptype], civil_basis_notes=[
            f"Bunkers and tanks: walls {cb.wall_thickness_m} m, base slab {cb.base_slab_thickness_m} m, "
            f"freeboard {cb.freeboard_m} m, free-standing, length:width 2:1. Roofs and covers are not included.",
            f"Digesters: cylindrical, height:diameter {b.digester_height_to_diameter:g}, 20% buried; roof not included.",
            f"Reinforcement at {cb.reinforcement_kg_per_m3:g} kg per m³ of concrete. Formwork is both wall faces.",
        ],
        me_basis_notes=[
            f"Maximum demand = duty ratings × {mb.demand_factor:g} + {mb.small_power_allowance:.0%} small power, at power "
            f"factor {mb.power_factor:g}. Two transformers, each rated for the whole demand × {mb.transformer_spare:g}.",
            "Package electrical loads are entered as a single rated load per line; the supplier's motor list replaces them.",
        ],
        process_assumptions=b.notes(),
    )
    counters: Dict[str, int] = {}
    motors: List[MotorGroup] = []
    instruments: List[tuple] = []
    conc_total = 0.0
    sidestream_f: List[tuple] = []

    def add(section, description, quantity, unit, basis_text=""):
        counters[section] = counters.get(section, 0) + 1
        q = None if quantity is None else float(quantity)
        boq.items.append(BoQItem(section, f"{section}{counters[section]:02d}", description, q, unit, basis_text))

    def load(desc, n_duty, n_standby, duty_kw_each, detail="", vsd=True, absorbed=None):
        rating = std_motor(max(duty_kw_each, 0.1) * b.motor_margin)
        motors.append(MotorGroup(desc, n_duty, n_standby, rating,
                                 n_duty * duty_kw_each if absorbed is None else absorbed, vsd, detail))
        cfg = f"{n_duty} duty" + (f" + {n_standby} standby" if n_standby else ", no installed standby")
        add("C", f"{desc}: {rating:g} kW each", n_duty + n_standby, "No.", cfg + (f"; {detail}" if detail else ""))

    def civil(name, geo, shape):
        nonlocal conc_total
        add("E", f"{name}: wall concrete", geo["wall"], "m³", shape)
        add("E", f"{name}: base slab concrete", geo["slab"], "m³", f"{cb.base_slab_thickness_m} m slab")
        add("E", f"{name}: wall formwork", geo["formwork"], "m²", "both faces")
        add("E", f"{name}: reinforcement", (geo["wall"] + geo["slab"]) * cb.reinforcement_kg_per_m3 / 1000.0, "t",
            f"{cb.reinforcement_kg_per_m3:g} kg/m³")
        add("E", f"{name}: bulk excavation", geo["excavation"], "m³", "")
        conc_total += geo["wall"] + geo["slab"]

    ds = m.ds_in_tpd
    wet = m.wet_sludge_in_tpd

    # ── A. design basis ─────────────────────────────────────────────────────
    add("A", "Feed dry solids", ds, "t/d", "input")
    add("A", "Feed cake", wet, "wet t/d", f"at {m.dewatered_ds_pct:g}% dry solids")
    add("A", "Pathway", None, "", fs.description)
    add("A", "Mass reduction", m.total_mass_reduction_pct, "%", "wet mass, from the mass balance")
    add("A", "Residual to disposal or reuse", m.residual_wet_mass_tpd, "wet t/d", "from the mass balance")
    if dc.drying_required:
        add("A", "Dried solids content", m.target_ds_pct, "%", "drying target")
    add("A", "Energy balance", None, "", f"{eb.energy_status or 'not assessed'}; net {eb.net_energy_kwh_per_day:,.0f} kWh/d")
    add("A", "Availability for sizing", b.availability, "fraction", "drying and thermal plant")

    # ── cake reception (every pathway) ──────────────────────────────────────
    v_cake = wet * b.cake_storage_days / b.cake_density_t_m3
    geo = _box(2, v_cake / 2.0 / b.cake_bunker_depth_m, b.cake_bunker_depth_m, cb)
    shape = f"2 bunkers, {geo['length']:.1f} m × {geo['width']:.1f} m, {b.cake_bunker_depth_m:g} m deep"
    add("B", "Cake reception bunkers", v_cake, "m³", f"{b.cake_storage_days:g} days of feed cake; {shape}")
    civil("Cake reception bunkers", geo, shape)
    if ptype != "baseline":
        load("Cake pumps or live-bottom feeders", 1, 1, max(5.5, wet / 24.0 * 3.0), "about 3 kWh per wet tonne")
        instruments += [("Bunker level transmitters", 2, "one per bunker"), ("Cake feed weigh or flow meter", 1, "plant feed")]
    add("C", "Truck loading or receival bay", 1, "No.",
        f"{m.residual_wet_mass_tpd / TRUCK_PAYLOAD_T:.1f} loads/d out at {TRUCK_PAYLOAD_T:g} t payload")

    # ── digestion ───────────────────────────────────────────────────────────
    if ptype in DIGESTION:
        if assets is not None and getattr(assets, "anaerobic_digestion_present", False):
            boq.process_assumptions.append(f"{T}: the existing anaerobic digesters are retained; no digester volume is added.")
        else:
            v = ds / (b.digester_feed_ts_pct / 100.0) * b.digester_hrt_d            # t/d ÷ fraction ≈ m³/d
            n = max(2, _lines(v, b.digester_max_volume_m3))
            cyl = _cylinder(n, v / n, b.digester_height_to_diameter, cb)
            shape = f"{n} digesters, {cyl['diameter']:.1f} m diameter × {cyl['height']:.1f} m"
            add("B", "Anaerobic digesters", v, "m³",
                f"{b.digester_hrt_d:g} d at {b.digester_feed_ts_pct:g}% feed solids ({ds / (b.digester_feed_ts_pct / 100.0):,.0f} m³/d); {shape}")
            civil("Anaerobic digesters", cyl, shape)
            load("Digester mixing", n, 0, b.digester_mixing_w_m3 * v / n / 1000.0, f"{b.digester_mixing_w_m3:g} W/m³")
            load("Digester recirculation and heating pumps", n, 1, 7.5 / b.motor_margin)
            add("C", "Sludge heat exchangers", n, "No.", "one per digester")
            add("C", "Digester roofs or gas membrane covers", n, "No.", f"{cyl['diameter']:.1f} m diameter each")
            add("C", "Gas holder, flare and gas safety equipment", 1, "No.", "size from the biogas yield at design")
            instruments += [("Digester level, temperature and pressure transmitters", 3 * n, "three per digester"),
                            ("Biogas flow and methane analysers", 2, "gas main")]
    if eb.chp_capacity_kwe > 0:
        n = _lines(eb.chp_capacity_kwe, b.chp_max_unit_kwe)
        add("C", "Combined heat and power units", n, "No.",
            f"{eb.chp_capacity_kwe / n:,.0f} kWe each; {eb.chp_electrical_kwh_per_day:,.0f} kWh/d generated")
        add("C", "Biogas treatment (moisture, hydrogen sulphide, siloxanes)", 1, "No.", "ahead of the CHP units")
        instruments.append(("CHP generation and export metering", n + 1, "one per unit and one at the grid connection"))

    # ── thermal hydrolysis ──────────────────────────────────────────────────
    if ptype == "thp_incineration":
        n = _lines(ds / b.availability, b.thp_max_line_tds_d)
        add("C", "Thermal hydrolysis lines (pulper, reactors, flash tank)", n, "No.",
            f"{ds / b.availability / n:,.1f} t dry solids/d each at design")
        add("C", "Steam boiler for thermal hydrolysis", 1, "No.", "duty from the supplier's steam demand")
        load("Thermal hydrolysis package load", n, 0, 30.0 * (ds / n) / 24.0, "about 30 kWh per t dry solids")

    # ── drying ──────────────────────────────────────────────────────────────
    if dc.drying_required and dc.water_removed_kg_per_day > 0:
        evap_avg = dc.water_removed_kg_per_day / 24.0
        evap = evap_avg / b.availability
        n = _lines(evap, b.dryer_max_evaporation_kg_h)
        heat_kw = dc.drying_energy_actual_kwh_per_day / 24.0 / b.availability
        ext_kw = dc.net_external_drying_energy_kwh_per_day / 24.0 / b.availability
        add("C", f"Sludge dryers, {dc.dryer_type or 'indirect'}", n, "No.",
            f"{evap / n:,.0f} kg water/h each at design ({evap_avg:,.0f} kg/h average); "
            f"{m.dewatered_ds_pct:g}% to {m.target_ds_pct:g}% dry solids")
        add("C", "Dryer heat input, total", heat_kw, "kW thermal",
            f"{dc.specific_energy_kwh_per_kg_water:g} kWh per kg water at {dc.dryer_efficiency:g} efficiency; "
            f"{ext_kw:,.0f} kW from purchased energy after waste heat")
        if ext_kw > 0:
            add("C", "Heat source: boiler or thermal oil heater", n, "No.", f"{ext_kw / n:,.0f} kW thermal each")
        add("C", "Dryer exhaust condensers and odour treatment", n, "No.", "one per dryer line")
        load("Dryer line electrical load (drives, fans, conveyors)", n, 0,
             b.dryer_electrical_kwh_per_kg_water * evap / n,
             f"{b.dryer_electrical_kwh_per_kg_water:g} kWh per kg water", absorbed=b.dryer_electrical_kwh_per_kg_water * evap_avg)
        dried_tpd = m.dried_mass_tpd
        if ptype in ("drying_only", "decentralised"):
            v_prod = dried_tpd * b.product_storage_days / b.dried_product_bulk_density_t_m3
            add("B", "Dried product silos", v_prod, "m³",
                f"{b.product_storage_days:g} days of {dried_tpd:,.1f} t/d at {b.dried_product_bulk_density_t_m3:g} t/m³; "
                "two silos, inerted or explosion-vented")
            add("C", "Dried product silos with discharge and dust control", 2, "No.", f"{v_prod / 2.0:,.0f} m³ each")
        instruments += [("Dryer temperature, pressure and oxygen monitoring", 6 * n, "six per line"),
                        ("Dried product moisture analyser", n, "one per line")]

    # ── thermal conversion ──────────────────────────────────────────────────
    if ptype in THERMAL:
        kind, max_line, product, density = {
            "pyrolysis": ("Pyrolysis", b.pyrolysis_max_line_tds_d, "Biochar", b.biochar_bulk_density_t_m3),
            "centralised": ("Pyrolysis", b.pyrolysis_max_line_tds_d, "Biochar", b.biochar_bulk_density_t_m3),
            "gasification": ("Gasification", b.gasification_max_line_tds_d, "Ash", b.ash_bulk_density_t_m3),
            "incineration": ("Fluidised bed incineration", b.incineration_max_line_tds_d, "Ash", b.ash_bulk_density_t_m3),
            "thp_incineration": ("Fluidised bed incineration", b.incineration_max_line_tds_d, "Ash", b.ash_bulk_density_t_m3),
        }[ptype]
        duty = ds / b.availability
        n = _lines(duty, max_line)
        add("C", f"{kind} lines (reactor, feed system, heat recovery)", n, "No.",
            f"{duty / n:,.1f} t dry solids/d each at design; feed at {m.target_ds_pct:g}% dry solids")
        add("C", "Flue gas treatment trains", n, "No.", "one per line; particulate, acid gas and, where required, NOx and mercury control")
        add("C", "Stack with continuous emissions monitoring", 1, "No.", "common to all lines")
        add("C", "Thermal oxidiser or secondary combustion chamber", n, "No.",
            "one per line; required for PFAS destruction claims (≥850°C, ≥2 s)" if kind == "Pyrolysis" else "one per line")
        if eb.auxiliary_fuel_kwh_per_day > 0:
            add("C", "Auxiliary fuel burners and gas train", n, "No.",
                f"{eb.auxiliary_fuel_kwh_per_day / 24.0 / b.availability / n:,.0f} kW thermal each")
        load(f"{kind} line electrical load (fans, feeders, flue gas treatment)", n, 0,
             b.thermal_electrical_kwh_per_tds * duty / n / 24.0, f"{b.thermal_electrical_kwh_per_tds:g} kWh per t dry solids",
             absorbed=b.thermal_electrical_kwh_per_tds * ds / 24.0)
        res = m.residual_wet_mass_tpd
        if res > 0:
            v_prod = res * b.product_storage_days / density
            add("B", f"{product} storage silos", v_prod, "m³",
                f"{b.product_storage_days:g} days of {res:,.1f} t/d at {density:g} t/m³")
            add("C", f"{product} silos with conditioning and load-out", 2, "No.", f"{v_prod / 2.0:,.0f} m³ each")
        instruments += [("Combustion and reactor temperature and pressure transmitters", 8 * n, "eight per line"),
                        ("Continuous emissions monitoring system", 1, "stack"),
                        ("Oxygen and carbon monoxide analysers", 2 * n, "two per line")]
        if ptype == "centralised":
            loads = wet / TRUCK_PAYLOAD_T
            add("C", "Import receival bays with weighbridge", max(1, int(math.ceil(loads / 8.0))), "No.",
                f"{loads:,.1f} loads/d in at {TRUCK_PAYLOAD_T:g} t payload, eight loads per bay per day")

    # ── hydrothermal carbonisation ──────────────────────────────────────────
    if ptype in HTC:
        feed_m3_h = wet / b.cake_density_t_m3 / 24.0 / b.availability
        v = feed_m3_h * b.htc_residence_h
        n = max(2, _lines(v, b.htc_max_reactor_m3))
        add("C", "HTC reactors, pressure vessels", n, "No.",
            f"{v / n:,.1f} m³ each; {feed_m3_h:,.1f} m³/h for {b.htc_residence_h:g} h at about 200°C and 20 bar")
        add("C", "HTC feed pumps, high pressure", 2, "No.", "1 duty + 1 standby")
        add("C", "HTC heat recovery exchangers and steam or thermal oil heater", 1, "No.", "duty from the supplier's heat balance")
        cake_tpd = m.residual_wet_mass_tpd
        add("C", "Hydrochar filter presses", 2, "No.",
            f"1 duty + 1 standby; {cake_tpd / b.availability:,.1f} wet t/d of hydrochar at design")
        liquor = max(wet - cake_tpd, 0.0)
        add("B", "Process liquor balance tank", liquor / b.cake_density_t_m3 * 1.0, "m³",
            f"one day of {liquor:,.0f} m³/d of process liquor returned to the works or to sidestream treatment")
        load("HTC package electrical load", 1, 0, b.htc_electrical_kwh_per_wet_t * wet / 24.0 / b.availability,
             f"{b.htc_electrical_kwh_per_wet_t:g} kWh per wet tonne", absorbed=b.htc_electrical_kwh_per_wet_t * wet / 24.0)
        v_prod = cake_tpd * b.product_storage_days / 0.8
        add("B", "Hydrochar storage", v_prod, "m³", f"{b.product_storage_days:g} days of {cake_tpd:,.1f} t/d at 0.8 t/m³")
        instruments += [("HTC reactor temperature and pressure transmitters", 4 * n, "four per reactor"),
                        ("Liquor flow meter and sampler", 2, "liquor return")]
        if ptype == "HTC_sidestream":
            sb = sidestream_basis or SidestreamBasis()
            sz = size_sidestream(flow_m3_d=liquor, feed_ds_tpd=ds, basis=sb)
            sc = sidestream_scope(sz, sb, cb, b.motor_margin)
            for sec in ("B", "C"):
                for line in sc[sec]:
                    add(sec, *line)
            for line in sc["E"]:
                add("E", *line)
            conc_total += sc["concrete"]
            motors.extend(sc["motors"])
            instruments.extend(sc["instruments"])
            sidestream_f = sc["F"]
            boq.process_assumptions.extend(sb.notes())
            boq.warnings.append(
                f"{T}: the sidestream nitrogen load ({sz.n_load_kg_d:,.0f} kg N/d) is estimated from feed nitrogen, not "
                "measured. HTC liquor also carries COD that this sizing does not treat: confirm both from liquor sampling.")

    if ptype == "decentralised":
        boq.warnings.append(f"{T}: quantities are for the total duty as one installation. Divide across sites once the number of sites is fixed.")
    if ptype == "baseline":
        boq.process_assumptions.append(f"{T}: no treatment plant is added; the scope is cake storage and load-out.")

    # ── D. electrical, instrumentation and control ─────────────────────────
    if motors:
        for desc, qty, unit, basis_text in electrical_scope(motors, {"valves": 0}, [ptype], mb):
            if desc.startswith(("Field instruments", "PLC")):
                continue
            add("D", desc, qty, unit, basis_text)
        n_inst = 0
        for name, n, why in instruments:
            add("D", name, n, "No.", why)
            n_inst += n
        n_vsd = sum(x.n for x in motors if x.vsd)
        io = (n_vsd * mb.io_per_vsd + n_inst * mb.io_per_instrument) * mb.io_spare
        add("D", "PLC input/output points (balance of plant)", math.ceil(io / 10.0) * 10, "No.",
            f"{n_vsd} drives and package interfaces, {n_inst} instruments, with spare; package control systems are separate")
        add("D", "Plant control system with package interfaces", 1, "No.", "supervisory control linking the supplier packages")
    else:
        add("D", "No new electrical load", None, "", "this pathway adds no powered plant")

    running = sum(x.absorbed_avg_kw for x in motors)
    model_kw = eb.process_parasitic_kwh_per_day / 24.0
    if running > 1.5 * model_kw and running - model_kw > 20:
        boq.warnings.append(
            f"{T}: the equipment loads in section D run at about {running:,.0f} kW on average, against {model_kw:,.0f} kW of "
            "process power in the energy balance. Process power in section F is therefore lower than this equipment implies.")

    if conc_total > 0:
        add("E", "Total structural concrete, all structures", conc_total, "m³", "sum of the wall and slab lines above")

    # ── F. annual operating quantities ──────────────────────────────────────
    q = pathway_quantities(fs)
    for key, unit in (("Residual to disposal (wet t/yr)", "wet t/yr"), ("Residual solids (tDS/yr)", "t dry solids/yr"),
                      ("Truck loads (/yr)", "loads/yr"), ("Haulage (t·km/yr)", "t·km/yr"),
                      ("Purchased drying energy (MWh/yr)", "MWh/yr"), ("Process power (MWh/yr)", "MWh/yr"),
                      ("Auxiliary fuel (GJ/yr)", "GJ/yr"), ("Energy recovered (MWh/yr)", "MWh/yr"),
                      ("Net energy (MWh/yr)", "MWh/yr"), ("Product (t/yr)", "t/yr"),
                      ("CO₂e emitted (t/yr)", "t CO₂e/yr"), ("CO₂e stored or avoided (t/yr)", "t CO₂e/yr")):
        label = key.rsplit(" (", 1)[0]
        if key == "Product (t/yr)":
            label = f"Product: {q['Product']}"
        add("F", label, q[key], unit, "from the mass and energy balance, 365 d/yr")
    for line in sidestream_f:
        add("F", *line)

    for text in EXCLUSIONS:
        add("G", text, None, "", "not quantified by BioPoint")
    return boq


def build_all_boqs(flowsheets, **kwargs) -> List[BillOfQuantities]:
    return [build_pathway_boq(fs, **kwargs) for fs in flowsheets]
