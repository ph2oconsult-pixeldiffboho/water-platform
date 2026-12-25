"""
PurePoint — bill of quantities.

PurePoint selects the treatment train for each reuse class. This module sizes that train
for a product water flow and produces an unpriced bill of quantities in the sections
WaterPoint uses (core/boq): design basis, tankage, mechanical, electrical and control,
civil, annual operating quantities, not quantified.

The unit sizing is AquaPoint's (apps/drinking_water_app/engine/boq.py) run on a reuse
basis: lower membrane fluxes for a wastewater-derived feed, ozone dose tied to dissolved
organic carbon, and reuse-specific items added here (product storage, re-mineralisation,
peroxide for ozone-AOP).

Every rule is a field of ReuseBasis or of the DWBasis it builds, and is printed with the
BoQ. The values are generic concept-stage rates, not confirmed for any site.

No rates, amounts or currency appear anywhere in a BoQ.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from core.boq.boq import BillOfQuantities, BoQItem, CivilBasis
from apps.drinking_water_app.engine.boq import DWBasis, build_dw_boq, _box
from apps.drinking_water_app.engine.calculations import (
    calculate_chemical_use, calculate_energy,
)

# PurePoint train step → AquaPoint technology keys
TRAIN_TECHNOLOGIES: Dict[str, List[str]] = {
    "C":   ["coagulation_flocculation", "sedimentation", "rapid_gravity_filtration", "uv_disinfection", "chlorination", "sludge_thickening"],
    "A":   ["mf_uf", "ozonation", "bac", "chlorination"],
    "A+":  ["mf_uf", "ozonation", "gac", "uv_disinfection", "chlorination"],
    "PRW": ["mf_uf", "ro", "aop", "chlorination", "brine_management"],
}

TRAIN_NOTES: Dict[str, List[str]] = {
    "C":   ["Coagulation + clarification is sized as flocculation with conventional sedimentation basins."],
    "A":   ["The train allows ozone or UV-AOP ahead of BAC: ozone is sized, as BAC needs it."],
    "A+":  ["Ozone-AOP is sized as ozone with hydrogen peroxide dosing. BAC/GAC is sized as GAC contactors."],
    "PRW": ["The environmental buffer (aquifer or reservoir) and the works to reach it are not sized."],
}


@dataclass
class ReuseBasis:
    """Reuse-specific sizing rules. All editable."""
    uf_flux_lmh: float = 45.0                     # secondary effluent feed
    uf_recovery: float = 0.92
    ro_flux_lmh: float = 18.0
    ro_recovery: float = 0.80
    filtration_rate_m_h: float = 6.0              # effluent filtration
    ozone_per_doc: float = 0.8                    # mg O3 per mg DOC (median)
    ozone_min_dose_mg_l: float = 3.0
    carbon_ebct_min: float = 15.0
    peroxide_per_ozone: float = 0.5               # mg H2O2 per mg O3, ozone-AOP
    product_storage_hours: float = 12.0           # at average flow
    storage_swd_m: float = 5.0
    remin_lime_mg_l: float = 40.0                 # as Ca(OH)2
    remin_co2_mg_l: float = 30.0
    tds_per_conductivity: float = 0.65            # mg/L per µS/cm
    ro_standby_trains: int = 1                    # the RO is the main chemical barrier: one train can be out for cleaning
    ro_energy_recovery: bool = True
    prw_ozone_bac: bool = False                   # ozone and BAC ahead of MF/UF on the potable train
    ozone_oxygen_source: str = "lox"              # feed gas: "lox", "psa" or "air" (dried air)

    def notes(self) -> List[str]:
        return [
            "Unit sizing uses AquaPoint's rules on a reuse basis; the changes from the drinking water defaults are below.",
            f"MF/UF at {self.uf_flux_lmh:g} L/m²·h and {self.uf_recovery:.0%} recovery; RO at {self.ro_flux_lmh:g} L/m²·h and "
            f"{self.ro_recovery:.0%} recovery; effluent filtration at {self.filtration_rate_m_h:g} m/h.",
            f"Ozone dose = {self.ozone_per_doc:g} × median DOC, at least {self.ozone_min_dose_mg_l:g} mg/L. "
            f"Carbon contactors at {self.carbon_ebct_min:g} min empty bed contact time. "
            f"Ozone-AOP: {self.peroxide_per_ozone:g} mg hydrogen peroxide per mg ozone.",
            f"Product storage: {self.product_storage_hours:g} h at average flow in two cells, {self.storage_swd_m:g} m deep.",
            f"Re-mineralisation after RO: {self.remin_lime_mg_l:g} mg/L hydrated lime and {self.remin_co2_mg_l:g} mg/L carbon dioxide.",
            f"RO: {self.ro_standby_trains} standby train(s); energy recovery turbochargers "
            f"{'fitted' if self.ro_energy_recovery else 'not fitted'}. Potable train ozone and BAC ahead of MF/UF: "
            f"{'included' if self.prw_ozone_bac else 'not included'}.",
            f"RO feed TDS taken as {self.tds_per_conductivity:g} × conductivity (µS/cm).",
            "Validation requirements for log-reduction credits (membrane integrity testing, UV and ozone validation) "
            "can change equipment selection and are not reflected in these quantities.",
        ]

    def dw_basis(self, doc_med: float) -> DWBasis:
        return DWBasis(
            uf_flux_lmh=self.uf_flux_lmh, uf_recovery=self.uf_recovery, uf_recovery_turbid=self.uf_recovery,
            ro_flux_lmh=self.ro_flux_lmh, ro_recovery=self.ro_recovery,
            rgf_rate_m_h=self.filtration_rate_m_h,
            ozone_dose_mg_l=max(self.ozone_min_dose_mg_l, self.ozone_per_doc * doc_med), ozone_per_mg_toc=0.0,   # PurePoint's own dose rule
            gac_ebct_min=self.carbon_ebct_min, bac_ebct_min=self.carbon_ebct_min, carbon_ebct_all_in_service=False,
            membrane_standby_trains=self.ro_standby_trains, ro_energy_recovery=self.ro_energy_recovery,
            ozone_oxygen_source=self.ozone_oxygen_source,
        )


EXCLUSIONS = [
    "Upstream wastewater treatment and any upgrade needed to meet the feed quality assumed",
    "Feed pumping from the treatment plant and product water transfer, distribution or injection",
    "Environmental buffer: aquifer recharge bores, reservoir works, recovery and monitoring bores",
    "Interconnecting pipework, channels, manual valves and flow splitting between units",
    "Cable, cable ladder and conduit, earthing, lightning protection, lighting and small power installation",
    "High-voltage supply, network connection and supply authority works",
    "Control software, critical control point configuration, telemetry and integration with existing systems",
    "Buildings: membrane hall, chemical building, ozone and UV rooms, control room, laboratory, amenities",
    "Chemical bunding, delivery bays, safety showers and ventilation",
    "Online monitoring beyond the instruments listed, and laboratory equipment for verification monitoring",
    "Final disposal of concentrate, sludge and other residuals",
    "Site works: roads, drainage, fencing, landscaping, services, piling and ground improvement",
    "Process validation, commissioning, regulatory approval, spares, training and operating manuals",
    "Labour, maintenance and consumables other than those in section F",
]


def build_prw_boq(inputs, cls: str, basis: Optional[ReuseBasis] = None,
                  civil_basis: Optional[CivilBasis] = None) -> BillOfQuantities:
    """Bill of quantities for one reuse class. `inputs` is PurePoint's EffluentInputs."""
    rb = basis or ReuseBasis(
        ro_standby_trains=1 if getattr(inputs, "ro_standby_train", True) else 0,
        ro_energy_recovery=bool(getattr(inputs, "ro_energy_recovery", True)),
        prw_ozone_bac=bool(getattr(inputs, "prw_ozone_bac", False)),
        ozone_oxygen_source=str(getattr(inputs, "ozone_oxygen_source", "lox") or "lox"))
    cb = civil_basis or CivilBasis()
    techs = list(TRAIN_TECHNOLOGIES[cls])
    if cls == "PRW" and rb.prw_ozone_bac:
        techs = ["ozonation", "bac"] + techs
    q_avg = float(getattr(inputs, "product_flow_mld", 10.0) or 10.0)
    pf = float(getattr(inputs, "peak_factor", 1.2) or 1.2)
    source = {
        "turbidity_ntu": inputs.turb_med, "toc_mg_l": inputs.doc_med,
        "tds_mg_l": inputs.cond * rb.tds_per_conductivity, "hardness_mg_l": 100.0,
        "iron_mg_l": 0.0, "manganese_mg_l": 0.0, "colour_hu": 10.0, "algal_cells_ml": 0.0,
    }
    dw_inputs = {"plant_type": "membrane", "flow_ML_d": q_avg, "peak_factor": pf, "source_water": source,
                 "selected_technologies": techs, "coagulant": "alum"}
    results = {
        "energy": calculate_energy("membrane", q_avg, techs, 0.0),
        "chemical_use": calculate_chemical_use(q_avg, techs, source, "alum"),
    }
    db = rb.dw_basis(inputs.doc_med)
    name = (getattr(inputs, "project_name", "") or "PurePoint").strip()
    boq = build_dw_boq(dw_inputs, results, title=f"Class {cls} — {name}"[:60], basis=db, civil_basis=cb,
                       product="PurePoint", exclusions=EXCLUSIONS)
    boq.technology_codes = [cls]
    boq.process_assumptions = rb.notes() + TRAIN_NOTES.get(cls, []) + boq.process_assumptions
    if cls == "PRW" and rb.prw_ozone_bac:
        boq.process_assumptions.insert(len(rb.notes()), (
            "Ozone and BAC ahead of MF/UF are sized for the MF/UF feed flow. They break down and remove dissolved organic "
            "matter, which lowers membrane fouling and adds a chemical barrier. No pathogen log reduction is claimed for them, "
            "and they do not remove ammonia."))

    def add(section, description, quantity, unit, basis_text=""):
        n = len(boq.section(section)) + 1
        q = None if quantity is None else float(quantity)
        item = BoQItem(section, f"{section}{n:02d}", description, q, unit, basis_text)
        # keep the "Total structural concrete" line last in section E
        if section == "E":
            idx = next((k for k, i in enumerate(boq.items) if i.description.startswith("Total structural concrete")), None)
            if idx is not None:
                item.ref = boq.items[idx].ref
                boq.items[idx].ref = f"E{n:02d}"
                boq.items.insert(idx, item)
                return
        boq.items.append(item)

    # rename section A lines that describe a drinking water source
    for i in boq.section("A"):
        i.description = i.description.replace("Raw water", "Feed (secondary effluent)").replace("Average day flow", "Product water flow, average")
        if i.description.startswith("Feed (secondary effluent) hardness"):
            i.basis = "assumed; not a PurePoint input"
        elif i.description.startswith("Feed (secondary effluent) TDS"):
            i.basis = f"{rb.tds_per_conductivity:g} × conductivity"
        elif i.basis == "source water input":
            i.basis = "effluent quality input, median"
    # iron, manganese are not PurePoint inputs: drop those lines and renumber the section
    boq.items = [i for i in boq.items if not (i.section == "A" and ("iron" in i.description or "manganese" in i.description))]
    for n, i in enumerate(boq.section("A"), start=1):
        i.ref = f"A{n:02d}"
    add("A", "Reuse class", None, "", f"Class {cls}")
    add("A", "Feed ammonia-N / nitrate-N", None, "", f"{inputs.nh3:g} / {inputs.no3:g} mg/L")
    add("A", "Feed PFAS (sum)", inputs.pfas, "ng/L", "effluent quality input")

    # product storage
    v = q_avg * 1000.0 * rb.product_storage_hours / 24.0
    geo = _box(2, v / 2.0 / rb.storage_swd_m, rb.storage_swd_m, cb)
    shape = f"2 cells, {geo['length']:.1f} m × {geo['width']:.1f} m, {rb.storage_swd_m:g} m water depth"
    add("B", f"Class {cls} product water storage", v, "m³",
        f"{rb.product_storage_hours:g} h at average flow; {shape}; roof not included")
    conc = geo["wall_conc"] + geo["slab_conc"]
    add("E", "Product water storage: wall concrete", geo["wall_conc"], "m³", shape)
    add("E", "Product water storage: base slab concrete", geo["slab_conc"], "m³", f"{cb.base_slab_thickness_m} m slab")
    add("E", "Product water storage: wall formwork", geo["formwork"], "m²", "both faces")
    add("E", "Product water storage: reinforcement", conc * cb.reinforcement_kg_per_m3 / 1000.0, "t",
        f"{cb.reinforcement_kg_per_m3:g} kg/m³")
    add("E", "Product water storage: bulk excavation", geo["excavation"], "m³", f"{cb.buried_fraction:.0%} buried")
    total = boq.find("Total structural concrete", "E")
    if total is not None:
        total.quantity = (total.quantity or 0.0) + conc
    else:
        add("E", "Total structural concrete, all structures", conc, "m³", "sum of the wall and slab lines above")

    if cls == "A+":
        h2o2 = rb.peroxide_per_ozone * db.ozone_dose_mg_l
        add("C", "Hydrogen peroxide storage and dosing system (ozone-AOP)", 1, "No.",
            f"{h2o2:.1f} mg/L; duty and standby dosing pumps")
        add("F", "Hydrogen peroxide (ozone-AOP)", h2o2 * q_avg * 365.0 / 1000.0, "t/yr", "as 100% active, at average flow")
    if cls == "PRW":
        add("C", "Re-mineralisation: lime silo, slaker and dosing system", 1, "No.",
            f"{rb.remin_lime_mg_l:g} mg/L hydrated lime at design flow")
        add("C", "Re-mineralisation: carbon dioxide storage and dosing system", 1, "No.", f"{rb.remin_co2_mg_l:g} mg/L")
        add("F", "Hydrated lime (re-mineralisation)", rb.remin_lime_mg_l * q_avg * 365.0 / 1000.0, "t/yr", "at average flow")
        add("F", "Carbon dioxide (re-mineralisation)", rb.remin_co2_mg_l * q_avg * 365.0 / 1000.0, "t/yr", "at average flow")

    # PurePoint has no energy model: electricity comes from the sized equipment only
    boq.items = [i for i in boq.items if not i.description.startswith("Electricity, process model")]
    e = boq.find("Electricity, from the equipment list", "F")
    if e is not None:
        e.basis = e.basis.replace(" A cross-check on the line above", "").replace(
            "excludes raw and treated water pumping.", "excludes feed and product water pumping and building services.")
    for n, i in enumerate(boq.section("F"), start=1):
        i.ref = f"F{n:02d}"
    return boq


def build_all_prw_boqs(inputs, classes: Optional[List[str]] = None, **kwargs) -> Dict[str, BillOfQuantities]:
    out: Dict[str, BillOfQuantities] = {}
    for cls in (classes or list(getattr(inputs, "target_classes", []) or [])):
        if cls in TRAIN_TECHNOLOGIES:
            out[cls] = build_prw_boq(inputs, cls, **kwargs)
    return out
