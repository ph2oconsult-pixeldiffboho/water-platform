"""
AquaPoint — bill of quantities.

AquaPoint selects and screens a treatment train. This module sizes each selected unit
process from stated design rates and turns the result into an unpriced bill of quantities
in the same sections WaterPoint uses (core/boq):

  A  Design basis
  B  Process tankage and structures
  C  Mechanical equipment
  D  Electrical, instrumentation and control
  E  Civil breakdown
  F  Annual operating quantities
  G  Not quantified

Every sizing rule is a field of DWBasis and is printed with the BoQ. The rates are generic
concept-stage values for a first-pass quantity take-off. They are not a design: confirm each
against pilot data, the hydraulic profile, supplier information and the client's standards.

No rates, amounts or currency appear anywhere in a BoQ.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from core.boq.boq import BillOfQuantities, BoQItem, CivilBasis, _clarifiers
from core.boq.me_scope import MEBasis, MotorGroup, electrical_scope, std_motor
from core.engineering.blowers import adiabatic_blower_kw

from .constants import TECHNOLOGIES


@dataclass
class DWBasis:
    """Sizing rules for drinking water unit processes. All editable."""
    # screening
    screen_drive_kw: float = 1.5
    # coagulation and flocculation
    rapid_mix_time_s: float = 30.0
    rapid_mix_g_per_s: float = 800.0
    floc_time_min: float = 20.0
    floc_g_per_s: float = 40.0
    floc_stages: int = 3
    floc_swd_m: float = 4.0
    # clarification
    sed_surface_loading_m_h: float = 1.5          # conventional horizontal-flow basin
    sed_swd_m: float = 4.0
    daf_loading_m_h: float = 10.0                 # on total flow including recycle
    daf_recycle_fraction: float = 0.10
    daf_saturator_kpa: float = 500.0
    daf_swd_m: float = 3.0
    densadeg_rise_m_h: float = 25.0               # over the lamella settling area
    densadeg_detention_min: float = 15.0          # rapid mix, reactor and settler-thickener
    densadeg_swd_m: float = 6.0
    daf_building_area_factor: float = 1.4         # building floor area over DAF cell plan area
    daf_building_eaves_m: float = 7.0
    daff_rate_m_h: float = 10.0                   # on flow including recycle, with one cell out of service
    daff_box_depth_m: float = 7.5                 # invert to top of wall: filter box plus the flotation zone
    actiflo_rise_m_h: float = 40.0
    actiflo_detention_min: float = 10.0
    actiflo_swd_m: float = 6.0
    softening_rise_m_h: float = 2.5               # solids-contact clarifier
    # granular filtration
    rgf_rate_m_h: float = 8.0                     # at design flow with one filter out of service
    rgf_max_cell_m2: float = 80.0
    rgf_min_filters: int = 4
    rgf_anthracite_m: float = 0.6
    rgf_sand_m: float = 0.3
    rgf_box_depth_m: float = 6.0                  # invert to top of wall: plenum, underdrain, media, water over the bed, freeboard
    rgf_gallery_area_factor: float = 1.0          # pipe gallery, inlet, outlet and wash water channels: plan area over bed area
    rgf_backwash_rate_m_h: float = 45.0           # duty the backwash pumps are sized for
    # Water used in one wash: a combined air and water stage at a low water rate, then a water-only rinse.
    rgf_combined_wash_rate_m_h: float = 6.0
    rgf_combined_wash_minutes: float = 4.0
    rgf_rinse_rate_m_h: float = 34.0
    rgf_rinse_minutes: float = 6.5
    rgf_backwash_head_m: float = 12.0
    rgf_air_scour_m_h: float = 55.0
    rgf_air_scour_kpa: float = 35.0
    rgf_run_hours: float = 48.0                   # for annual washwater
    ssf_rate_m_h: float = 0.2
    ssf_sand_m: float = 1.0
    ssf_box_depth_m: float = 2.8
    greensand_rate_m_h: float = 12.0
    greensand_bed_m: float = 0.75
    greensand_max_vessel_dia_m: float = 3.5
    # activated carbon
    gac_ebct_min: float = 15.0                    # empty bed contact time with all contactors in service
    bac_ebct_min: float = 15.0
    carbon_ebct_all_in_service: bool = True       # False: the contact time is held with one contactor out of service
    carbon_loading_m_h: float = 10.0
    carbon_bulk_density_kg_m3: float = 450.0
    carbon_box_freeboard_m: float = 2.5           # plenum and underdrain below the bed; expansion and water above it
    carbon_max_cell_m2: float = 110.0             # largest open concrete cell, as built at large plants
    carbon_contactor_type: str = "auto"           # "auto": pressure vessels up to the flow below, concrete cells above; or "pressure" / "concrete"
    carbon_pressure_max_flow_ml_d: float = 20.0   # design flow up to which steel pressure vessels are used
    carbon_vessel_max_diameter_m: float = 4.5     # largest pressure vessel
    carbon_vessel_diameters_m: Tuple[float, ...] = (1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5)
    carbon_vessel_expansion: float = 0.30         # bed expansion allowed for in the vessel straight side
    carbon_vessel_plinth_m: float = 0.4
    carbon_gallery_area_factor: float = 1.0       # pipe gallery, inlet, outlet and wash water channels: plan area over bed area
    baffle_wall_thickness_m: float = 0.2          # internal baffle walls of contact tanks
    baffle_spacing_to_width: float = 0.75         # baffle spacing as a share of the cell width
    baffle_length_to_width: float = 0.85          # each baffle spans this share of the cell width
    # membranes
    uf_flux_lmh: float = 60.0
    uf_recovery: float = 0.95                     # on clarified water, or raw water up to uf_turbidity_low_ntu
    uf_recovery_turbid: float = 0.87              # on raw water at or above uf_turbidity_high_ntu: washes come twice as often
    uf_turbidity_low_ntu: float = 10.0
    uf_turbidity_high_ntu: float = 50.0
    uf_feed_head_m: float = 25.0
    uf_max_train_m2: float = 5000.0
    nf_flux_lmh: float = 25.0
    nf_recovery: float = 0.85
    nf_feed_bar: float = 8.0
    ro_flux_lmh: float = 20.0
    ro_recovery: float = 0.75
    membrane_standby_trains: int = 0              # NF and RO trains installed beyond those needed at design flow
    ro_two_stage_above: float = 0.50              # recovery above which the concentrate is treated in a second stage
    ro_three_stage_above: float = 0.80            # and in a third
    ro_energy_recovery: bool = False              # turbocharger on the concentrate, boosting the feed to the last stage
    ro_energy_recovery_efficiency: float = 0.60   # hydraulic energy passed from concentrate to feed
    ro_stage_loss_bar: float = 1.5                # pressure lost through each stage, feed to concentrate
    element_area_m2: float = 37.0                 # 8-inch spiral-wound element
    elements_per_vessel: int = 7
    max_vessels_per_train: int = 60
    # oxidation and disinfection
    ozone_dose_mg_l: float = 2.5                  # applied dose where ozone is not followed by biological carbon, or the organic carbon is not given
    ozone_per_mg_toc: float = 1.0                 # ozone ahead of biological carbon: mg of ozone per mg of raw water organic carbon
    ozone_dose_max_mg_l: float = 4.0              # and no more than this
    bac_support_sand_m: float = 0.3               # sand layer under the carbon in a biological carbon contactor
    ozone_contact_min: float = 10.0
    ozone_swd_m: float = 6.0
    ozone_kwh_per_kg: float = 10.0
    ozone_in_oxygen_wt: float = 0.10
    ozone_oxygen_source: str = "lox"              # feed gas: "lox" delivered liquid oxygen; "psa" oxygen made on site by
                                                  # pressure swing adsorption; "air" dried air
    ozone_kwh_per_kg_air: float = 18.0            # generator power on dried air
    ozone_in_air_wt: float = 0.025                # ozone by weight in air
    air_prep_kwh_per_kg_o3: float = 6.0           # compression and drying of the feed air, per kg of ozone
    psa_kwh_per_kg_o2: float = 1.2                # on-site oxygen generation, feed air compression included
    psa_oxygen_purity: float = 0.93
    chlorine_contact_min: float = 30.0
    chlorine_baffle_factor: float = 0.6
    chlorine_swd_m: float = 4.0
    uv_kwh_per_ml: float = 25.0                   # installed lamp power basis, disinfection
    aop_kwh_per_ml: float = 70.0
    # chemical systems
    chemical_storage_days: float = 30.0
    dosing_pump_kw: float = 0.37
    # residuals
    solids_per_ntu: float = 1.3                   # mg/L suspended solids per NTU
    alum_sludge_factor: float = 0.44              # kg solids per kg alum (as Al2(SO4)3.14H2O)
    ferric_sludge_factor: float = 0.66            # kg solids per kg FeCl3
    pacl_sludge_factor: float = 1.53              # kg Al(OH)3 per kg PACl as Al2O3
    solids_per_hu: float = 0.2                    # mg/L per Hazen unit of true colour
    iron_sludge_factor: float = 1.91              # Fe to Fe(OH)3
    manganese_sludge_factor: float = 1.58         # Mn to MnO2
    algae_pg_per_cell: float = 100.0              # dry mass per algal cell, pg
    lime_sludge_factor: float = 2.7               # kg CaCO3 per kg Ca(OH)2
    soda_sludge_factor: float = 0.94              # kg CaCO3 per kg Na2CO3
    thickener_solids_loading_kg_m2_d: float = 20.0
    washwater_tank_washes: float = 2.0            # wash water recovery tank holds this many washes
    washwater_lamella_rate_m_h: float = 5.0       # wash water lamella, on plan area
    sludge_tank_hours: float = 72.0               # sludge tank holds this long of its feed (three days)
    return_tank_minutes: float = 30.0             # supernatant return tank
    reservoir_return_head_m: float = 20.0         # reservoir return pumps, until the main is designed
    residuals_tank_depth_m: float = 4.0
    dewatering_hours_per_day: float = 12.0
    cake_ds_pct: float = 20.0
    softening_cake_ds_pct: float = 35.0
    # general
    pump_efficiency: float = 0.70
    blower_efficiency: float = 0.65
    motor_margin: float = 1.10

    def rgf_wash_volume_m3_per_m2(self) -> float:
        """Water used in one filter wash, per m² of bed."""
        return (self.rgf_combined_wash_rate_m_h * self.rgf_combined_wash_minutes
                + self.rgf_rinse_rate_m_h * self.rgf_rinse_minutes) / 60.0

    def notes(self) -> List[str]:
        return [
            "All units are sized on the design flow: average day flow × the peak factor. Where the train has membranes, "
            "each unit upstream is sized for the membrane feed (product flow ÷ recovery).",
            f"Rapid mix: {self.rapid_mix_time_s:g} s at G = {self.rapid_mix_g_per_s:g} s⁻¹, two chambers each rated for the "
            f"design flow. Flocculation: {self.floc_time_min:g} min in {self.floc_stages} stages at a mean G of "
            f"{self.floc_g_per_s:g} s⁻¹, water depth {self.floc_swd_m:g} m.",
            f"Sedimentation: conventional horizontal-flow basins at {self.sed_surface_loading_m_h:g} m/h, depth "
            f"{self.sed_swd_m:g} m. High-rate proprietary clarifiers (lamella, sludge-blanket, ballasted) are much smaller: "
            "substitute the supplier's rate if one is selected.",
            f"DAF: {self.daf_loading_m_h:g} m/h on flow including {self.daf_recycle_fraction:.0%} recycle, saturator at "
            f"{self.daf_saturator_kpa:g} kPa, housed in a building of {self.daf_building_area_factor:g} x the cell plan area. "
            f"DAFF: {self.daff_rate_m_h:g} m/h through the bed on flow including recycle, with one cell out of service; "
            f"cell {self.daff_box_depth_m:g} m deep; media and washing as the rapid gravity filters; housed as DAF. "
            f"Densadeg: {self.densadeg_rise_m_h:g} m/h over the lamella, {self.densadeg_detention_min:g} min detention. "
            f"Ballasted clarification: {self.actiflo_rise_m_h:g} m/h rise, "
            f"{self.actiflo_detention_min:g} min total detention.",
            f"Rapid gravity filters: {self.rgf_rate_m_h:g} m/h with one filter out of service, cells up to "
            f"{self.rgf_max_cell_m2:g} m², at least {self.rgf_min_filters}; dual media {self.rgf_anthracite_m:g} m anthracite "
            f"over {self.rgf_sand_m:g} m sand; each wash {self.rgf_combined_wash_minutes:g} min of air with water at "
            f"{self.rgf_combined_wash_rate_m_h:g} m/h, then a {self.rgf_rinse_minutes:g} min rinse at {self.rgf_rinse_rate_m_h:g} m/h "
            f"({self.rgf_wash_volume_m3_per_m2():.2f} m³ per m² of bed); backwash pumps sized for {self.rgf_backwash_rate_m_h:g} m/h, "
            f"air scour {self.rgf_air_scour_m_h:g} m/h at {self.rgf_air_scour_kpa:g} kPa; one wash every "
            f"{self.rgf_run_hours:g} h for annual washwater.",
            f"Slow sand filters: {self.ssf_rate_m_h:g} m/h, {self.ssf_sand_m:g} m sand. Greensand pressure filters: "
            f"{self.greensand_rate_m_h:g} m/h, {self.greensand_bed_m:g} m bed, vessels up to {self.greensand_max_vessel_dia_m:g} m diameter.",
            f"Activated carbon: empty bed contact time {self.gac_ebct_min:g} min (GAC) and {self.bac_ebct_min:g} min (BAC) with "
            + ("all contactors in service" if self.carbon_ebct_all_in_service else "one contactor out of service")
            + f"; bed area for {self.carbon_loading_m_h:g} m/h with one contactor out of service; bulk density "
            f"{self.carbon_bulk_density_kg_m3:g} kg/m³. Up to {self.carbon_pressure_max_flow_ml_d:g} ML/d design flow the carbon is in steel "
            f"pressure vessels of up to {self.carbon_vessel_max_diameter_m:g} m diameter; above that, in open concrete cells of up to "
            f"{self.carbon_max_cell_m2:g} m² with a pipe gallery, as built at large plants. Either can be selected.",
            f"MF/UF: {self.uf_flux_lmh:g} L/m²·h at {self.uf_recovery:.0%} recovery with one train out of service; on raw water "
            f"with no clarification ahead, recovery falls from {self.uf_turbidity_low_ntu:g} NTU to {self.uf_recovery_turbid:.0%} at "
            f"{self.uf_turbidity_high_ntu:g} NTU. "
            f"NF and RO staging: one stage to {self.ro_two_stage_above:.0%} recovery, two to {self.ro_three_stage_above:.0%}, three above, "
            f"each stage about half the vessels of the one before; {self.membrane_standby_trains} standby train(s). "
            f"NF: {self.nf_flux_lmh:g} L/m²·h, {self.nf_recovery:.0%} recovery, {self.nf_feed_bar:g} bar. "
            f"RO: {self.ro_flux_lmh:g} L/m²·h, {self.ro_recovery:.0%} recovery, feed pressure = concentrate osmotic pressure "
            f"(0.7 bar per 1,000 mg/L) + 7 bar, at least 10 bar. "
            f"Spiral-wound elements of {self.element_area_m2:g} m², {self.elements_per_vessel} per vessel.",
            f"Ozone: {self.ozone_dose_mg_l:g} mg/L applied dose, or ahead of biological carbon {self.ozone_per_mg_toc:g} mg per mg of raw water "
            f"organic carbon up to {self.ozone_dose_max_mg_l:g} mg/L; {self.ozone_contact_min:g} min contact, "
            f"{self.ozone_kwh_per_kg:g} kWh per kg ozone, oxygen feed at {self.ozone_in_oxygen_wt:.0%} ozone by weight. "
            + ({"psa": f"Oxygen is made on site by pressure swing adsorption (PSA) at {self.psa_oxygen_purity:.0%} purity, "
                       f"{self.psa_kwh_per_kg_o2:g} kWh per kg of oxygen.",
                "air": f"Selected feed gas is dried air: ozone at {self.ozone_in_air_wt:.1%} by weight, {self.ozone_kwh_per_kg_air:g} kWh "
                       f"per kg at the generator plus {self.air_prep_kwh_per_kg_o3:g} kWh per kg for air compression and drying."
                }.get(self.ozone_oxygen_source, "Oxygen is delivered as liquid oxygen (LOX)."))
            + " Feed gas can be LOX, PSA or dried air.",
            f"Chlorine contact tank: {self.chlorine_contact_min:g} min effective contact at a baffle factor of "
            f"{self.chlorine_baffle_factor:g}. UV: installed power from {self.uv_kwh_per_ml:g} kWh/ML "
            f"(disinfection) and {self.aop_kwh_per_ml:g} kWh/ML (advanced oxidation) at the design flow.",
            f"Chemical systems: {self.chemical_storage_days:g} days' storage at the average dose in two tanks, duty and "
            "standby dosing pumps.",
            f"Residuals: solids from {self.solids_per_ntu:g} mg/L per NTU, {self.solids_per_hu:g} per Hazen unit of colour, "
            f"iron x {self.iron_sludge_factor:g}, manganese x {self.manganese_sludge_factor:g}, algal cells at "
            f"{self.algae_pg_per_cell:g} pg each, plus {self.alum_sludge_factor:g} kg per kg alum, "
            f"{self.pacl_sludge_factor:g} per kg PACl as Al2O3 or "
            f"{self.ferric_sludge_factor:g} kg per kg ferric chloride; softening solids {self.lime_sludge_factor:g} kg per kg lime "
            f"and {self.soda_sludge_factor:g} per kg soda ash. Gravity thickeners at "
            f"{self.thickener_solids_loading_kg_m2_d:g} kg/m²·d; dewatering runs {self.dewatering_hours_per_day:g} h/d.",
            f"Pumps at {self.pump_efficiency:g} efficiency, blowers at {self.blower_efficiency:g}; motor ratings are the next "
            f"standard size above duty power × {self.motor_margin:g}.",
            "These are generic concept-stage rates, not confirmed for any site. Replace them with piloted, supplier or client "
            "values before the quantities are relied on.",
        ]


# Typical allowances for work the bill does not measure, as a share of the value of the measured works
# (sections B to E once priced). They let an estimator see the size of what is left out. Planning values.
MEASURED = "the measured civil, mechanical, electrical and control works"
ADD_ON_ALLOWANCES = [
    ("interconnecting pipework and channels", 11.0, MEASURED),
    ("service ducting, connections and tie-ins, service diversions, surveys, landscaping and the electrical supply", 2.0, MEASURED),
    ("contractor's preliminaries, design, overheads, profit and risk", 38.0, MEASURED),
    ("movement from tender to outturn", 6.0, MEASURED),
    ("owner's project management, operations input, commercial and overheads", 33.0, MEASURED),
]
PFC_KVAR_PER_KW = 0.4            # power factor correction per kW of duty motor load
UPS_KVA = 15.0                   # control system, instruments and telemetry
UPS_MINUTES = 15.0

EXCLUSIONS = [
    "Raw water intake, raw water pumping and transfer mains",
    "Treated water storage (clear water tank), high-lift pumping and distribution",
    "Interconnecting pipework, channels, manual valves and flow splitting between units",
    "Cable, cable ladder and conduit, earthing, lightning protection, lighting and small power installation",
    "High-voltage supply, network connection and supply authority works",
    "Control software, configuration, telemetry and integration with existing systems",
    "Buildings other than a DAF or DAFF building: filter gallery, membrane hall, chemical building, ozone and UV rooms, control room, laboratory, amenities",
    "Chemical bunding, delivery bays, safety showers and ventilation",
    "Walkways, handrails, covers, launders, weirs, baffles and access platforms",
    "Final disposal of sludge, brine and other residuals",
    "Piling, ground improvement and anti-flotation measures: structures are measured as ground-bearing on good ground",
    "Site works: roads, drainage, fencing, landscaping, services, dewatering, rock",
    "Demolition, staging and temporary works for work on an operating plant",
    "Commissioning, validation, spares, training and operating manuals",
    "Labour, maintenance and consumables other than those in section F",
]


def _pump_kw(flow_m3_h: float, head_m: float, eff: float) -> float:
    return flow_m3_h / 3600.0 * 1000.0 * 9.81 * head_m / 1000.0 / eff


def section_thicknesses(wall_h: float, cb: CivilBasis) -> Tuple[float, float, str]:
    """Wall and base slab thickness for a rectangular structure of this wall height, and how they were set."""
    return cb.wall_t(wall_h), cb.slab_t(wall_h), cb.how()


def _box(n: int, plan_each_m2: float, water_depth_m: float, cb: CivilBasis, lw: Optional[float] = None) -> Dict[str, float]:
    """Rectangular free-standing structures: n units of a given plan area and water depth."""
    lw = lw or cb.length_to_width
    w = math.sqrt(plan_each_m2 / lw)
    l = w * lw
    wall_h = water_depth_m + cb.freeboard_m
    wall_t, slab_t, how = section_thicknesses(wall_h, cb)
    wall_len = 2.0 * (l + w)
    wall_conc = wall_len * wall_h * wall_t
    slab_l, slab_w = l + 2 * wall_t, w + 2 * wall_t
    slab_conc = slab_l * slab_w * slab_t
    exc_depth = cb.buried_fraction * wall_h + slab_t
    exc = (slab_l + 2 * cb.working_space_m) * (slab_w + 2 * cb.working_space_m) * exc_depth
    return dict(n=n, length=l, width=w, wall_height=wall_h, wall_conc=wall_conc * n, slab_conc=slab_conc * n,
                formwork=2.0 * wall_len * wall_h * n, excavation=exc * n, wall_t=wall_t, slab_t=slab_t, how=how)


def _circular(area_m2: float, cb: CivilBasis) -> Dict[str, float]:
    """Circular tanks: the floor thickens with diameter unless the user has entered a slab thickness."""
    geo = _clarifiers(area_m2, cb)
    geo["how"] = "entered" if cb.slab_thickness_user_m else "by diameter"
    return geo


def _n_with_one_out(required_area_m2: float, max_each_m2: float, minimum: int) -> int:
    """Units so that the required area is met with one unit out of service."""
    return max(minimum, int(math.ceil(required_area_m2 / max_each_m2)) + 1)


def ro_feed_bar(tds_mg_l: float, recovery: float) -> float:
    """Feed pressure: concentrate osmotic pressure plus 7 bar net driving pressure and losses, at least 10 bar."""
    osmotic_conc = 0.0007 * tds_mg_l / max(1.0 - recovery, 0.05)      # about 0.7 bar per 1,000 mg/L
    return max(10.0, osmotic_conc + 7.0)


def ro_stages(recovery: float, vessels_per_train: int, b: "DWBasis") -> List[int]:
    """Vessels in each stage of one train. Each stage has about half the vessels of the one before (2:1, 4:2:1),
    which keeps the flow through each vessel up as permeate is drawn off."""
    n = 1 if recovery <= b.ro_two_stage_above else (2 if recovery <= b.ro_three_stage_above else 3)
    n = max(1, min(n, vessels_per_train))
    weights = [2 ** (n - 1 - k) for k in range(n)]
    out = [max(1, int(round(vessels_per_train * w / sum(weights)))) for w in weights]
    out[0] += vessels_per_train - sum(out)
    return out


MEMBRANE_PRETREATMENT = ("sedimentation", "daf", "daff", "densadeg", "actiflo", "actiflo_carb", "lamella",
                         "rapid_gravity_filtration", "slow_sand_filtration")


def uf_recovery_for(techs: List[str], turbidity_ntu: Optional[float], b: "DWBasis") -> Tuple[float, str]:
    """MF/UF recovery for the water the membrane actually sees. Clarified or filtered feed gets the base recovery.
    On raw water the recovery falls between the low and high turbidity as the backwash interval shortens."""
    base = b.uf_recovery
    if "mf_uf" not in techs or turbidity_ntu is None or b.uf_recovery_turbid >= base:
        return base, ""
    if any(t in techs[:techs.index("mf_uf")] for t in MEMBRANE_PRETREATMENT):
        return base, "clarified or filtered feed"
    lo, hi = b.uf_turbidity_low_ntu, b.uf_turbidity_high_ntu
    x = min(1.0, max(0.0, (float(turbidity_ntu) - lo) / (hi - lo)))
    if x <= 0:
        return base, ""
    rec = base - x * (base - b.uf_recovery_turbid)
    return rec, (f"raw water at {float(turbidity_ntu):g} NTU straight to the membranes: recovery {rec:.0%}, down from {base:.0%} "
                 f"below {lo:g} NTU ({b.uf_recovery_turbid:.0%} at {hi:g} NTU and above)")


def flow_factors(techs: List[str], b: "DWBasis") -> Dict[str, float]:
    """
    Flow each unit must deliver, as a multiple of the product flow. Membranes reject part of
    their feed, so every unit upstream of one is sized for that membrane's feed.
    """
    out: Dict[str, float] = {}
    f = 1.0
    for t in reversed(techs):
        out[t] = f
        if t == "ro":
            f /= b.ro_recovery
        elif t == "nf":
            f /= b.nf_recovery
        elif t == "mf_uf":
            f /= b.uf_recovery
    out["__raw__"] = f
    return out


def build_dw_boq(inputs: dict, results: dict, title: str = "", basis: Optional[DWBasis] = None,
                 civil_basis: Optional[CivilBasis] = None, me_basis: Optional[MEBasis] = None,
                 product: str = "AquaPoint", exclusions: Optional[List[str]] = None) -> BillOfQuantities:
    b = basis or DWBasis()
    _o2 = str(inputs.get("ozone_oxygen_source") or "").lower()
    if _o2 in ("lox", "psa", "air") and _o2 != b.ozone_oxygen_source:
        from dataclasses import replace as _replace_b
        b = _replace_b(b, ozone_oxygen_source=_o2)
    _uf_rec, _uf_note = uf_recovery_for(list(inputs.get("selected_technologies", []) or []),
                                        (inputs.get("source_water", {}) or {}).get("turbidity_ntu"), b)
    if abs(_uf_rec - b.uf_recovery) > 1e-9:
        from dataclasses import replace as _replace_uf
        b = _replace_uf(b, uf_recovery=_uf_rec, uf_recovery_turbid=_uf_rec)
    cb = civil_basis or CivilBasis()
    _wt, _st = inputs.get("civil_wall_thickness_m"), inputs.get("civil_slab_thickness_m")
    if _wt or _st:                                           # the user's own section sizes
        from dataclasses import replace as _replace
        cb = _replace(cb, wall_thickness_user_m=float(_wt) if _wt else cb.wall_thickness_user_m,
                      slab_thickness_user_m=float(_st) if _st else cb.slab_thickness_user_m)
    mb = me_basis or MEBasis()
    techs: List[str] = list(inputs.get("selected_technologies", []) or [])
    sw = inputs.get("source_water", {}) or {}
    q_avg = float(inputs.get("flow_ML_d", 0) or 0)
    pf = float(inputs.get("peak_factor", 1.5) or 1.5)
    q_des = q_avg * pf                                   # ML/d
    qh = q_des * 1000.0 / 24.0                           # m³/h at design flow
    qh_avg = q_avg * 1000.0 / 24.0
    chems = (results.get("chemical_use", {}) or {}).get("chemicals", {}) or {}
    label = lambda t: TECHNOLOGIES.get(t, {}).get("label", t)

    boq = BillOfQuantities(
        title=title or "AquaPoint treatment train",
        technology_codes=techs,
        civil_basis_notes=cb.notes(),
        me_basis_notes=[
            f"Maximum demand = duty motor ratings × {mb.demand_factor:g} + {mb.small_power_allowance:.0%} small power, at "
            f"power factor {mb.power_factor:g}. Two transformers, each rated for the whole demand × {mb.transformer_spare:g}.",
            f"Control: {mb.io_per_vsd} I/O per variable speed drive, {mb.io_per_dol} per fixed-speed starter, "
            f"{mb.io_per_instrument} per instrument, {mb.io_per_valve} per actuated valve, × {mb.io_spare:g} spare.",
        ],
        process_assumptions=b.notes(),
    )
    counters: Dict[str, int] = {}
    motors: List[MotorGroup] = []
    n_valves = 0
    instruments: List[tuple] = []
    conc_total = 0.0

    def add(section, description, quantity, unit, basis_text=""):
        counters[section] = counters.get(section, 0) + 1
        q = None if quantity is None else float(quantity)
        boq.items.append(BoQItem(section, f"{section}{counters[section]:02d}", description, q, unit, basis_text))

    def motor(desc, n_duty, n_standby, duty_kw_each, tech, vsd=True, detail="", absorbed_avg=None):
        rating = std_motor(max(duty_kw_each, 0.0) * b.motor_margin)
        absorbed = (n_duty * duty_kw_each) if absorbed_avg is None else absorbed_avg
        motors.append(MotorGroup(desc, n_duty, n_standby, rating, absorbed, vsd, detail))
        cfg = f"{n_duty} duty" + (f" + {n_standby} standby" if n_standby else ", no installed standby")
        drive = "variable speed" if vsd else "fixed speed"
        add("C", f"{desc}: {rating:g} kW each, {drive}", n_duty + n_standby, "No.",
            f"{tech}; {cfg}" + (f"; {detail}" if detail else ""))

    def civil(name, geo, tech, slab_key="slab_conc", shape=""):
        nonlocal conc_total
        add("E", f"{name}: wall concrete", geo["wall_conc"], "m³", shape or tech)
        wt, stk, how = geo.get("wall_t", cb.wall_thickness_m), geo.get("slab_t", cb.base_slab_thickness_m), geo.get("how", "fixed")
        add("E", f"{name}: base slab concrete", geo[slab_key], "m³",
            (f"{stk:.2f} m slab" if slab_key == "slab_conc" else f"{stk:.2f} m floor") + f", walls {wt:.2f} m ({how})")
        add("E", f"{name}: wall formwork", geo["formwork"], "m²", "both faces")
        low = name.lower()
        kind = ("circular" if slab_key != "slab_conc" else
                "filter" if any(w in low for w in ("filter", "contactor", "daff")) else "water_tank")
        add("E", f"{name}: reinforcement", (geo["wall_conc"] + geo[slab_key]) * cb.rebar(kind) / 1000.0,
            "t", f"{cb.rebar(kind):g} kg/m³, " + {"circular": "circular tank", "filter": "filter or contactor",
                                                  "water_tank": "water works tank"}[kind])
        add("E", f"{name}: bulk excavation", geo["excavation"], "m³", f"{cb.buried_fraction:.0%} buried")
        conc_total += geo["wall_conc"] + geo[slab_key]

    def baffles(name, geo):
        """Internal baffle walls of a contact tank: across the cell, spaced along its length, full wall height."""
        nonlocal conc_total
        per_cell = max(0, int(math.ceil(geo["length"] / (b.baffle_spacing_to_width * geo["width"]))) - 1)
        if per_cell <= 0:
            return
        face = per_cell * geo["n"] * b.baffle_length_to_width * geo["width"] * geo["wall_height"]
        conc = face * b.baffle_wall_thickness_m
        add("E", f"{name}: baffle wall concrete", conc, "m³",
            f"{per_cell} per cell, {b.baffle_length_to_width * geo['width']:.1f} m long, {b.baffle_wall_thickness_m:g} m thick")
        add("E", f"{name}: baffle wall formwork", 2.0 * face, "m²", "both faces")
        add("E", f"{name}: baffle wall reinforcement", conc * cb.rebar("water_tank") / 1000.0, "t",
            f"{cb.rebar('water_tank'):g} kg/m³")
        conc_total += conc

    def rect(name, n, plan_each, depth, tech, unit_word="units", lw=None, extra=""):
        geo = _box(n, plan_each, depth, cb, lw)
        shape = f"{n} {unit_word}, {geo['length']:.1f} m × {geo['width']:.1f} m, {depth:g} m water depth"
        add("B", name, n * plan_each * depth, "m³", f"{tech}; {shape}" + (f"; {extra}" if extra else ""))
        civil(name, geo, tech, shape=shape)
        return geo

    # ── A. design basis ─────────────────────────────────────────────────────
    add("A", "Average day flow", q_avg, "ML/d", "input")
    add("A", "Design flow", q_des, "ML/d", f"average × peak factor {pf:g}; all units sized on this flow")
    add("A", "Design flow", qh, "m³/h", "as above")
    add("A", "Annual production", q_avg * 365.0, "ML/yr", "average day flow × 365")
    for key, lab, unit in (("turbidity_ntu", "Raw water turbidity", "NTU"), ("toc_mg_l", "Raw water TOC", "mg/L"),
                           ("tds_mg_l", "Raw water TDS", "mg/L"), ("hardness_mg_l", "Raw water hardness", "mg/L as CaCO₃"),
                           ("iron_mg_l", "Raw water iron", "mg/L"), ("manganese_mg_l", "Raw water manganese", "mg/L")):
        if sw.get(key) is not None:
            add("A", lab, sw.get(key), unit, "source water input")
    add("A", "Unit processes in train", len(techs), "No.", " → ".join(label(t) for t in techs))
    factors = flow_factors(techs, b)
    if factors["__raw__"] > 1.0 + 1e-9:
        add("A", "Feed water required at design flow", q_des * factors["__raw__"], "ML/d",
            f"{factors['__raw__']:.3f} × product flow, after membrane recoveries; units upstream of a membrane are sized for its feed")

    # Ozone ahead of biological carbon is dosed on the organic carbon in the raw water; otherwise at the fixed dose.
    ozone_dose, ozone_dose_basis = b.ozone_dose_mg_l, f"{b.ozone_dose_mg_l:g} mg/L applied dose"
    _toc = sw.get("toc_mg_l")
    if (b.ozone_per_mg_toc > 0 and "ozonation" in techs and "bac" in techs
            and techs.index("bac") > techs.index("ozonation") and _toc):
        ozone_dose = min(b.ozone_dose_max_mg_l, b.ozone_per_mg_toc * float(_toc))
        ozone_dose_basis = (f"{ozone_dose:.2g} mg/L: {b.ozone_per_mg_toc:g} mg per mg of raw water organic carbon ({float(_toc):g} mg/L)"
                            + (f", held at the {b.ozone_dose_max_mg_l:g} mg/L maximum" if b.ozone_per_mg_toc * float(_toc) > b.ozone_dose_max_mg_l else ""))

    washwater_m3_d = 0.0
    brine_m3_d = 0.0
    q_des_product, qh_product, qh_avg_product, q_avg_product = q_des, qh, qh_avg, q_avg

    for t in techs:
        L = label(t)
        # this unit must deliver the product flow × the recoveries of the membranes downstream of it
        q_des = q_des_product * factors[t]
        qh = qh_product * factors[t]
        qh_avg = qh_avg_product * factors[t]
        q_avg = q_avg_product * factors[t]

        if t == "screening":
            add("C", "Fine screens, automatic", 2, "No.", f"{L}; 1 duty + 1 standby, each rated {qh:,.0f} m³/h")
            motor("Screen drives", 1, 1, b.screen_drive_kw / b.motor_margin, L, vsd=False)
            instruments.append(("Differential level across screens", 2, "one per screen"))

        elif t == "coagulation_flocculation":
            v_mix = qh / 3600.0 * b.rapid_mix_time_s
            rect("Rapid mix chambers", 2, v_mix / 3.0, 3.0, L, "chambers", lw=1.0,
                 extra=f"{b.rapid_mix_time_s:g} s each at design flow; each rated for the whole flow")
            p_mix = b.rapid_mix_g_per_s ** 2 * 1.0e-3 * v_mix / 1000.0
            motor("Rapid mixers", 1, 1, p_mix, L, vsd=False, detail=f"G = {b.rapid_mix_g_per_s:g} s⁻¹")
            v_floc = qh * b.floc_time_min / 60.0
            n_tr = 2
            rect("Flocculation basins", n_tr, v_floc / n_tr / b.floc_swd_m, b.floc_swd_m, L, "trains",
                 extra=f"{b.floc_time_min:g} min at design flow, {b.floc_stages} stages each")
            p_floc_each = b.floc_g_per_s ** 2 * 1.0e-3 * (v_floc / n_tr / b.floc_stages) / 1000.0
            motor("Flocculators", n_tr * b.floc_stages, 0, p_floc_each, L, detail=f"one per stage; mean G = {b.floc_g_per_s:g} s⁻¹")
            instruments += [("Streaming current or pH analysers", 2, "coagulation control"),
                            ("Raw water turbidity meter", 1, "plant inlet"),
                            ("Raw water flow meter", 1, "plant inlet")]

        elif t == "sedimentation":
            area = qh / b.sed_surface_loading_m_h
            n = max(2, int(math.ceil(area / 600.0)))
            add("B", "Sedimentation basins: surface area", area, "m²", f"{L}; {b.sed_surface_loading_m_h:g} m/h at design flow")
            rect("Sedimentation basins", n, area / n, b.sed_swd_m, L, "basins", lw=4.0)
            add("C", "Sludge scrapers, travelling or chain-and-flight", n, "No.", f"{L}; one per basin")
            motor("Scraper drives", n, 0, 0.75 / b.motor_margin, L, vsd=False)
            motor("Clarifier sludge pumps", 1, 1, _pump_kw(max(qh * 0.02, 5.0), 10.0, b.pump_efficiency), L,
                  detail="2% of design flow at 10 m")
            n_valves += n * 2
            instruments.append(("Settled water turbidity meters", n, "one per basin"))

        elif t == "daf":
            q_tot = qh * (1.0 + b.daf_recycle_fraction)
            area = q_tot / b.daf_loading_m_h
            n = max(2, int(math.ceil(area / 100.0)) + 1)
            add("B", "DAF cells: surface area", area, "m²",
                f"{L}; {b.daf_loading_m_h:g} m/h including {b.daf_recycle_fraction:.0%} recycle; {n} cells so one can be out of service")
            rect("DAF cells", n, area / (n - 1), b.daf_swd_m, L, "cells", lw=2.0)
            add("C", "Float scrapers or hydraulic desludging", n, "No.", f"{L}; one per cell")
            motor("Float scraper drives", n, 0, 0.55 / b.motor_margin, L, vsd=False)
            motor("Recycle pumps", 1, 1, _pump_kw(qh * b.daf_recycle_fraction, b.daf_saturator_kpa / 9.81, b.pump_efficiency), L,
                  detail=f"{qh * b.daf_recycle_fraction:,.0f} m³/h at {b.daf_saturator_kpa:g} kPa")
            add("C", "Air saturators", 2, "No.", f"{L}; 1 duty + 1 standby, {b.daf_saturator_kpa:g} kPa")
            motor("Air compressors", 1, 1, 5.5 / b.motor_margin, L, vsd=False)
            n_valves += n * 3
            instruments.append(("Clarified water turbidity meters", n, "one per cell"))
            # DAF is housed: wind and rain break up the float layer.
            cells_plan = area / (n - 1) * n
            floor = cells_plan * b.daf_building_area_factor
            side = math.sqrt(floor / 2.0)                       # 2:1 plan
            perimeter = 2.0 * (2.0 * side + side)
            add("E", "DAF building: floor area", floor, "m²",
                f"{L}; {b.daf_building_area_factor:g} x the cell plan area of {cells_plan:,.0f} m², for walkways and float handling")
            add("E", "DAF building: roof", floor, "m²", "portal frame, insulated sheeting")
            add("E", "DAF building: wall cladding", perimeter * b.daf_building_eaves_m, "m²",
                f"{b.daf_building_eaves_m:g} m eaves, {2 * side:.0f} m x {side:.0f} m plan")
            add("E", "DAF building: structural steel frame", floor * 0.045, "t", "45 kg per m² of floor")
            add("C", "DAF building ventilation system", 1, "No.", f"{L}; humid atmosphere over the cells")
            add("C", "DAF building overhead crane or monorail", 1, "No.", f"{L}; scraper and drive maintenance")
            boq.process_assumptions.append(
                "DAF is housed in a building. Its floor, roof, cladding and frame are measured; "
                "foundations, lighting and fit-out are not.")

        elif t == "daff":
            # Flotation over filtration: the cell is the clarifier and the filter, sized by the filter rate.
            q_tot = qh * (1.0 + b.daf_recycle_fraction)
            area_req = q_tot / b.daff_rate_m_h
            n = _n_with_one_out(area_req, b.rgf_max_cell_m2, b.rgf_min_filters)
            cell = area_req / (n - 1)
            add("B", "DAFF cells: flotation and filtering area installed", n * cell, "m²",
                f"{L}; {n} cells of {cell:.0f} m²; {b.daff_rate_m_h:g} m/h including {b.daf_recycle_fraction:.0%} recycle "
                "with one cell out of service")
            rect("DAFF cells (flotation zone over filter bed)", n, cell, b.daff_box_depth_m - cb.freeboard_m, L, "cells", lw=2.0)
            if b.rgf_gallery_area_factor > 0:
                rect("Filter pipe gallery and channels", 1, b.rgf_gallery_area_factor * n * cell, b.rgf_box_depth_m - cb.freeboard_m, L,
                     "structure", lw=8.0, extra=f"pipe gallery, inlet, outlet and wash water channels at {b.rgf_gallery_area_factor:g} × the bed area")
            add("C", "Filter underdrain floor (nozzles or blocks)", n * cell, "m²", L)
            add("C", "Filter media: anthracite, first fill", n * cell * b.rgf_anthracite_m, "m³", f"{L}; {b.rgf_anthracite_m:g} m deep")
            add("C", "Filter media: sand, first fill", n * cell * b.rgf_sand_m, "m³", f"{L}; {b.rgf_sand_m:g} m deep")
            add("C", "Recycle nozzle headers", n, "No.", f"{L}; one per cell, above the bed")
            add("C", "Float removal weirs and flushing channels", n, "No.", f"{L}; one per cell; float removed by flooding")
            add("C", "Actuated cell valves", n * 8, "No.",
                f"{L}; eight per cell: inlet, outlet, backwash, washwater outlet, air, filter-to-waste, recycle, float flush")
            n_valves += n * 8
            motor("Recycle pumps", 1, 1, _pump_kw(qh * b.daf_recycle_fraction, b.daf_saturator_kpa / 9.81, b.pump_efficiency), L,
                  detail=f"{qh * b.daf_recycle_fraction:,.0f} m³/h at {b.daf_saturator_kpa:g} kPa")
            add("C", "Air saturators", 2, "No.", f"{L}; 1 duty + 1 standby, {b.daf_saturator_kpa:g} kPa")
            motor("Air compressors", 1, 1, 5.5 / b.motor_margin, L, vsd=False)
            q_bw = cell * b.rgf_backwash_rate_m_h
            motor("Backwash pumps", 1, 1, _pump_kw(q_bw, b.rgf_backwash_head_m, b.pump_efficiency), L,
                  detail=f"{q_bw:,.0f} m³/h at {b.rgf_backwash_head_m:g} m", absorbed_avg=0.0)
            air = cell * b.rgf_air_scour_m_h
            motor("Air scour blowers", 1, 1, adiabatic_blower_kw(air, b.rgf_air_scour_kpa, b.blower_efficiency), L,
                  vsd=False, detail=f"{air:,.0f} Nm³/h at {b.rgf_air_scour_kpa:g} kPa", absorbed_avg=0.0)
            v_wash = cell * b.rgf_wash_volume_m3_per_m2()
            rect("Backwash water tank", 1, 2.0 * v_wash / 4.0, 4.0, L, "tank", extra="two washes")
            rect("Washwater recovery tank", 1, 2.0 * v_wash / 4.0, 4.0, L, "tank", extra="two washes; also receives flooded float")
            motor("Washwater return pumps", 1, 1, _pump_kw(max(v_wash / 4.0, 5.0), 10.0, b.pump_efficiency), L,
                  detail="one wash returned over 4 h at 10 m", absorbed_avg=0.0)
            washwater_m3_d += n * 24.0 / b.rgf_run_hours * v_wash
            instruments += [("Filtered water turbidity meters", n, "one per cell"),
                            ("Cell level transmitters", n, "one per cell"),
                            ("Cell high level switches", n, "one per cell"),
                            ("Cell headloss transmitters", n, "one per cell"),
                            ("Cell outlet flow meters", n, "one per cell"),
                            ("Backwash flow meter", 1, "backwash main"),
                            ("Recycle flow meter", 1, "recycle main"),
                            ("Combined filtered water turbidity meter", 1, "common outlet"),
                            ("Filter inlet channel level instruments", 3, "one transmitter and high and low switches"),
                            ("Air scour flow and pressure instruments", 4, "common air main flow, blower inlet and discharge pressure"),
                            ("Backwash tank level instruments", 3, "one transmitter and high and low switches")]
            add("D", "Filter control panels", math.ceil(n / 2.0), "No.", f"{L}; one for each pair of cells")
            add("D", "Wash sequence control panel", 1, "No.", f"{L}; backwash and air scour sequencing")
            # DAFF is housed, and the building covers the whole filter floor.
            cells_plan = n * cell
            floor = cells_plan * b.daf_building_area_factor
            side = math.sqrt(floor / 2.0)                       # 2:1 plan
            perimeter = 2.0 * (2.0 * side + side)
            add("E", "DAFF building: floor area", floor, "m²",
                f"{L}; {b.daf_building_area_factor:g} x the cell plan area of {cells_plan:,.0f} m², for walkways and pipe gallery")
            add("E", "DAFF building: roof", floor, "m²", "portal frame, insulated sheeting")
            add("E", "DAFF building: wall cladding", perimeter * b.daf_building_eaves_m, "m²",
                f"{b.daf_building_eaves_m:g} m eaves, {2 * side:.0f} m x {side:.0f} m plan")
            add("E", "DAFF building: structural steel frame", floor * 0.045, "t", "45 kg per m² of floor")
            add("C", "DAFF building ventilation system", 1, "No.", f"{L}; humid atmosphere over the cells")
            add("C", "DAFF building overhead crane or monorail", 1, "No.", f"{L}; valve and nozzle maintenance")
            boq.process_assumptions.append(
                "DAFF is housed in a building over all the cells. Its floor, roof, cladding and frame are measured; "
                "foundations, lighting and fit-out are not. The water used to flood the float off is not included "
                "in the washwater volume.")

        elif t == "densadeg":
            area = qh / b.densadeg_rise_m_h
            n = max(2, int(math.ceil(area / 150.0)) + 1)
            vol = qh * b.densadeg_detention_min / 60.0
            add("B", "Densadeg: lamella settling area", area, "m²",
                f"{L}; {b.densadeg_rise_m_h:g} m/h rise at design flow; {n} units so one can be out of service")
            rect("Densadeg units (rapid mix, reactor, settler-thickener)", n, vol / (n - 1) / b.densadeg_swd_m,
                 b.densadeg_swd_m, L, "units", extra=f"{b.densadeg_detention_min:g} min total detention")
            motor("Rapid mixers", n, 0, 300.0 ** 2 * 1.0e-3 * (vol / n / 15.0) / 1000.0, L, detail="one per unit; G about 300 s⁻¹")
            motor("Reactor turbines (internal recirculation)", n, 0,
                  100.0 ** 2 * 1.0e-3 * (vol / n / 2.0) / 1000.0, L, detail="one per unit; G about 100 s⁻¹")
            motor("Sludge recirculation pumps", n, 1, _pump_kw(max(qh * 0.04 / n, 2.0), 8.0, b.pump_efficiency), L,
                  detail="4% of design flow at 8 m, per unit")
            motor("Sludge extraction pumps", n, 1, _pump_kw(max(qh * 0.01 / n, 2.0), 15.0, b.pump_efficiency), L,
                  detail="thickened sludge, 1% of design flow at 15 m")
            add("C", "Lamella settling modules", area, "m²", f"{L}; plan area")
            add("C", "Thickener scraper drives and mechanisms", n, "No.", f"{L}; one per unit")
            motor("Scraper drives", n, 0, 0.75 / b.motor_margin, L, vsd=False)
            n_valves += n * 3
            instruments += [("Clarified water turbidity meters", n, "one per unit"),
                            ("Sludge blanket level detectors", n, "one per unit")]

        elif t in ("actiflo_carb", "actiflo"):
            area = qh / b.actiflo_rise_m_h
            n = 2
            vol = qh * b.actiflo_detention_min / 60.0
            add("B", "Ballasted clarifier: settling area", area, "m²", f"{L}; {b.actiflo_rise_m_h:g} m/h rise at design flow")
            rect("Ballasted clarifier trains (coagulation, maturation, settling)", n, vol / n / b.actiflo_swd_m,
                 b.actiflo_swd_m, L, "trains", extra=f"{b.actiflo_detention_min:g} min total detention")
            motor("Coagulation and maturation mixers", n * 2, 0,
                  150.0 ** 2 * 1.0e-3 * (vol / n / 3.0) / 1000.0, L, detail="two per train; G about 150 s⁻¹")
            motor("Microsand recirculation pumps", n, n, _pump_kw(qh * 0.05 / n, 25.0, b.pump_efficiency), L,
                  detail="5% of design flow at 25 m, per train")
            add("C", "Hydrocyclones", n * 2, "No.", f"{L}; duty and standby per train")
            add("C", "Lamella settling modules", area, "m²", f"{L}; plan area")
            add("C", "Scraper drives and mechanisms", n, "No.", f"{L}; one per train")
            motor("Scraper drives", n, 0, 0.75 / b.motor_margin, L, vsd=False)
            if t == "actiflo_carb":
                add("C", "Powdered activated carbon silo and dosing system", 1, "No.", L)
            add("C", "Microsand, first fill", round(vol * 0.005, 1), "t", f"{L}; about 5 kg per m³ of tank volume")
            n_valves += n * 3
            instruments.append(("Clarified water turbidity meters", n, "one per train"))

        elif t == "chemical_softening":
            area = qh / b.softening_rise_m_h
            geo = _circular(area, cb)
            shape = f"{geo['n']} circular units, {geo['diameter']:.1f} m diameter, {cb.clarifier_swd_m} m water depth"
            add("B", "Softening clarifiers (solids contact): surface area", area, "m²",
                f"{L}; {b.softening_rise_m_h:g} m/h rise at design flow. {shape}")
            civil("Softening clarifiers", geo, L, slab_key="floor_conc", shape=shape)
            add("C", "Solids-contact clarifier mechanisms (turbine and scraper)", geo["n"], "No.", f"{L}; {geo['diameter']:.1f} m diameter each")
            motor("Clarifier turbine drives", geo["n"], 0, 4.0 / b.motor_margin, L)
            motor("Clarifier scraper drives", geo["n"], 0, 0.75 / b.motor_margin, L, vsd=False)
            add("C", "Lime silo, slaker and slurry system", 1, "No.", L)
            add("C", "Carbon dioxide storage and recarbonation system", 1, "No.", f"{L}; pH correction after softening")
            v_recarb = qh * 15.0 / 60.0
            rect("Recarbonation basin", 2, v_recarb / 2.0 / 4.0, 4.0, L, "basins", extra="15 min at design flow")
            motor("Softening sludge pumps", 1, 1, _pump_kw(max(qh * 0.02, 5.0), 15.0, b.pump_efficiency), L)
            n_valves += geo["n"] * 2
            instruments += [("pH analysers", 3, "softening, recarbonation, softened water"),
                            ("Hardness or conductivity analyser", 1, "softened water")]

        elif t == "rapid_gravity_filtration":
            area_req = qh / b.rgf_rate_m_h
            n = _n_with_one_out(area_req, b.rgf_max_cell_m2, b.rgf_min_filters)
            cell = area_req / (n - 1)
            add("B", "Rapid gravity filters: filtering area installed", n * cell, "m²",
                f"{L}; {n} filters of {cell:.0f} m²; {b.rgf_rate_m_h:g} m/h with one out of service")
            rect("Rapid gravity filter boxes", n, cell, b.rgf_box_depth_m - cb.freeboard_m, L, "filters", lw=2.0)
            if b.rgf_gallery_area_factor > 0:
                rect("Filter pipe gallery and channels", 1, b.rgf_gallery_area_factor * n * cell, b.rgf_box_depth_m - cb.freeboard_m, L,
                     "structure", lw=8.0, extra=f"pipe gallery, inlet, outlet and wash water channels at {b.rgf_gallery_area_factor:g} × the bed area")
            add("C", "Filter underdrain floor (nozzles or blocks)", n * cell, "m²", L)
            add("C", "Filter media: anthracite, first fill", n * cell * b.rgf_anthracite_m, "m³", f"{L}; {b.rgf_anthracite_m:g} m deep")
            add("C", "Filter media: sand, first fill", n * cell * b.rgf_sand_m, "m³", f"{L}; {b.rgf_sand_m:g} m deep")
            add("C", "Actuated filter valves", n * 6, "No.",
                f"{L}; six per filter: inlet, outlet, backwash, washwater outlet, air, filter-to-waste")
            n_valves += n * 6
            q_bw = cell * b.rgf_backwash_rate_m_h
            motor("Backwash pumps", 1, 1, _pump_kw(q_bw, b.rgf_backwash_head_m, b.pump_efficiency), L,
                  detail=f"{q_bw:,.0f} m³/h at {b.rgf_backwash_head_m:g} m", absorbed_avg=0.0)
            air = cell * b.rgf_air_scour_m_h
            motor("Air scour blowers", 1, 1, adiabatic_blower_kw(air, b.rgf_air_scour_kpa, b.blower_efficiency), L,
                  vsd=False, detail=f"{air:,.0f} Nm³/h at {b.rgf_air_scour_kpa:g} kPa", absorbed_avg=0.0)
            v_wash = cell * b.rgf_wash_volume_m3_per_m2()
            rect("Backwash water tank", 1, 2.0 * v_wash / 4.0, 4.0, L, "tank", extra="two washes")
            rect("Washwater recovery tank", 1, 2.0 * v_wash / 4.0, 4.0, L, "tank", extra="two washes")
            motor("Washwater return pumps", 1, 1, _pump_kw(max(v_wash / 4.0, 5.0), 10.0, b.pump_efficiency), L,
                  detail="one wash returned over 4 h at 10 m", absorbed_avg=0.0)
            washes_per_day = n * 24.0 / b.rgf_run_hours
            washwater_m3_d += washes_per_day * v_wash
            instruments += [("Filtered water turbidity meters", n, "one per filter"),
                            ("Filter level transmitters", n, "one per filter"),
                            ("Filter high level switches", n, "one per filter"),
                            ("Filter headloss transmitters", n, "one per filter"),
                            ("Filter outlet flow meters", n, "one per filter"),
                            ("Backwash flow meter", 1, "backwash main"),
                            ("Combined filtered water turbidity meter", 1, "common outlet"),
                            ("Filter inlet channel level instruments", 3, "one transmitter and high and low switches"),
                            ("Air scour flow and pressure instruments", 4, "common air main flow, blower inlet and discharge pressure"),
                            ("Backwash tank level instruments", 3, "one transmitter and high and low switches")]
            add("D", "Filter control panels", math.ceil(n / 2.0), "No.", f"{L}; one for each pair of filters")
            add("D", "Wash sequence control panel", 1, "No.", f"{L}; backwash and air scour sequencing")

        elif t == "slow_sand_filtration":
            area_req = qh / b.ssf_rate_m_h
            n = max(2, int(math.ceil(area_req / 2000.0)) + 1)
            cell = area_req / (n - 1)
            add("B", "Slow sand filters: filtering area installed", n * cell, "m²",
                f"{L}; {n} beds of {cell:,.0f} m²; {b.ssf_rate_m_h:g} m/h with one out of service")
            rect("Slow sand filter beds", n, cell, b.ssf_box_depth_m - cb.freeboard_m, L, "beds", lw=2.0)
            add("C", "Filter sand, first fill", n * cell * b.ssf_sand_m, "m³", f"{L}; {b.ssf_sand_m:g} m deep")
            add("C", "Underdrain system and support gravel", n * cell, "m²", L)
            n_valves += n * 3
            instruments.append(("Filtered water turbidity meters", n, "one per bed"))

        elif t == "greensand_filtration":
            area_req = qh / b.greensand_rate_m_h
            each = math.pi * b.greensand_max_vessel_dia_m ** 2 / 4.0
            n = max(2, int(math.ceil(area_req / each)) + 1)
            add("C", f"Greensand pressure filter vessels, {b.greensand_max_vessel_dia_m:g} m diameter", n, "No.",
                f"{L}; {b.greensand_rate_m_h:g} m/h with one out of service; {area_req:,.0f} m² required")
            add("C", "Greensand media, first fill", n * each * b.greensand_bed_m, "m³", f"{L}; {b.greensand_bed_m:g} m bed")
            add("C", "Actuated vessel valves", n * 5, "No.", f"{L}; five per vessel")
            n_valves += n * 5
            motor("Greensand backwash pumps", 1, 1, _pump_kw(each * 30.0, 15.0, b.pump_efficiency), L,
                  detail=f"{each * 30.0:,.0f} m³/h at 15 m", absorbed_avg=0.0)
            washwater_m3_d += n * each * 30.0 * 10.0 / 60.0 * 0.5
            instruments.append(("Differential pressure transmitters", n, "one per vessel"))

        elif t in ("gac", "bac"):
            ebct = b.gac_ebct_min if t == "gac" else b.bac_ebct_min
            name = "GAC contactors" if t == "gac" else "BAC contactors"
            area_req = qh / b.carbon_loading_m_h
            sand = b.bac_support_sand_m if t == "bac" else 0.0
            # Small plants use steel pressure vessels; larger plants use open concrete cells of up to
            # carbon_max_cell_m2, the size of cell built at large plants (six cells of 80 to 110 m² at 90 to 120 ML/d).
            kind = str(inputs.get("carbon_contactor_type") or b.carbon_contactor_type).lower()
            vessels = kind == "pressure" or (kind != "concrete" and q_des <= b.carbon_pressure_max_flow_ml_d)
            dia = 0.0
            if vessels:
                # the largest standard diameter, up to the maximum, that still leaves two vessels in service
                dia = b.carbon_vessel_diameters_m[0]
                for d_ in b.carbon_vessel_diameters_m:
                    if d_ <= b.carbon_vessel_max_diameter_m and area_req / (math.pi * d_ ** 2 / 4.0) >= 2.0 - 1e-9:
                        dia = d_
                cell = math.pi * dia ** 2 / 4.0
                n = max(2, int(math.ceil(area_req / cell - 1e-9))) + 1
            else:
                n = _n_with_one_out(area_req, b.carbon_max_cell_m2, 3)
                cell = area_req / (n - 1)
            rate_out = qh / ((n - 1) * cell)
            if b.carbon_ebct_all_in_service:                 # the contact time is met with every contactor running
                depth = ebct / 60.0 * qh / (n * cell)
                how = (f"{ebct:g} min contact with all {n} in service, {depth / rate_out * 60.0:.1f} min with one out; "
                       f"{rate_out:.2g} m/h with one out of service")
            else:
                depth = rate_out * ebct / 60.0
                how = f"{ebct:g} min contact at {rate_out:.2g} m/h with one out of service"
            unit = "pressure vessels" if vessels else "contactors"
            add("B", f"{name}: bed area installed", n * cell, "m²", f"{L}; {n} {unit} of {cell:.0f} m²; {how}")
            if vessels:
                side = (depth + sand) * (1.0 + b.carbon_vessel_expansion) + 0.5
                add("C", f"{name}: steel pressure vessels, {dia:g} m diameter, lined, with nozzle floor", n, "No.",
                    f"{L}; {depth:.2f} m bed" + (f" over {sand:g} m of sand" if sand else "") +
                    f", {side:.1f} m straight side for {b.carbon_vessel_expansion:.0%} bed expansion; pressure vessels are "
                    f"used up to {b.carbon_pressure_max_flow_ml_d:g} ML/d design flow, {b.carbon_vessel_max_diameter_m:g} m diameter at most")
                add("C", f"{name}: vessel face pipework and manifolds", n, "sets", f"{L}; one per vessel")
                plinth = n * (dia + 1.0) * (dia + 1.5)
                p_conc = plinth * b.carbon_vessel_plinth_m
                add("E", f"{name}: vessel plinth slab concrete", p_conc, "m³",
                    f"{plinth:,.0f} m² at {b.carbon_vessel_plinth_m:g} m; no concrete box or gallery")
                add("E", f"{name}: vessel plinth reinforcement", p_conc * cb.reinforcement_kg_per_m3 / 1000.0, "t",
                    f"{cb.reinforcement_kg_per_m3:g} kg/m³")
                conc_total += p_conc
            else:
                rect(f"{name}", n, cell, depth + sand + b.carbon_box_freeboard_m, L, "contactors", lw=2.0,
                     extra=f"{depth:.2f} m bed" + (f" over {sand:g} m of sand" if sand else ""))
                if b.carbon_gallery_area_factor > 0:
                    rect(f"{name}: pipe gallery and channels", 1, b.carbon_gallery_area_factor * n * cell,
                         depth + sand + b.carbon_box_freeboard_m, L, "structure", lw=8.0,
                         extra=f"pipe gallery, inlet, outlet and wash water channels at {b.carbon_gallery_area_factor:g} × the bed area")
            if sand:
                add("C", f"{name}: sand support layer, first fill", n * cell * sand, "m³", f"{L}; {sand:g} m under the carbon")
            vol = n * cell * depth
            add("C", f"{name}: granular activated carbon, first fill", vol, "m³",
                f"{L}; {vol * b.carbon_bulk_density_kg_m3 / 1000.0:,.0f} t at {b.carbon_bulk_density_kg_m3:g} kg/m³")
            if not vessels:
                add("C", f"{name}: underdrain floor", n * cell, "m²", L)
            add("C", f"{name}: actuated valves", n * 5, "No.", f"{L}; five per {'vessel' if vessels else 'contactor'}")
            n_valves += n * 5
            if vessels or "rapid_gravity_filtration" not in techs:
                q_bw, h_bw = cell * 25.0, (15.0 if vessels else 10.0)
                motor(f"{name}: backwash pumps", 1, 1, _pump_kw(q_bw, h_bw, b.pump_efficiency), L,
                      detail=f"{q_bw:,.0f} m³/h at {h_bw:g} m", absorbed_avg=0.0)
            else:
                boq.process_assumptions.append(f"{L}: backwashed from the rapid gravity filter backwash system.")
            if vessels:
                instruments.append((f"{name}: differential pressure transmitters", n, "one per vessel"))
            else:
                instruments.append((f"{name}: level and headloss transmitters", 2 * n, "two per contactor"))

        elif t == "mf_uf":
            area_req = q_des * 1.0e6 / 24.0 / b.uf_flux_lmh / b.uf_recovery
            n = max(3, int(math.ceil(area_req / b.uf_max_train_m2)) + 1)
            per_train = area_req / (n - 1)
            add("C", "MF/UF membrane area installed", n * per_train, "m²",
                f"{L}; {n} trains of {per_train:,.0f} m²; {b.uf_flux_lmh:g} L/m²·h at {b.uf_recovery:.0%} recovery with one train out of service")
            add("C", "MF/UF membrane trains (racks, headers, valves)", n, "No.", L)
            feed = qh / b.uf_recovery
            motor("MF/UF feed pumps", n - 1, 1, _pump_kw(feed / (n - 1), b.uf_feed_head_m, b.pump_efficiency), L,
                  detail=f"{feed / (n - 1):,.0f} m³/h each at {b.uf_feed_head_m:g} m",
                  absorbed_avg=_pump_kw(qh_avg / b.uf_recovery, b.uf_feed_head_m, b.pump_efficiency))
            add("C", "Automatic pre-strainers", 2, "No.", f"{L}; 1 duty + 1 standby")
            motor("MF/UF backwash pumps", 1, 1, _pump_kw(per_train * 0.2, 20.0, b.pump_efficiency), L,
                  detail="200 L/m²·h on one train at 20 m", absorbed_avg=0.0)
            motor("MF/UF air scour blowers or compressors", 1, 1, 15.0 / b.motor_margin, L, vsd=False, absorbed_avg=0.0)
            add("C", "Clean-in-place system (tanks, pump, heater)", 1, "No.", L)
            motor("Clean-in-place pump", 1, 0, 11.0 / b.motor_margin, L, vsd=False, absorbed_avg=0.0)
            n_valves += n * 8
            washwater_m3_d += q_avg * 1000.0 * (1.0 / b.uf_recovery - 1.0)
            if _uf_note and "down from" in _uf_note:
                boq.warnings.append(f"{L}: {_uf_note}. Clarification ahead of the membranes would restore it.")
            instruments += [("Transmembrane pressure transmitters", 2 * n, "two per train"),
                            ("Filtrate turbidity meters", n, "one per train"),
                            ("Train flow meters", n, "one per train"),
                            ("Membrane integrity test sets", n, "one per train")]

        elif t in ("nf", "ro"):
            flux = b.nf_flux_lmh if t == "nf" else b.ro_flux_lmh
            rec = b.nf_recovery if t == "nf" else b.ro_recovery
            tds = float(sw.get("tds_mg_l", 0) or 0)
            bar = b.nf_feed_bar if t == "nf" else ro_feed_bar(tds, rec)
            nm = "NF" if t == "nf" else "RO"
            area_req = q_des * 1.0e6 / 24.0 / flux
            elements = int(math.ceil(area_req / b.element_area_m2))
            vessels = int(math.ceil(elements / b.elements_per_vessel))
            n = max(2, int(math.ceil(vessels / b.max_vessels_per_train)))
            vessels = int(math.ceil(vessels / n)) * n
            elements = vessels * b.elements_per_vessel
            add("C", f"{nm} membrane elements, 8-inch spiral wound", elements, "No.",
                f"{L}; {elements * b.element_area_m2:,.0f} m² at {flux:g} L/m²·h permeate flux")
            n_duty, per_train = n, vessels // n
            sb = max(0, int(b.membrane_standby_trains))
            n = n_duty + sb
            vessels, elements = per_train * n, per_train * n * b.elements_per_vessel
            boq.items[-1].quantity = float(elements)
            stages = ro_stages(rec, per_train, b)
            staging = ("single stage" if len(stages) == 1 else
                       f"{len(stages)} stages, {':'.join(str(s) for s in stages)} vessels")
            if sb:
                boq.items[-1].basis += f"; includes {sb} standby train{'s' if sb > 1 else ''}"
            add("C", f"{nm} pressure vessels, {b.elements_per_vessel}-element", vessels, "No.",
                f"{L}; {per_train} per train in {staging}")
            add("C", f"{nm} trains (skids, headers, valves, instruments)", n, "No.",
                f"{L}; {n_duty} duty" + (f" + {sb} standby" if sb else ", no standby train") + f"; each {staging}")
            feed = qh / rec
            p_avg = _pump_kw(qh_avg / rec, bar * 10.2, b.pump_efficiency)
            erd = b.ro_energy_recovery and t == "ro" and len(stages) > 1
            if erd:
                # concentrate leaves at feed pressure less the loss through the stages; a turbocharger passes part of
                # that energy to the feed of the last stage. The feed pump motors are not reduced: the plant must
                # run with a turbocharger bypassed.
                conc_bar = max(0.0, bar - b.ro_stage_loss_bar * len(stages))
                rec_kw = (qh_avg / rec - qh_avg) * conc_bar * 100.0 / 3600.0 * b.ro_energy_recovery_efficiency
                rec_kw = min(rec_kw, 0.5 * p_avg)
                p_avg -= rec_kw
            motor(f"{nm} high-pressure feed pumps", n_duty, max(1, sb), _pump_kw(feed / n_duty, bar * 10.2, b.pump_efficiency), L,
                  detail=f"{feed / n_duty:,.0f} m³/h each at {bar:.0f} bar; {rec:.0%} recovery",
                  absorbed_avg=p_avg)
            if erd:
                add("C", f"{nm} energy recovery turbochargers, concentrate to last-stage feed", n, "No.",
                    f"{L}; one per train; concentrate at about {conc_bar:.0f} bar, {b.ro_energy_recovery_efficiency:.0%} of its "
                    f"energy returned: {rec_kw:,.0f} kW at average flow, taken off the feed pump running load")
            add("C", f"{nm} cartridge filter housings, 5 micron", n + 1, "No.", f"{L}; one per train plus one standby")
            add("C", f"{nm} clean-in-place system (tank, pump, heater)", 1, "No.", L)
            motor(f"{nm} clean-in-place pump", 1, 0, 15.0 / b.motor_margin, L, vsd=False, absorbed_avg=0.0)
            add("C", f"{nm} permeate flush tank", 1, "No.", L)
            n_valves += n * 6
            brine_m3_d += q_avg * 1000.0 * (1.0 / rec - 1.0)
            instruments += [(f"{nm} conductivity analysers", 2 * n + 1, "feed and permeate per train, combined permeate"),
                            (f"{nm} pressure transmitters", 4 * n, "four per train"),
                            (f"{nm} flow meters", 2 * n, "permeate and concentrate per train"),
                            (f"{nm} pH and ORP analysers", 2, "feed")]
            if t == "ro" and tds > 10000:
                boq.warnings.append(
                    f"{L}: source TDS is {tds:,.0f} mg/L. The {rec:.0%} recovery basis is for brackish water; "
                    "seawater plants run near 45% and the feed pressure shown is not valid. Set the recovery in the basis.")
            if t == "ro" and tds < 1000:
                boq.warnings.append(f"{L}: source TDS is {tds:g} mg/L; feed pressure taken as the {bar:.0f} bar minimum.")

        elif t == "ozonation":
            kg_h = ozone_dose * qh / 1000.0
            add("C", "Ozone generators", 2, "No.",
                f"{L}; 1 duty + 1 standby, {kg_h:.1f} kg O₃/h each at design flow; {ozone_dose_basis}")
            _air = b.ozone_oxygen_source == "air"
            gen_kwh = b.ozone_kwh_per_kg_air if _air else b.ozone_kwh_per_kg
            motors.append(MotorGroup("Ozone generator power supply units", 1, 1, std_motor(kg_h * gen_kwh),
                                     ozone_dose * qh_avg / 1000.0 * gen_kwh, True, "power supply unit, not a motor"))
            add("C", f"Ozone generator power supply units: {std_motor(kg_h * gen_kwh):g} kW each", 2, "No.",
                f"{L}; 1 duty + 1 standby; {gen_kwh:g} kWh per kg ozone on {'dried air' if _air else 'oxygen'}")
            o2_kg_h = kg_h / b.ozone_in_oxygen_wt
            if _air:
                air_kg_h = kg_h / b.ozone_in_air_wt
                add("C", "Feed air preparation: compressors, coolers and desiccant dryers", 2, "No.",
                    f"{L}; 1 duty + 1 standby sets, {air_kg_h:,.0f} kg of air per hour each at design flow, "
                    f"ozone at {b.ozone_in_air_wt:.1%} by weight; dew point −60°C or lower")
                motor("Ozone feed air compressors", 1, 1, kg_h * b.air_prep_kwh_per_kg_o3, L, vsd=False,
                      detail=f"{b.air_prep_kwh_per_kg_o3:g} kWh per kg of ozone, drying included",
                      absorbed_avg=ozone_dose * qh_avg / 1000.0 * b.air_prep_kwh_per_kg_o3)
                add("C", "Air receiver", 1, "No.", f"{L}; between the air preparation sets and the ozone generators")
                instruments += [("Feed air dew point monitors", 2, "one per air preparation set")]
            elif b.ozone_oxygen_source == "psa":
                add("C", "On-site oxygen generators, pressure swing adsorption (PSA)", 2, "No.",
                    f"{L}; 1 duty + 1 standby, {o2_kg_h:,.0f} kg O₂/h each at design flow, {b.psa_oxygen_purity:.0%} purity")
                motor("PSA feed air compressors", 1, 1, o2_kg_h * b.psa_kwh_per_kg_o2, L, vsd=False,
                      detail=f"{b.psa_kwh_per_kg_o2:g} kWh per kg of oxygen, air drying included",
                      absorbed_avg=ozone_dose * qh_avg / 1000.0 / b.ozone_in_oxygen_wt * b.psa_kwh_per_kg_o2)
                add("C", "Oxygen buffer receiver", 1, "No.", f"{L}; between the PSA units and the ozone generators")
                instruments += [("Oxygen purity analysers", 2, "one per PSA unit")]
            else:
                add("C", "Liquid oxygen (LOX) storage and vaporiser", 1, "No.",
                    f"{L}; {o2_kg_h * 24.0:,.0f} kg O₂/d at design flow")
            add("C", "Ozone diffusers or side-stream injection system", 1, "No.", L)
            add("C", "Ozone off-gas destruct units", 2, "No.", f"{L}; 1 duty + 1 standby")
            motor("Generator cooling water pumps", 1, 1, 4.0 / b.motor_margin, L, vsd=False)
            v = qh * b.ozone_contact_min / 60.0
            _g = rect("Ozone contact tank (covered, baffled)", 2, v / 2.0 / b.ozone_swd_m, b.ozone_swd_m, L, "cells",
                      extra=f"{b.ozone_contact_min:g} min at design flow; roof slab not included")
            baffles("Ozone contact tank (covered, baffled)", _g)
            instruments += [("Dissolved ozone analysers", 3, "contactor profile"),
                            ("Ozone gas concentration analysers", 2, "generator outlet and off-gas"),
                            ("Ambient ozone and oxygen monitors", 4, "ozone room and contactor gallery")]

        elif t in ("uv_disinfection", "aop"):
            kwh = b.uv_kwh_per_ml if t == "uv_disinfection" else b.aop_kwh_per_ml
            nm = "UV disinfection" if t == "uv_disinfection" else "UV advanced oxidation"
            kw_total = kwh * q_des / 24.0
            n_duty = 1 if q_des <= 20 else 2 if q_des <= 80 else 3
            each = std_motor(kw_total / n_duty)
            add("C", f"{nm} reactors, closed vessel", n_duty + 1, "No.",
                f"{L}; {n_duty} duty + 1 standby, {each:g} kW lamp power each; {kwh:g} kWh/ML at design flow")
            motors.append(MotorGroup(f"{nm} reactor power", n_duty, 1, each, kwh * q_avg / 24.0, True, "lamp ballasts, not motors"))
            n_valves += (n_duty + 1) * 2
            instruments += [(f"{nm}: UV intensity sensors", n_duty + 1, "one per reactor"),
                            (f"{nm}: UV transmittance analyser", 1, "reactor inlet"),
                            (f"{nm}: reactor flow meters", n_duty + 1, "one per reactor")]
            if t == "aop":
                instruments.append(("Hydrogen peroxide residual analyser", 1, "reactor outlet"))

        elif t in ("chlorination", "chloramination"):
            if not any(i.description.startswith("Chlorine contact tank") for i in boq.items):
                v = qh * b.chlorine_contact_min / 60.0 / b.chlorine_baffle_factor
                _g = rect("Chlorine contact tank (baffled)", 2, v / 2.0 / b.chlorine_swd_m, b.chlorine_swd_m, L, "cells",
                          extra=f"{b.chlorine_contact_min:g} min effective contact, baffle factor {b.chlorine_baffle_factor:g}")
                baffles("Chlorine contact tank (baffled)", _g)
                instruments += [("Chlorine residual analysers", 3, "dose control, contact tank outlet, plant outlet"),
                                ("Treated water pH analyser", 1, "plant outlet"),
                                ("Treated water turbidity meter", 1, "plant outlet"),
                                ("Treated water flow meter", 1, "plant outlet")]
            if t == "chloramination":
                instruments.append(("Total chlorine and free ammonia analyser", 1, "chloramination control"))

        elif t == "sludge_thickening":
            pass                                           # sized after the loop, when solids are known

        elif t == "brine_management":
            pass                                           # listed after the loop, when the brine flow is known

        # pre_filter_chlorination, kmno4_pre_oxidation and polydadmac are chemical systems only

    q_des, qh, qh_avg, q_avg = q_des_product, qh_product, qh_avg_product, q_avg_product
    q_feed_avg = q_avg * factors["__raw__"]

    # ── chemical storage and dosing systems ────────────────────────────────
    for key, c in chems.items():
        daily = float(c.get("daily_m3_commercial", 0) or 0)
        store = daily * b.chemical_storage_days
        nm = c.get("label", key)
        conc = c.get("concentration_pct", 100)
        if store >= 2.0:
            add("C", f"{nm}: bulk storage tanks", 2, "No.",
                f"{store / 2.0:,.1f} m³ each; {b.chemical_storage_days:g} days at {daily:.2f} m³/d of {conc:g}% product")
        else:
            add("C", f"{nm}: storage and make-up system", 1, "No.", "dry or low-volume chemical; size from the supplier's package")
        motor(f"{nm}: dosing pumps", 1, 1, b.dosing_pump_kw / b.motor_margin, "Chemical systems",
              detail=f"dose {c.get('dose_mg_L', 0):g} mg/L")
        instruments.append((f"{nm}: tank level and dose flow", 3, "two tank levels, one dose flow meter"))
    if any(t in techs for t in ("aop",)) and "h2o2" not in chems:
        boq.warnings.append("Advanced oxidation is selected but no hydrogen peroxide system was found in the chemical list.")

    # ── residuals ──────────────────────────────────────────────────────────
    from .solids import SolidsBasis, coagulation_solids_mg_l
    solids_mg_l, _solids_parts = coagulation_solids_mg_l(sw, chems, SolidsBasis.from_dw_basis(b))
    soft_mg_l = 0.0
    if "lime" in chems:
        soft_mg_l += b.lime_sludge_factor * float(chems["lime"].get("dose_mg_L", 0) or 0)
    if "soda_ash" in chems:
        soft_mg_l += b.soda_sludge_factor * float(chems["soda_ash"].get("dose_mg_L", 0) or 0)
    produces_sludge = any(t in techs for t in ("coagulation_flocculation", "daf", "sedimentation", "actiflo_carb",
                                              "densadeg", "actiflo", "daff",
                                              "rapid_gravity_filtration", "chemical_softening"))
    solids_kg_d = (solids_mg_l + soft_mg_l) * q_feed_avg if produces_sludge else 0.0   # mg/L × ML/d = kg/d
    cake_ds = b.softening_cake_ds_pct if soft_mg_l > solids_mg_l else b.cake_ds_pct

    # The residuals system selected to match the main process (engine/residuals_balance.py), at design flow.
    rb = None
    if "sludge_thickening" in techs and soft_mg_l <= 0:
        try:
            from .residuals_balance import residuals_from_analysis, ResidualsBasis
            rb = residuals_from_analysis(inputs, results, ResidualsBasis(cake_solids_pct=cake_ds))
        except Exception:                                    # fall back to the solids loading rule below
            rb = None
    if rb:
        L = label("sludge_thickening")
        need, system, rcase = rb["requirement"], rb["system"], rb["case"]
        d = b.residuals_tank_depth_m
        add("A", "Residuals system", None, "", system["description"])
        # wash water train
        v_ww = b.washwater_tank_washes * rcase["wash_volume_kl"]
        rect("Wash water recovery tank", 1, v_ww / d, d, L, unit_word="tank",
             extra=f"{b.washwater_tank_washes:g} washes of {rcase['wash_volume_kl']:,.0f} m³; clarifier sludge does not enter it")
        if need["lamella_feed_kl_d"] > 0:
            q_lam = need["lamella_feed_with_centrate_kl_d"] / 24.0
            a_lam = q_lam / b.washwater_lamella_rate_m_h
            n_lam = _n_with_one_out(a_lam, 50.0, 2)
            add("B", "Wash water lamella: plan area", a_lam, "m²",
                f"{L}; {q_lam:,.0f} m³/h of wash water and centrate at {b.washwater_lamella_rate_m_h:g} m/h on plan area")
            rect("Wash water lamella clarifiers", n_lam, a_lam / (n_lam - 1), d, L, extra="one out of service")
            add("C", "Lamella plate packs", n_lam, "sets", f"{L}; one per lamella clarifier")
            motor("Wash water lamella feed pumps", 1, 1, _pump_kw(q_lam, 8.0, b.pump_efficiency), L, detail=f"{q_lam:,.0f} m³/h at 8 m")
            motor("Lamella sludge pumps", 1, 1, _pump_kw(max(q_lam * 0.05, 2.0), 10.0, b.pump_efficiency), L,
                  detail="lamella sludge to the gravity thickener")
        else:
            motor("Wash water transfer pumps", 1, 1, _pump_kw(need["wash_water_kl_d"] / 24.0, 8.0, b.pump_efficiency), L,
                  detail="wash water to the gravity thickener")
        # gravity thickener: the larger of the rise rate and the solids loading
        if system["thickener"] and need["thickener_feed_kl_d"] > 0:
            a_hyd = need["thickener_area_m2"]
            a_sol = need["thickener_feed_dry_solids_kg_d"] / b.thickener_solids_loading_kg_m2_d
            area = max(a_hyd, a_sol)
            geo = _circular(area, cb)
            shape = f"{geo['n']} circular units, {geo['diameter']:.1f} m diameter, {cb.clarifier_swd_m} m water depth"
            feeds = ("lamella sludge" if need["lamella_feed_kl_d"] > 0 else "wash water") + (
                "" if system["clarifier_sludge_direct"] or need["clarifier_sludge_kl_d"] <= 0 else " and clarifier sludge")
            add("B", "Gravity thickeners: surface area", area, "m²",
                f"{L}; fed with {feeds}: {need['thickener_feed_kl_d']:,.0f} m³/d and {need['thickener_feed_dry_solids_kg_d']:,.0f} kg/d at design flow. "
                f"Rise rate needs {a_hyd:,.1f} m², {b.thickener_solids_loading_kg_m2_d:g} kg/m²·d needs {a_sol:,.1f} m²; the larger governs. {shape}")
            civil("Gravity thickeners", geo, L, slab_key="floor_conc", shape=shape)
            add("C", "Thickener rake mechanisms", geo["n"], "No.", f"{L}; {geo['diameter']:.1f} m diameter each")
            motor("Thickener rake drives", geo["n"], 0, 0.75 / b.motor_margin, L, vsd=False)
            motor("Thickened sludge pumps", 1, 1, 4.0 / b.motor_margin, L, detail="thickened sludge to the sludge tank")
            instruments += [("Thickener sludge blanket detectors", geo["n"], "one per thickener")]
        if system["clarifier_sludge_direct"]:
            add("B", "Clarifier sludge straight to the sludge tank", need["sludge_direct_kl_d"], "m³/d",
                f"{L}; drawn off at {need['clarifier_sludge_pct']:g}% solids, not thickened")
        # sludge tank and dewatering
        v_st = need["sludge_tank_feed_kl_d"] * b.sludge_tank_hours / 24.0
        rect("Sludge tank", 1, max(v_st, 1.0) / d, d, L, unit_word="tank",
             extra=f"{b.sludge_tank_hours:g} h of {need['sludge_tank_feed_kl_d']:,.0f} m³/d at {need['sludge_tank_feed_pct'] or 0:.1f}% solids")
        motor("Sludge tank mixers", 1, 0, 2.2 / b.motor_margin, L, vsd=False)
        if need["cake_wet_t_d"] is not None:
            cap = need["cake_dry_solids_kg_d"] / b.dewatering_hours_per_day
            q_c = need["sludge_tank_feed_kl_d"] / b.dewatering_hours_per_day
            add("C", "Centrifuges", 2, "No.",
                f"{L}; 1 duty + 1 standby, {q_c:,.1f} m³/h and {cap:,.0f} kg dry solids/h each, running {b.dewatering_hours_per_day:g} h/d")
            motor("Centrifuge drives", 1, 1, max(7.5, cap * 0.08), L,
                  detail="about 80 kWh per tonne dry solids", absorbed_avg=need["cake_dry_solids_kg_d"] / pf * 0.08 / 24.0)
            motor("Centrifuge feed pumps", 1, 1, 4.0 / b.motor_margin, L)
            add("C", "Polymer make-up and dosing system", 1, "No.", L)
            add("C", "Cake conveyor and storage bin or hardstand", 1, "No.",
                f"{L}; {need['cake_wet_t_d']:,.1f} wet t/d at {cake_ds:g}% dry solids at design flow")
            motor("Centrate return pumps", 1, 1, _pump_kw(max(need["centrate_kl_d"] / b.dewatering_hours_per_day, 2.0), 8.0, b.pump_efficiency), L,
                  detail=f"centrate to the {system['centrate_to']}")
            instruments += [("Sludge flow and density meters", 2, "centrifuge feed")]
        # one supernatant return
        q_ret = need["return_kl_d"] / 24.0
        v_rt = q_ret * b.return_tank_minutes / 60.0
        rect("Supernatant return tank", 1, max(v_rt, 1.0) / d, d, L, unit_word="tank",
             extra=f"{b.return_tank_minutes:g} min of the one return stream ({' and '.join(system['return_streams'])})")
        cap_txt = (f"capped at {system['return_cap_share']:.0%} of raw water ({need['return_cap_kl_d'] / 24.0:,.0f} m³/h)"
                   if system["return_cap_share"] is not None else "not capped")
        add("B", "Supernatant return to the head of the plant", q_ret, "m³/h",
            f"{L}; {need['return_share_of_flow']:.1%} of raw water at design flow, {cap_txt}")
        motor("Supernatant return pumps", 1, 1, _pump_kw(q_ret, 15.0, b.pump_efficiency), L, detail=f"{q_ret:,.0f} m³/h at 15 m")
        instruments += [("Supernatant return flow meter and turbidity", 2, "return main"),
                        ("Residuals tank levels", 3, "wash water, sludge and return tanks")]
        if system.get("reservoir_return"):
            # off specification, the whole return goes to the reservoir: the pumps are sized for all of it
            add("B", "Supernatant return to the raw water reservoir", q_ret, "m³/h",
                f"{L}; the whole return when it is off specification; {need['return_to_reservoir_kl_d'] / 24.0:,.0f} m³/h "
                "of it above the inlet cap in normal conditions")
            motor("Reservoir return pumps", 1, 1, _pump_kw(q_ret, b.reservoir_return_head_m, b.pump_efficiency), L,
                  detail=f"{q_ret:,.0f} m³/h at {b.reservoir_return_head_m:g} m assumed; the main to the reservoir is not measured")
            instruments += [("Reservoir return flow meter", 1, "reservoir return main"),
                            ("Supernatant quality diversion valve, actuated", 1, "inlet or reservoir, on turbidity")]
        if need["return_over_cap"] and not system.get("reservoir_return"):
            boq.warnings.append(f"{L}: the supernatant return is {need['return_share_of_flow']:.1%} of raw water, above the "
                                f"{system['return_cap_share']:.0%} cap. The wash water has to come down, or not all of it can be returned.")
    elif "sludge_thickening" in techs:
        L = label("sludge_thickening")
        if solids_kg_d > 0:
            area = solids_kg_d * pf / b.thickener_solids_loading_kg_m2_d
            geo = _circular(area, cb)
            shape = f"{geo['n']} circular units, {geo['diameter']:.1f} m diameter, {cb.clarifier_swd_m} m water depth"
            add("B", "Gravity thickeners: surface area", area, "m²",
                f"{L}; {b.thickener_solids_loading_kg_m2_d:g} kg/m²·d on {solids_kg_d * pf:,.0f} kg/d at design flow. {shape}")
            civil("Gravity thickeners", geo, L, slab_key="floor_conc", shape=shape)
            add("C", "Thickener rake mechanisms", geo["n"], "No.", f"{L}; {geo['diameter']:.1f} m diameter each")
            motor("Thickener rake drives", geo["n"], 0, 0.75 / b.motor_margin, L, vsd=False)
            cap = solids_kg_d * pf / b.dewatering_hours_per_day
            add("C", "Dewatering units (centrifuge or belt press)", 2, "No.",
                f"{L}; 1 duty + 1 standby, {cap:,.0f} kg dry solids/h each, running {b.dewatering_hours_per_day:g} h/d")
            motor("Dewatering unit drives", 1, 1, max(7.5, cap * 0.08), L,
                  detail="about 80 kWh per tonne dry solids", absorbed_avg=solids_kg_d * 0.08 / 24.0)
            motor("Thickened sludge feed pumps", 1, 1, 4.0 / b.motor_margin, L)
            add("C", "Polymer make-up and dosing system", 1, "No.", L)
            add("C", "Cake conveyor and storage bin or hardstand", 1, "No.",
                f"{L}; {solids_kg_d / (cake_ds / 100.0) / 1000.0:,.1f} wet t/d at {cake_ds:g}% dry solids")
            instruments += [("Thickener sludge blanket detectors", geo["n"], "one per thickener"),
                            ("Sludge flow and density meters", 2, "dewatering feed")]
        else:
            boq.warnings.append(f"{L}: no sludge-producing process is selected, so no thickening or dewatering is sized.")

    if "brine_management" in techs:
        L = label("brine_management")
        add("B", "Concentrate to brine management", brine_m3_d, "m³/d",
            f"{L}; from NF/RO recovery at average flow. The route (sewer, evaporation, deep well, zero liquid discharge) "
            "decides the scope and is not sized here")

    # ── D. electrical, instrumentation and control ─────────────────────────
    lines = electrical_scope(motors, {"valves": n_valves}, techs, mb)
    for desc, qty, unit, basis_text in lines:
        if desc.startswith(("Field instruments", "PLC")):
            continue
        add("D", desc, qty, unit, basis_text)
    n_inst = 0
    merged: Dict[str, List] = {}
    for name, n, why in instruments:
        if name in merged:
            merged[name][0] += n
        else:
            merged[name] = [n, why]
    for name, (n, why) in merged.items():
        add("D", name, n, "No.", why)
        n_inst += n
    if motors:
        n_vsd = sum(m.n for m in motors if m.vsd)
        n_dol = sum(m.n for m in motors if not m.vsd)
        io = (n_vsd * mb.io_per_vsd + n_dol * mb.io_per_dol + n_inst * mb.io_per_instrument
              + n_valves * mb.io_per_valve) * mb.io_spare
        add("D", "Actuated valves and penstocks (for the control system)", n_valves, "No.", "counted in section C against each unit")
        add("D", "PLC input/output points", math.ceil(io / 10.0) * 10, "No.",
            f"{n_vsd} drives, {n_dol} starters, {n_inst} instruments, {n_valves} actuated valves, with spare")
        add("D", "PLC and SCADA system", 1, "No.", "plant controller with remote I/O; operator workstation")
        duty_kw = sum(m.n_duty * m.rating_kw for m in motors) if hasattr(motors[0], "n_duty") else 0.0
        if duty_kw > 0:
            kvar = math.ceil(duty_kw * PFC_KVAR_PER_KW / 10.0) * 10
            add("D", "Power factor correction", kvar, "kVAr", f"{PFC_KVAR_PER_KW:g} kVAr per kW of duty motor load; confirm against the supply authority's limit")
        add("D", "Uninterruptible power supply for control and instruments", UPS_KVA, "kVA", f"{UPS_MINUTES:g} minutes; control system, instruments and telemetry only")

    if conc_total > 0:
        add("E", "Total structural concrete, all structures", conc_total, "m³", "sum of the wall, slab and floor lines above")

    # ── F. annual operating quantities ──────────────────────────────────────
    en = results.get("energy", {}) or {}
    mwh = (en.get("annual_energy_MWh", {}) or {})
    spec = (en.get("specific_energy_kWh_ML", {}) or {})
    add("F", "Electricity, process model (typical)", mwh.get("typical", 0), "MWh/yr",
        f"{spec.get('typical', 0):g} kWh/ML; range {mwh.get('low', 0):g} to {mwh.get('high', 0):g} MWh/yr")
    running = sum(m.absorbed_avg_kw for m in motors)
    if running > 0:
        add("F", "Electricity, from the equipment list at average flow", running * 8.76, "MWh/yr",
            f"{running:,.0f} kW running load in section D × 8,760 h; excludes raw and treated water pumping. "
            "A cross-check on the line above")
    for key, c in chems.items():
        add("F", c.get("label", key), float(c.get("annual_kg_pure", c.get("annual_kg", 0)) or 0) / 1000.0, "t/yr",
            f"as 100% active; {float(c.get('annual_kg_commercial', 0) or 0) / 1000.0:,.1f} t/yr as {c.get('concentration_pct', 100):g}% "
            f"product; {float(c.get('annual_m3_commercial', 0) or 0):,.1f} m³/yr")
    if "ozonation" in techs:
        _oz_f = factors.get("ozonation", 1.0)
        add("F", "Ozone", ozone_dose * q_avg * _oz_f * 365.0 / 1000.0, "t/yr", f"{ozone_dose:.2g} mg/L at average flow" + ("" if _oz_f == 1.0 else f", on {_oz_f:.3g} × product flow ahead of the membranes"))
        if b.ozone_oxygen_source == "air":
            pass                                                    # no purchased gas: the air preparation power is in the running load
        elif b.ozone_oxygen_source == "psa":
            add("F", "Oxygen made on site (PSA)", ozone_dose * q_avg * _oz_f * 365.0 / 1000.0 / b.ozone_in_oxygen_wt, "t/yr",
                f"ozone at {b.ozone_in_oxygen_wt:.0%} by weight in oxygen; not a delivered chemical, its power is in the running load")
        else:
            add("F", "Liquid oxygen (LOX)", ozone_dose * q_avg * _oz_f * 365.0 / 1000.0 / b.ozone_in_oxygen_wt, "t/yr",
                f"ozone at {b.ozone_in_oxygen_wt:.0%} by weight in oxygen")
    if solids_kg_d > 0:
        add("F", "Dry solids in sludge", solids_kg_d * 365.0 / 1000.0, "t/yr",
            f"{solids_mg_l + soft_mg_l:.1f} mg/L of solids at average flow")
        if "sludge_thickening" in techs:
            add("F", "Dewatered cake to disposal", solids_kg_d * 365.0 / 1000.0 / (cake_ds / 100.0), "t/yr",
                f"at {cake_ds:g}% dry solids")
    if washwater_m3_d > 0:
        add("F", "Washwater produced (filters and MF/UF)", washwater_m3_d * 365.0 / 1000.0, "ML/yr",
            f"{washwater_m3_d / (q_avg * 1000.0):.1%} of production; recovered to the head of the plant where a recovery tank is listed")
    if brine_m3_d > 0:
        add("F", "NF/RO concentrate", brine_m3_d * 365.0 / 1000.0, "ML/yr", "at average flow")

    for text in (exclusions if exclusions is not None else EXCLUSIONS):
        add("G", text, None, "", f"not quantified by {product}")
    if exclusions is None:
        for text, pct, of in ADD_ON_ALLOWANCES:
            add("G", "Typical allowance: " + text, pct, "%", f"of {of}; indicative, from water treatment programme benchmarks: replace with project values")
    return boq
