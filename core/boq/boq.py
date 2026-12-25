"""
Bill of quantities (BoQ) for a WaterPoint scenario.

Purpose
-------
WaterPoint sizes a process. It does not know the local market, the site or the delivery
model, so it does not price. This module turns a calculated scenario into unpriced
quantities that an estimator can rate with local knowledge:

  A  Design basis                 flows, loads, targets, process settings
  B  Process tankage              volumes and areas by structure
  C  Mechanical equipment         membranes, media, blowers, pumps, mixers, diffusers,
                                  valves: numbers, duty/standby and ratings (MEBasis)
  D  Electrical, instrumentation  loads, demand, transformers, starters and drives,
     and control                  instruments, I/O count, derived from the motor list
  E  Civil breakdown              concrete, formwork, reinforcement, excavation, derived
                                  from tank geometry on a stated basis (CivilBasis)
  F  Annual operating quantities  kWh, chemicals, sludge, replacement quantities per year
  G  Not quantified               items the estimator must add

No rates, amounts or currency appear anywhere in a BoQ.
"""
from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core.boq.me_scope import MEBasis, DETAILED_FAMILY, mechanical_scope, electrical_scope

SECTION_TITLES = {
    "A": "Design basis",
    "B": "Process tankage",
    "C": "Mechanical equipment",
    "D": "Electrical, instrumentation and control",
    "E": "Civil breakdown (derived from tank geometry)",
    "F": "Annual operating quantities",
    "G": "Not quantified: to be added by the estimator",
}

_TANK_KEYS = ("aeration_tank_per_m3", "concrete_tank_per_m3", "digester_per_m3")
_CLARIFIER_KEYS = ("secondary_clarifier_per_m2", "primary_clarifier_per_m2")
_NO_CLARIFIER_NOTE = "No secondary clarifiers in this option."

EXCLUSIONS = [
    "Inlet works: coarse screening, grit removal, flow measurement (fine screens are listed where the process needs them)",
    "Interconnecting pipework, air mains, channels, manual valves and flow splitting (actuated valves and penstocks are counted in section C on a per-train rule)",
    "Cable, cable ladder and conduit, earthing, lightning protection, lighting and small power installation (layout dependent)",
    "High-voltage supply, network connection and supply authority works",
    "Instrumentation and control software, configuration, telemetry and integration with existing systems",
    "Buildings: blower house, membrane hall, chemical storage, control room, amenities",
    "Chemical storage and dosing equipment, bunding and delivery facilities",
    "Baffles, walkways, handrails, covers, lifting davits and access platforms",
    "Sludge thickening, dewatering, storage and treatment unless selected as a technology",
    "Odour control, disinfection and outfall",
    "Site works: roads, drainage, fencing, landscaping, services, piling and ground improvement, dewatering, rock",
    "Demolition, staging, temporary works and bypass pumping for work on a live plant",
    "Commissioning, spares, training and operating manuals",
    "Preliminaries, contractor margin, design, owner's costs, approvals, land, escalation and contingency",
]


@dataclass
class CivilBasis:
    """Geometry assumptions used to turn tank volumes into civil quantities. All editable."""
    side_water_depth_m: float = 4.5
    membrane_tank_swd_m: float = 5.0          # used when the option has submerged membranes
    freeboard_m: float = 0.5
    wall_thickness_m: float = 0.45
    base_slab_thickness_m: float = 0.60
    length_to_width: float = 3.0              # rectangular tanks
    max_train_volume_m3: float = 5000.0       # a structure is split into trains above this
    min_trains: int = 2
    clarifier_swd_m: float = 4.5
    clarifier_wall_thickness_m: float = 0.35
    clarifier_floor_thickness_m: float = 0.45
    clarifier_floor_slope_factor: float = 1.05
    max_clarifier_diameter_m: float = 40.0
    min_clarifiers: int = 2
    buried_fraction: float = 0.5              # share of wall height below ground
    working_space_m: float = 1.0              # each side, for excavation
    reinforcement_kg_per_m3: float = 110.0    # structures not covered below: slabs, plinths, storage
    # Reinforcement differs by structure. Benchmarked against measured bottom-up estimates: thin-walled rectangular
    # tanks carry the most steel; circular tanks with thick floors the least.
    reinforcement_tank_kg_per_m3: float = 145.0       # wastewater reactors and aeration tanks: deep, thin-walled, long spans
    reinforcement_water_tank_kg_per_m3: float = 110.0 # water works tanks: flocculation, contact, wash water, clear water
    reinforcement_filter_kg_per_m3: float = 80.0      # filters and carbon contactors, with their galleries: thick sections, low steel per m³
    reinforcement_circular_kg_per_m3: float = 60.0    # circular clarifiers, thickeners and tanks on thick floors

    def rebar(self, kind: str = "") -> float:
        """kg of reinforcement per m³ of concrete for a kind of structure: tank, filter, circular, or anything else."""
        return {"tank": self.reinforcement_tank_kg_per_m3, "water_tank": self.reinforcement_water_tank_kg_per_m3,
                "filter": self.reinforcement_filter_kg_per_m3,
                "circular": self.reinforcement_circular_kg_per_m3}.get(kind, self.reinforcement_kg_per_m3)
    # Section sizes follow the structure: a deeper structure is thicker. wall_thickness_m and base_slab_thickness_m above are
    # no longer used for quantities. A thickness entered by the user overrides the rule for every structure.
    wall_thickness_per_m_height: float = 0.12     # average wall thickness, m per m of wall height
    wall_thickness_min_m: float = 0.30
    slab_thickness_per_m_height: float = 0.15     # base slab thickness, m per m of wall height
    slab_thickness_min_m: float = 0.40
    circular_floor_base_m: float = 0.30           # circular tank floor: this plus the next value times the diameter
    circular_floor_per_m_diameter: float = 0.045
    wall_thickness_user_m: Optional[float] = None
    slab_thickness_user_m: Optional[float] = None

    def __post_init__(self):
        from .sections import user_sections
        w, s = user_sections()
        if self.wall_thickness_user_m is None: self.wall_thickness_user_m = w
        if self.slab_thickness_user_m is None: self.slab_thickness_user_m = s

    def wall_t(self, wall_height_m: float) -> float:
        return self.wall_thickness_user_m or max(self.wall_thickness_min_m, self.wall_thickness_per_m_height * wall_height_m)

    def slab_t(self, wall_height_m: float) -> float:
        return self.slab_thickness_user_m or max(self.slab_thickness_min_m, self.slab_thickness_per_m_height * wall_height_m)

    def floor_t(self, diameter_m: float) -> float:
        return self.slab_thickness_user_m or max(self.clarifier_floor_thickness_m,
                                                 self.circular_floor_base_m + self.circular_floor_per_m_diameter * diameter_m)

    def how(self) -> str:
        return ("entered" if self.wall_thickness_user_m and self.slab_thickness_user_m else
                "part entered" if self.wall_thickness_user_m or self.slab_thickness_user_m else "by wall height")

    def sections_note(self) -> str:
        return ("Section sizes: "
                + (f"walls {self.wall_thickness_user_m:g} m as entered" if self.wall_thickness_user_m else
                   f"average wall thickness {self.wall_thickness_per_m_height:g} m per m of wall height, at least {self.wall_thickness_min_m:g} m")
                + "; " + (f"slabs and floors {self.slab_thickness_user_m:g} m as entered" if self.slab_thickness_user_m else
                          f"base slab {self.slab_thickness_per_m_height:g} m per m of wall height, at least {self.slab_thickness_min_m:g} m; "
                          f"circular floors {self.circular_floor_base_m:g} m plus {self.circular_floor_per_m_diameter:g} m per m of diameter")
                + ". These are concept allowances for ground-bearing structures on good ground, not a structural design: "
                "a structural engineer sets the sections. Piling, ground improvement and anti-flotation measures are not included.")

    def notes(self) -> List[str]:
        return [
            f"Rectangular tanks: side water depth {self.side_water_depth_m} m "
            f"({self.membrane_tank_swd_m} m for membrane options), freeboard {self.freeboard_m} m, "
            f"length:width {self.length_to_width:g}:1.",
            f"Each structure split into at least {self.min_trains} trains and no train above "
            f"{self.max_train_volume_m3:,.0f} m³. Trains are counted as free-standing: no saving for common walls.",
            self.sections_note() + " Internal baffle and zone walls are not included.",
            f"Circular clarifiers: at least {self.min_clarifiers} units, diameter up to "
            f"{self.max_clarifier_diameter_m:g} m, side water depth {self.clarifier_swd_m} m, wall "
            f"{self.clarifier_wall_thickness_m} m, floor by diameter as above "
            f"with a {self.clarifier_floor_slope_factor:g} slope factor.",
            f"Excavation: {self.buried_fraction:.0%} of wall height plus the slab below ground, "
            f"{self.working_space_m} m working space each side, bulk volume with vertical faces "
            "(no batter, no rock, no dewatering).",
            f"Reinforcement per m³ of concrete: {self.reinforcement_tank_kg_per_m3:g} kg in wastewater reactors and aeration tanks, "
            f"{self.reinforcement_water_tank_kg_per_m3:g} kg in water works tanks, "
            f"{self.reinforcement_filter_kg_per_m3:g} kg in filters and carbon contactors, {self.reinforcement_circular_kg_per_m3:g} kg in "
            f"circular clarifiers and thickeners, {self.reinforcement_kg_per_m3:g} kg elsewhere. Formwork is both wall faces.",
        ]


@dataclass
class BoQItem:
    section: str
    ref: str
    description: str
    quantity: Optional[float]
    unit: str
    basis: str = ""


@dataclass
class BillOfQuantities:
    title: str
    technology_codes: List[str]
    items: List[BoQItem] = field(default_factory=list)
    civil_basis_notes: List[str] = field(default_factory=list)
    me_basis_notes: List[str] = field(default_factory=list)
    process_assumptions: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def section(self, letter: str) -> List[BoQItem]:
        return [i for i in self.items if i.section == letter]

    def find(self, text: str, section: Optional[str] = None) -> Optional[BoQItem]:
        for i in self.items:
            if text.lower() in i.description.lower() and (section is None or i.section == section):
                return i
        return None

    def total(self, section: str, unit: str, contains: str = "") -> float:
        return sum(i.quantity or 0.0 for i in self.items
                   if i.section == section and i.unit == unit and contains.lower() in i.description.lower())


# ── helpers ──────────────────────────────────────────────────────────────────────

def _n_trains(volume_m3: float, cb: CivilBasis) -> int:
    return max(cb.min_trains, int(math.ceil(volume_m3 / cb.max_train_volume_m3)))


def _rect_tank(volume_m3: float, swd: float, cb: CivilBasis, n: Optional[int] = None) -> Dict[str, float]:
    n = int(n) if n else _n_trains(volume_m3, cb)
    plan_each = volume_m3 / n / swd
    w = math.sqrt(plan_each / cb.length_to_width)
    l = w * cb.length_to_width
    wall_h = swd + cb.freeboard_m
    wall_len = 2.0 * (l + w)                                  # centre-line, per train
    wall_t, slab_t = cb.wall_t(wall_h), cb.slab_t(wall_h)
    wall_conc = wall_len * wall_h * wall_t
    slab_l, slab_w = l + 2 * wall_t, w + 2 * wall_t
    slab_conc = slab_l * slab_w * slab_t
    exc_depth = cb.buried_fraction * wall_h + slab_t
    exc = (slab_l + 2 * cb.working_space_m) * (slab_w + 2 * cb.working_space_m) * exc_depth
    return dict(n=n, length=l, width=w, wall_height=wall_h, plan=plan_each * n, wall_t=wall_t, slab_t=slab_t,
                wall_conc=wall_conc * n, slab_conc=slab_conc * n,
                formwork=2.0 * wall_len * wall_h * n, excavation=exc * n)


def _clarifiers(area_m2: float, cb: CivilBasis) -> Dict[str, float]:
    max_each = math.pi * cb.max_clarifier_diameter_m ** 2 / 4.0
    n = max(cb.min_clarifiers, int(math.ceil(area_m2 / max_each)))
    dia = math.sqrt(4.0 * area_m2 / n / math.pi)
    wall_h = cb.clarifier_swd_m + cb.freeboard_m
    wall_len = math.pi * (dia + cb.clarifier_wall_thickness_m)
    wall_conc = wall_len * wall_h * cb.clarifier_wall_thickness_m
    outer = dia + 2 * cb.clarifier_wall_thickness_m
    floor_area = math.pi * outer ** 2 / 4.0
    floor_t = cb.floor_t(dia)
    floor_conc = floor_area * floor_t * cb.clarifier_floor_slope_factor
    exc_depth = cb.buried_fraction * wall_h + floor_t
    exc = math.pi * (outer + 2 * cb.working_space_m) ** 2 / 4.0 * exc_depth
    return dict(n=n, diameter=dia, wall_height=wall_h, wall_t=cb.clarifier_wall_thickness_m, slab_t=floor_t, wall_conc=wall_conc * n,
                floor_conc=floor_conc * n, formwork=2.0 * wall_len * wall_h * n, excavation=exc * n)


def _per_year(unit: str) -> Tuple[str, float]:
    """Convert a per-day unit to per-year. Returns (unit, multiplier)."""
    u = unit.strip()
    for tag in ("/day", " per day", "/d"):
        if tag in u:
            head = u.split(tag)[0].strip()
            return f"{head}/yr", 365.0
    return u, 1.0


def _is_tank(item) -> bool:
    return item.cost_basis_key in _TANK_KEYS and item.unit.strip().lower().startswith("m³")


def _is_clarifier(item) -> bool:
    return item.cost_basis_key in _CLARIFIER_KEYS or (
        "clarifier" in item.name.lower() and item.unit.strip().lower().startswith("m²"))


_ZONE_KEYS = [
    ("v_anaerobic_m3", "of which anaerobic zone"), ("v_anoxic_m3", "of which anoxic zone"),
    ("v_aerobic_m3", "of which aerobic zone"),
    ("bnr_anoxic_volume_m3", "of which anoxic zone"), ("bnr_aerobic_volume_m3", "of which aerobic zone"),
]

_CHEM_LABELS = {"sodium_hypochlorite": "Sodium hypochlorite (membrane cleaning)", "citric_acid": "Citric acid (membrane cleaning)",
                "ferric_chloride": "Ferric chloride", "methanol": "Methanol", "alum": "Alum", "polymer": "Polymer",
                "caustic": "Caustic soda", "lime": "Lime"}


# ── builder ──────────────────────────────────────────────────────────────────────

def build_boq(result: Any, inputs: Any, title: str = "", civil_basis: Optional[CivilBasis] = None,
              me_basis: Optional[MEBasis] = None) -> BillOfQuantities:
    """
    Build an unpriced bill of quantities from a WastewaterCalculationResult.

    result : WastewaterCalculationResult (uses technology_results)
    inputs : WastewaterInputs (design basis)
    """
    cb = civil_basis or CivilBasis()
    mb = me_basis or MEBasis()
    all_motors: list = []
    all_counts: Dict[str, int] = {}
    techs = getattr(result, "technology_results", {}) or {}
    codes = list(techs.keys())
    boq = BillOfQuantities(title=title or " + ".join(t.technology_name for t in techs.values()),
                           technology_codes=codes, civil_basis_notes=cb.notes(),
                           me_basis_notes=mb.notes())
    counters: Dict[str, int] = {}

    def add(section, description, quantity, unit, basis=""):
        counters[section] = counters.get(section, 0) + 1
        q = None if quantity is None else float(quantity)
        boq.items.append(BoQItem(section, f"{section}{counters[section]:02d}", description, q, unit, basis))

    # ── A. design basis ──────────────────────────────────────────────────────
    g = lambda k, d=None: getattr(inputs, k, d)
    q_avg = g("design_flow_mld") or 0.0
    pf = g("peak_flow_factor", 1.0) or 1.0
    q_peak = g("peak_flow_mld") or q_avg * pf
    add("A", "Average dry weather flow", q_avg, "ML/d", "input")
    add("A", "Peak flow", q_peak, "ML/d", f"input (peak factor {q_peak / q_avg:.2f})" if q_avg else "input")
    if g("design_population_ep"):
        add("A", "Design population", g("design_population_ep"), "EP", "input")
    for key, label in (("influent_bod_mg_l", "Influent BOD"), ("influent_cod_mg_l", "Influent COD"),
                       ("influent_tss_mg_l", "Influent TSS"), ("influent_tkn_mg_l", "Influent TKN"),
                       ("influent_nh4_mg_l", "Influent ammonia-N"), ("influent_tp_mg_l", "Influent TP")):
        v = g(key)
        if v is not None:
            add("A", label, v, "mg/L", f"input; load {v * q_avg:,.0f} kg/d")
    add("A", "Design wastewater temperature", g("influent_temperature_celsius"), "°C", "input")
    for key, label in (("effluent_bod_mg_l", "Effluent target BOD"), ("effluent_tss_mg_l", "Effluent target TSS"),
                       ("effluent_tn_mg_l", "Effluent target TN"), ("effluent_nh4_mg_l", "Effluent target ammonia-N"),
                       ("effluent_tp_mg_l", "Effluent target TP")):
        v = g(key)
        if v is not None:
            add("A", label, v, "mg/L", "input")
    for code, t in techs.items():
        au = getattr(t, "assumptions_used", {}) or {}
        ad = t.performance.additional
        for key, label, unit in (("srt_days", "sludge age", "d"), ("mlss_mg_l", "mixed liquor", "mg/L"),
                                 ("design_flux_lmh", "membrane design flux", "L/m²·h"),
                                 ("peak_flux_lmh", "membrane peak flux", "L/m²·h")):
            v = au.get(key, ad.get(key))
            if isinstance(v, (int, float)):
                add("A", f"{t.technology_name}: {label}", v, unit, "process setting")
        if t.performance.hydraulic_retention_time_hr:
            add("A", f"{t.technology_name}: hydraulic retention time", t.performance.hydraulic_retention_time_hr, "h", "calculated")

    # ── B, C, D. per technology ──────────────────────────────────────────────
    conc_total = 0.0
    for code, t in techs.items():
        ad = t.performance.additional
        has_membranes = any("membrane" in i.name.lower() and "m²" in i.unit for i in t.capex_items) and "mabr" not in code
        swd = cb.membrane_tank_swd_m if (has_membranes and code == "mbr") else cb.side_water_depth_m
        tank_items = [i for i in t.capex_items if _is_tank(i)]
        clar_items = [i for i in t.capex_items if _is_clarifier(i) and not _is_tank(i)]
        equip_items = [i for i in t.capex_items if i not in tank_items and i not in clar_items]

        n_trains_main, n_clar_total, main_vol, main_swd = cb.min_trains, 0, 0.0, swd
        for i in tank_items:
            tank_swd = cb.membrane_tank_swd_m if "membrane" in i.name.lower() else swd
            # Batch reactors are separate tanks: one structure per reactor, not per train.
            _n_sbr = ad.get("n_reactors") if "sbr reactor" in i.name.lower() else None
            geo = _rect_tank(i.quantity, tank_swd, cb, n=_n_sbr if isinstance(_n_sbr, (int, float)) and _n_sbr else None)
            if i.quantity > main_vol:
                main_vol, n_trains_main, main_swd = i.quantity, geo["n"], tank_swd
            add("B", i.name, i.quantity, "m³", f"{t.technology_name}; liquid volume, calculated")
            if len(tank_items) == 1 or "bnr" in i.name.lower() or "bioreactor" in i.name.lower():
                for key, label in _ZONE_KEYS:
                    if isinstance(ad.get(key), (int, float)) and ad.get(key) > 0:
                        add("B", f"  {label}", ad[key], "m³", "included in the line above")
            shape = (f"{geo['n']} {'reactors' if _n_sbr else 'trains'}, each {geo['length']:.1f} m × {geo['width']:.1f} m, "
                     f"{tank_swd} m water depth, {geo['wall_height']} m walls")
            add("B", f"  {i.name}: plan area", geo["plan"], "m²", shape)
            add("E", f"{i.name}: wall concrete", geo["wall_conc"], "m³", shape)
            add("E", f"{i.name}: base slab concrete", geo["slab_conc"], "m³", f"{geo['slab_t']:.2f} m slab, walls {geo['wall_t']:.2f} m ({cb.how()})")
            add("E", f"{i.name}: wall formwork", geo["formwork"], "m²", "both faces")
            add("E", f"{i.name}: reinforcement", (geo["wall_conc"] + geo["slab_conc"]) * cb.rebar("tank") / 1000.0,
                "t", f"{cb.rebar('tank'):g} kg/m³, reactor or aeration tank")
            add("E", f"{i.name}: bulk excavation", geo["excavation"], "m³", f"{cb.buried_fraction:.0%} buried")
            conc_total += geo["wall_conc"] + geo["slab_conc"]

        for i in clar_items:
            geo = _clarifiers(i.quantity, cb)
            shape = f"{geo['n']} circular units, {geo['diameter']:.1f} m diameter, {cb.clarifier_swd_m} m water depth"
            add("B", i.name, i.quantity, "m²", f"{t.technology_name}; surface area, calculated. {shape}")
            n_clar_total += geo["n"]
            add("C", f"{i.name}: scraper bridge and mechanism", geo["n"], "No.", f"{geo['diameter']:.1f} m diameter each")
            add("E", f"{i.name}: wall concrete", geo["wall_conc"], "m³", shape)
            add("E", f"{i.name}: floor concrete", geo["floor_conc"], "m³", f"{geo['slab_t']:.2f} m floor ({'entered' if cb.slab_thickness_user_m else 'by diameter'})")
            add("E", f"{i.name}: wall formwork", geo["formwork"], "m²", "both faces")
            add("E", f"{i.name}: reinforcement", (geo["wall_conc"] + geo["floor_conc"]) * cb.rebar("circular") / 1000.0,
                "t", f"{cb.rebar('circular'):g} kg/m³, circular tank")
            add("E", f"{i.name}: bulk excavation", geo["excavation"], "m³", f"{cb.buried_fraction:.0%} buried")
            conc_total += geo["wall_conc"] + geo["floor_conc"]

        for i in equip_items:
            unit = i.unit.strip()
            if unit.lower().startswith("kw") and "kwh" not in unit.lower():
                continue                                   # powered items are itemised below
            _note = getattr(i, "notes", "") or ""
            if "$" in _note:                               # costing notes carry unit prices: quantities only here
                _note = _note.split("@")[0].strip(" ;,") if "@" in _note else ""
            basis = t.technology_name + ("; " + _note if _note else "")
            add("C", i.name, i.quantity, unit, basis)

        q_peak_t = q_peak if q_peak else q_avg
        lines, motors, counts = mechanical_scope(code, t, q_avg, q_peak_t, n_trains_main, n_clar_total,
                                                 main_swd, main_vol, mb)
        for desc, qty, unit, basis in lines:
            add("C", desc, qty, unit, f"{t.technology_name}; {basis}")
        for m in motors:
            cfg = f"{m.n_duty} duty" + (f" + {m.n_standby} standby" if m.n_standby else ", no installed standby")
            drive = "variable speed" if m.vsd else "fixed speed"
            add("C", f"{m.description}: {m.rating_kw:g} kW each, {drive}", m.n, "No.",
                f"{t.technology_name}; {cfg}; {m.detail}" if m.detail else f"{t.technology_name}; {cfg}")
        all_motors.extend(motors)
        if counts.get("scour_phys_kw"):
            boq.warnings.append(
                f"{t.technology_name}: membrane scour blowers are sized from air flow and pressure "
                f"({counts['scour_phys_kw']} kW absorbed). The process model carries {counts['scour_model_kw']} kW "
                "for scour, so the scour electricity in section F is lower than these blowers imply.")
        for k, v in counts.items():
            if k.startswith("scour_"):
                continue
            all_counts[k] = max(all_counts.get(k, 0), v) if k in ("trains", "detailed") else all_counts.get(k, 0) + v

        if t.performance.footprint_m2:
            add("B", f"{t.technology_name}: process footprint", t.performance.footprint_m2, "m²",
                "process structures only; excludes buildings, roads and separation distances")
        if not clar_items and not any("clarifier" in i.name.lower() for i in t.capex_items) \
                and t.technology_category.lower().startswith("bio") and not getattr(t.performance, "additional", {}).get("clarifier_area_m2"):
            boq.process_assumptions.append(f"{t.technology_name}: {_NO_CLARIFIER_NOTE}")

        # ── E. annual operating quantities ────────────────────────────────────
        chem = dict(getattr(t, "chemical_consumption", {}) or {})
        for i in t.opex_items:
            key = i.cost_basis_key or ""
            if "maintenance" in key:
                continue
            if key.endswith("_per_kg") and (key[:-7] + "_kg_day") in chem:
                continue                                   # reported from chemical_consumption below
            if "NaOCl" in i.unit:
                continue
            if key.endswith("_per_m2_yr"):
                # The process model carries the whole installed area here (an annualised-rate
                # device). The honest quantity is the area; the life is the estimator's call.
                add("F", i.name.replace(" (annualised)", "") + ": installed area to be replaced once per membrane life",
                    i.quantity * 365.0, "m²", f"{t.technology_name}; divide by the membrane life adopted (typically 7 to 10 years)")
                continue
            unit, mult = _per_year(i.unit)
            add("F", i.name, i.quantity * mult, unit.split(" (")[0], t.technology_name)
        for k, v in chem.items():
            if not isinstance(v, (int, float)) or v <= 0:
                continue
            base = k.replace("_kg_day", "").replace("_l_day", "")
            unit = "L/yr" if k.endswith("_l_day") else "kg/yr"
            add("F", _CHEM_LABELS.get(base, base.replace("_", " ").capitalize()), v * 365.0, unit,
                f"{t.technology_name}; as delivered product unless noted")

        from core.costing.cost_mode import neutral_notes
        boq.process_assumptions.extend(f"{t.technology_name}: {a}" for a in neutral_notes(t.notes.assumptions or []))
        boq.warnings.extend(f"{t.technology_name}: {w}" for w in neutral_notes(getattr(t.notes, "warnings", []) or []))

    for desc, qty, unit, basis in electrical_scope(all_motors, all_counts, codes, mb):
        add("D", desc, qty, unit, basis)

    if conc_total > 0:
        add("E", "Total structural concrete, all structures", conc_total, "m³", "sum of the wall, slab and floor lines above")
    for text in EXCLUSIONS:
        add("G", text, None, "", "not quantified by WaterPoint")
    return boq


# ── export ───────────────────────────────────────────────────────────────────────

_HEAD = ["Ref", "Description", "Quantity", "Unit", "Basis"]


def _round(q: Optional[float]):
    if q is None:
        return ""
    a = abs(q)
    return round(q, 0) if a >= 100 else round(q, 1) if a >= 10 else round(q, 2)


def boq_to_csv(boq: BillOfQuantities) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"Bill of quantities: {boq.title}"])
    w.writerow(["Unpriced. Concept-level quantities for estimating; not for construction."])
    for letter, heading in SECTION_TITLES.items():
        rows = boq.section(letter)
        if not rows:
            continue
        w.writerow([])
        w.writerow([f"{letter}. {heading}"])
        w.writerow(_HEAD)
        for i in rows:
            w.writerow([i.ref, i.description, _round(i.quantity), i.unit, i.basis])
    w.writerow([]); w.writerow(["Civil basis"])
    for n in boq.civil_basis_notes:
        w.writerow(["", n])
    w.writerow([]); w.writerow(["Mechanical and electrical basis"])
    for n in boq.me_basis_notes:
        w.writerow(["", n])
    w.writerow([]); w.writerow(["Process assumptions"])
    for n in boq.process_assumptions:
        w.writerow(["", n])
    if boq.warnings:
        w.writerow([]); w.writerow(["Warnings"])
        for n in boq.warnings:
            w.writerow(["", n])
    return buf.getvalue()


def boqs_to_xlsx(boqs: Iterable[BillOfQuantities], path: str) -> str:
    """Write one worksheet per option. Returns the path."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    wb.remove(wb.active)
    base, bold = Font(name="Arial", size=10), Font(name="Arial", size=10, bold=True)
    fill = PatternFill("solid", fgColor="DDEBF0")
    used = set()
    for boq in boqs:
        name = "".join(c for c in boq.title if c not in '[]:*?/\\')[:28] or "BoQ"
        while name in used:
            name = name[:26] + f" {len(used)}"
        used.add(name)
        ws = wb.create_sheet(name)
        r = 1
        ws.cell(r, 1, f"Bill of quantities: {boq.title}").font = Font(name="Arial", size=13, bold=True); r += 1
        ws.cell(r, 1, "Unpriced. Concept-level quantities for estimating; not for construction. "
                      "Quantities come from WaterPoint process sizing and the civil basis stated below.").font = base
        r += 1
        for letter, heading in SECTION_TITLES.items():
            rows = boq.section(letter)
            if not rows:
                continue
            r += 1
            for c in range(1, 6):
                ws.cell(r, c).fill = fill
            ws.cell(r, 1, f"{letter}. {heading}").font = bold; r += 1
            for c, h in enumerate(_HEAD, 1):
                ws.cell(r, c, h).font = bold
            ws.cell(r, 3).alignment = Alignment(horizontal="right"); r += 1
            for i in rows:
                ws.cell(r, 1, i.ref).font = base
                ws.cell(r, 2, i.description).font = base
                if i.quantity is not None:
                    q = _round(i.quantity)
                    cq = ws.cell(r, 3, q); cq.font = base
                    cq.number_format = "#,##0" if abs(q) >= 100 else "#,##0.0" if abs(q) >= 10 else "#,##0.00"
                ws.cell(r, 4, i.unit).font = base
                cb_ = ws.cell(r, 5, i.basis); cb_.font = base
                for c in (2, 5):
                    ws.cell(r, c).alignment = Alignment(wrap_text=True, vertical="top")
                r += 1
        for heading, notes in (("Mechanical and electrical basis", boq.me_basis_notes),
                               ("Civil basis", boq.civil_basis_notes), ("Process assumptions", boq.process_assumptions),
                               ("Warnings from the process model", boq.warnings)):
            if not notes:
                continue
            r += 1
            for c in range(1, 6):
                ws.cell(r, c).fill = fill
            ws.cell(r, 1, heading).font = bold; r += 1
            for n in notes:
                ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=5)
                cell = ws.cell(r, 2, n); cell.font = base
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                ws.row_dimensions[r].height = 14 * max(1, math.ceil(len(n) / 125))
                r += 1
        for col, wdt in zip("ABCDE", (7, 58, 13, 12, 70)):
            ws.column_dimensions[col].width = wdt
        ws.freeze_panes = "A3"
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
    wb.save(path)
    return path
