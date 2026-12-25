"""
domains/wastewater/technologies/mbr.py

Membrane Bioreactor (MBR)
==========================
Activated sludge combined with submerged membrane filtration
for secondary clarification. Membrane provides a physical barrier
replacing conventional gravity settling.

Process description
-------------------
Wastewater feeds the biological reactor (pre-anoxic + aerobic zones).
The membrane cassettes are submerged directly in the mixed liquor.
Permeate is drawn through the membrane under slight vacuum (TMP 10–40 kPa).
Scour aeration below the membranes controls fouling and keeps the surface clear.
WAS is wasted from the reactor to maintain SRT and MLSS.

Design basis
------------
• Net membrane area:  feed_flow (L/h) / net_gross_factor / design_flux (LMH)
• Net/gross factor:   accounts for 10% downtime (backwash, maintenance)
• Scour aeration:     SADm = 0.20–0.40 m³ air/m²membrane/h (Judd 2011)
• Biological O2:      same as CAS with lower yield at long SRT
• Temperature effect: permeate flux de-rated at T < 20°C (viscosity increases)
• TMP threshold:      > 35 kPa signals severe fouling — needs CIP

References
----------
  - Judd (2011) The MBR Book, 2nd ed. — flux, fouling, SAD, design rules
  - WEF MOP 36 (2012) Membrane Bioreactors
  - Metcalf & Eddy (2014) Ch. 9 — Membrane processes
  - NRMMC/EPHC (2008) Australian Guidelines for Water Recycling
"""
from __future__ import annotations
from core.engineering.oxygen import STANDARD_AERATION_EFFICIENCY_KG_O2_KWH
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Type

from domains.wastewater.technologies.base_technology import (
    BaseTechnology, CostItem, TechnologyResult,
)


# ─────────────────────────────────────────────────────────────────────────────
# INPUTS
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class MBRInputs:
    """Design parameters for the MBR process."""

    # ── Membrane design ────────────────────────────────────────────────────
    design_flux_lmh: Optional[float] = None
    # Net design flux at average flow (L/m²/h). None = the municipal default for the
    # membrane configuration (hollow fibre 20, flat sheet 18). Municipal range 15–25.

    peak_flux_ratio: float = 1.4
    # Peak flux as a multiple of the average design flux. Membrane area is checked at
    # the peak flow factor against this flux.

    peak_flux_lmh: Optional[float] = None
    # Explicit peak flux (L/m²/h). None = peak_flux_ratio × design flux.

    membrane_configuration: str = "hollow_fibre"
    # "hollow_fibre" — most common; lower cost per m²
    # "flat_sheet"   — more robust to high-TSS feeds; higher SAD requirement

    include_fine_screening: bool = True
    # 1 mm drum screen required immediately before MBR bioreactor.
    # Critical to prevent rag accumulation on membranes.

    # ── Biological design ──────────────────────────────────────────────────
    srt_days: float = 20.0
    # Total sludge age (days). Municipal MBR 15–30 d.

    mlss_mg_l: Optional[float] = None
    # Bioreactor mixed liquor (mg/L). None = the municipal default for the membrane
    # configuration (hollow fibre 9,000; flat sheet 11,000). Municipal range 8,000–12,000.

    design_temperature_celsius: Optional[float] = None
    # Basin temperature (°C). None = the scenario's influent temperature.

    do_aerobic_mg_l: float = 2.0
    # Aerobic zone dissolved oxygen setpoint (mg/L), used in the nitrification check.

    anoxic_fraction: float = 0.30
    # Fraction of reactor volume as pre-anoxic zone for TN removal.

    # ── Chemistry ─────────────────────────────────────────────────────────
    chemical_p_removal: bool = True
    coagulant: str = "ferric_chloride"

    _field_bounds: dict = field(default_factory=lambda: {
        "design_flux_lmh":          (10, 45),
        "peak_flux_ratio":          (1.0, 2.0),
        "srt_days":                 (5, 40),
        "mlss_mg_l":                (6000, 15000),
        "design_temperature_celsius": (10, 35),
        "anoxic_fraction":          (0.0, 0.50),
    }, repr=False)


# ─────────────────────────────────────────────────────────────────────────────
# TECHNOLOGY CLASS
# ─────────────────────────────────────────────────────────────────────────────

# Municipal design basis by membrane configuration, aligned with the ph2O MBR Designer
# municipal preset: average flux (LMH), bioreactor MLSS (mg/L), scour air (Nm³/m²·h).
MBR_CONFIG_DEFAULTS = {
    "hollow_fibre": {"flux_lmh": 20.0, "mlss_mg_l":  9000.0, "sad_m3_m2_h": 0.30},
    "flat_sheet":   {"flux_lmh": 18.0, "mlss_mg_l": 11000.0, "sad_m3_m2_h": 0.50},
}


class MBRTechnology(BaseTechnology):
    """
    Membrane Bioreactor — screening-level planning model.

    Advantages
    ----------
    - Compact footprint: no secondary clarifier required (~40% less space vs CAS)
    - Excellent effluent quality: TSS < 1 mg/L, BOD < 3 mg/L
    - Pathogen LRV credit: 4-log Cryptosporidium, 2-log virus (hollow-fibre)
    - Enables direct reuse: effluent suitable for MF pre-treatment bypass

    Limitations
    -----------
    - Higher OPEX than CAS: membrane replacement is the dominant cost driver
    - Energy-intensive scour aeration: ~0.4 kWh/m³ for membrane fouling control
    - Fine screening essential: rag accumulation destroys membranes rapidly
    - Flux de-rated at low temperature: higher membrane area required in cold climates
    """

    @property
    def technology_code(self) -> str: return "mbr"

    @property
    def technology_name(self) -> str: return "Membrane Bioreactor (MBR)"

    @property
    def technology_category(self) -> str: return "Biological Treatment"

    @classmethod
    def input_class(cls) -> Type: return MBRInputs

    def calculate(
        self,
        design_flow_mld: float,
        inputs: MBRInputs,
    ) -> TechnologyResult:

        _cfg = MBR_CONFIG_DEFAULTS.get(inputs.membrane_configuration,
                                       MBR_CONFIG_DEFAULTS["hollow_fibre"])
        design_flux = float(inputs.design_flux_lmh) if inputs.design_flux_lmh else _cfg["flux_lmh"]
        mlss        = float(inputs.mlss_mg_l) if inputs.mlss_mg_l else _cfg["mlss_mg_l"]
        peak_flux   = (float(inputs.peak_flux_lmh) if inputs.peak_flux_lmh
                       else design_flux * inputs.peak_flux_ratio)

        r = TechnologyResult(
            technology_name=self.technology_name,
            technology_code=self.technology_code,
            technology_category=self.technology_category,
            description=(
                f"Submerged {inputs.membrane_configuration.replace('_',' ')} MBR replacing "
                "secondary clarification. Compact footprint, high-quality effluent, "
                "pathogen LRV credits."
            ),
        )

        flow_m3_day = design_flow_mld * 1000.0
        flow_lph    = design_flow_mld * 1e6 / 24.0    # L/h

        # ── 1. Influent loads ──────────────────────────────────────────────
        inf = self._load_influent()
        bod_load = flow_m3_day * inf["bod_mg_l"] / 1000.0
        tn_load  = flow_m3_day * inf["tn_mg_l"]  / 1000.0
        tp_load  = flow_m3_day * inf["tp_mg_l"]  / 1000.0

        eff_tn  = self._get_eng("effluent_tn_mg_l",  10.0)
        eff_tp  = self._get_eng("effluent_tp_mg_l",   0.5)
        eff_nh4 = self._get_eng("effluent_nh4_mg_l",  1.0)
        eff_bod = 3.0    # MBR typical (membrane barrier eliminates settleability issues)
        eff_tss = 0.5    # Essentially zero through intact membrane

        tn_removed  = max(0.0, flow_m3_day * (inf["tn_mg_l"] - eff_tn)  / 1000.0)
        tp_removed  = max(0.0, flow_m3_day * (inf["tp_mg_l"] - eff_tp)  / 1000.0)
        bod_removed = max(0.0, flow_m3_day * (inf["bod_mg_l"] - eff_bod) / 1000.0)

        r.notes.add_assumption(
            f"Influent: BOD {inf['bod_mg_l']:.0f}, TN {inf['tn_mg_l']:.0f}, "
            f"TP {inf['tp_mg_l']:.0f} mg/L at Q = {design_flow_mld:.1f} MLD"
        )

        # ── 2. Temperature flux de-rating ─────────────────────────────────
        # Water viscosity increases at lower temperature, reducing flux at the same TMP.
        # De-rating factor (Judd 2011): flux_T = flux_20 × (T/20)^0.5 approximately
        # More precise: kinematic viscosity ratio ν(20)/ν(T)
        import math
        T = (float(inputs.design_temperature_celsius)
             if inputs.design_temperature_celsius is not None
             else self._get_eng("influent_temperature_celsius", 20.0))
        # Kinematic viscosity of water (mm²/s): approximate fit
        nu_20 = 1.004   # mm²/s at 20°C
        nu_T  = 1.004 * math.exp(-0.025 * (T - 20.0))   # simple exponential fit
        nu_T  = max(nu_T, 0.5)   # physical floor
        flux_derate = nu_20 / nu_T    # derate factor (< 1 at low T)
        effective_flux = design_flux * flux_derate

        if T < 15.0:
            r.notes.warn(
                f"⚠ Design temperature {T}°C is below 15°C. "
                f"Membrane flux de-rated to {effective_flux:.1f} LMH "
                f"({flux_derate*100:.0f}% of design flux). "
                "Additional membrane area may be required — verify with vendor."
            )

        # Flux check: > 30 LMH is aggressive for municipal wastewater
        if design_flux > 30.0:
            r.notes.warn(
                f"⚠ Design flux {design_flux} LMH exceeds 30 LMH. "
                "Municipal wastewater MBRs typically operate at 15–25 LMH (net). "
                "Confirm with membrane vendor for this feed quality."
            )

        # MLSS fouling warning
        if mlss > 12000.0:
            r.notes.warn(
                f"⚠ MLSS {mlss:,.0f} mg/L exceeds 12,000 mg/L. "
                "High MLSS increases viscosity and fouling propensity. "
                "Operating data suggests flux reduction > 15% above 12,000 mg/L "
                "(Judd 2011 §4.2)."
            )

        # ── 3. Membrane area sizing ────────────────────────────────────────
        net_gross   = self._get_eng("mbr_net_to_gross_factor", 0.90)
        # Gross flux accounts for membrane downtime during maintenance/backwash
        gross_flux  = effective_flux * net_gross
        # Area from average flow
        mem_area_av = flow_lph / gross_flux
        # Area at peak flow: the scenario's peak flow factor against the peak flux.
        # Peak flux carries the same temperature de-rating; no downtime allowance at peak.
        peak_factor = self._get_eng("peak_flow_factor", 2.5)
        mem_area_pk = flow_lph * peak_factor / (peak_flux * flux_derate)
        mem_area_m2 = max(mem_area_av, mem_area_pk)
        area_governed_by = "peak flow" if mem_area_pk > mem_area_av else "average flow"

        r.notes.add_assumption(
            f"Membrane area: {mem_area_m2:,.0f} m² "
            f"(design flux {design_flux} LMH, T-corrected {effective_flux:.1f} LMH, "
            f"net/gross={net_gross}, {inputs.membrane_configuration}) — Judd 2011"
        )
        r.notes.add_assumption(
            f"Membrane area governed by {area_governed_by}: average {mem_area_av:,.0f} m², "
            f"peak {mem_area_pk:,.0f} m² at {peak_factor:.2f}× flow and {peak_flux:.1f} LMH "
            f"({peak_flux/design_flux:.2f}× average flux)."
        )

        # ── 4. Biological zone sizing ──────────────────────────────────────
        # Observed yield falls with sludge age (same form as the BNR + MBR hybrid model).
        Y_true   = 0.60
        kd       = 0.08
        y_obs    = Y_true / (1.0 + kd * inputs.srt_days)
        vss_tss  = self._get_eng("vss_to_tss_ratio", 0.80)
        vss_prod = y_obs * bod_removed
        tss_prod = vss_prod / vss_tss
        # Mixed liquor inventory = sludge age × (biological + inert influent solids)
        inorg_tss    = flow_m3_day * inf["tss_mg_l"] * (1.0 - vss_tss) / 1000.0
        total_sludge = tss_prod + inorg_tss
        reactor  = total_sludge * inputs.srt_days * 1000.0 / mlss
        hrt_hr   = reactor / flow_m3_day * 24.0
        r.performance.additional["mlss_solids_production_kgds_day"] = round(total_sludge, 0)
        r.notes.add_assumption(
            f"Reactor sized for biological plus inert solids: {total_sludge:,.0f} kg TSS/d at "
            f"{inputs.srt_days:.1f} d and {mlss:,.0f} mg/L ({tss_prod:,.0f} biological, "
            f"{inorg_tss:,.0f} inert)."
        )

        r.sludge.biological_sludge_kgds_day = round(total_sludge, 1)
        r.sludge.vs_fraction = vss_tss
        r.sludge.feed_ts_pct = 1.5

        r.notes.add_assumption(
            f"y_obs = {y_obs:.3f} kgVSS/kgBOD at SRT {inputs.srt_days:.0f} d "
            f"(Y 0.60, kd 0.08 /d)"
        )

        # ── 5. Energy: biological aeration ────────────────────────────────
        alpha   = self._get_eng("alpha_factor", 0.55)
        sae_std = self._get_eng("standard_aeration_efficiency_kg_o2_kwh", STANDARD_AERATION_EFFICIENCY_KG_O2_KWH)
        sae     = sae_std * alpha

        nh4_frac = self._get_eng("influent_nh4_mg_l", 35.0) / max(inf["tn_mg_l"], 1.0)
        from core.engineering.oxygen import carbonaceous_o2_kg_d
        o2_c     = carbonaceous_o2_kg_d(bod_removed, y_obs)   # ultimate BOD removed less the cell credit
        o2_n     = 4.57 * tn_load * nh4_frac * 0.90
        no3_dn   = tn_removed * 0.70 * inputs.anoxic_fraction / 0.30  # scale by anoxic fraction
        o2_dn    = 2.86 * no3_dn
        o2_kg    = max(0.0, o2_c + o2_n - o2_dn)
        bio_aer_kwh = o2_kg / sae

        # ── 6. Energy: membrane scour aeration ────────────────────────────
        sad        = self._get_eng("mbr_sad", _cfg["sad_m3_m2_h"])   # Nm³ air/m² membrane/h
        # Scour blower power from air flow and pressure (adiabatic compression). The earlier
        # fixed 0.006 kWh per m³ of air was about 2.5 times too low for 40 kPa delivery.
        from core.engineering.blowers import scour_kwh_per_nm3, SCOUR_PRESSURE_KPA, SCOUR_BLOWER_EFFICIENCY
        scour_kpa  = self._get_eng("mbr_scour_pressure_kpa", SCOUR_PRESSURE_KPA)
        scour_unit = scour_kwh_per_nm3(scour_kpa, SCOUR_BLOWER_EFFICIENCY)      # kWh per Nm³ of air
        scour_kwh  = sad * mem_area_m2 * 24.0 * scour_unit

        r.notes.add_assumption(
            f"Membrane SAD = {sad} m³ air/m²/h (Judd 2011 Table 3.3) → "
            f"scour aeration = {scour_kwh:.0f} kWh/day "
            f"({scour_kwh/(flow_m3_day)*1000:.0f} Wh/m³)"
        )

        # ── 7. Energy: permeate pumping ────────────────────────────────────
        tmp_kpa  = abs(self._get_eng("mbr_tmp_kpa", 25.0))
        pump_eff = self._get_eng("pump_efficiency", 0.72)
        perm_kwh = (tmp_kpa * 1000 * flow_lph / 1000 * 24) / (3600 * 1000 * pump_eff)

        # ── 8. Energy: RAS pumping ────────────────────────────────────────
        # Mixed liquor recirculation from the membrane tanks at 4 × average flow against 3 m head.
        # (An earlier version multiplied a daily energy by 24 and overstated this 24-fold.)
        recirc_ratio = 4.0
        ras_kwh = (flow_m3_day * recirc_ratio * 3.0 * 9810) / (3600 * 1000 * pump_eff)

        # ── 9. Energy: fine screening ─────────────────────────────────────
        screen_kwh = flow_m3_day * 0.005 if inputs.include_fine_screening else 0.0

        r.energy.aeration_kwh_day = round(bio_aer_kwh, 1)
        r.energy.membrane_kwh_day = round(scour_kwh, 1)
        r.energy.pumping_kwh_day  = round(perm_kwh + ras_kwh, 1)
        r.energy.other_kwh_day    = round(screen_kwh, 1)

        # ── 10. Chemical consumption (CIP) ────────────────────────────────
        cip_days  = self._get_eng("mbr_cip_interval_days", 30)
        # Recovery CIP: NaOCl + citric acid per m² membrane
        chems = {
            "sodium_hypochlorite_kg_day": round(mem_area_m2 * 0.002 / cip_days, 3),
            "citric_acid_kg_day":         round(mem_area_m2 * 0.001 / cip_days, 3),
        }
        if inputs.chemical_p_removal:
            p_mol = tp_removed * 1000.0 / 31.0
            chems["ferric_chloride_kg_day"] = round(p_mol * 2.5 * 162.2 / 1000.0, 2)
        r.chemical_consumption = chems

        r.notes.add_assumption(
            f"CIP: NaOCl {chems['sodium_hypochlorite_kg_day']:.3f} kg/day + "
            f"citric acid {chems['citric_acid_kg_day']:.3f} kg/day "
            f"(every {cip_days} days; Judd 2011 §3.4)"
        )

        # ── 10b. Nitrification at the aerobic sludge age ──────────────────
        from core.engineering.nitrification import (
            assess_nitrification_srt, effluent_nh4_at_srt, NIT_ADEQUATE,
        )
        aerobic_srt = inputs.srt_days * (1.0 - inputs.anoxic_fraction)
        _nh4_cap    = inf["tn_mg_l"] * nh4_frac
        _nh4_kin    = min(effluent_nh4_at_srt(aerobic_srt, T, inputs.do_aerobic_mg_l), _nh4_cap)
        r.performance.additional["effluent_nh4_kinetic_mg_l"] = round(_nh4_kin, 2)
        if _nh4_kin > eff_nh4 * 1.02:
            r.notes.warn(
                f"⚠ Nitrifier kinetics give {_nh4_kin:.1f} mg/L ammonia at an aerobic sludge age of "
                f"{aerobic_srt:.1f} d and {T:.0f}°C, above the {eff_nh4:.1f} mg/L target. "
                "Lengthen the sludge age or reduce the anoxic fraction."
            )
            eff_nh4 = round(_nh4_kin, 2)
        _nit = assess_nitrification_srt(
            aerobic_srt_days  = aerobic_srt,
            temperature_c     = T,
            effluent_nh4_mg_l = self._get_eng("effluent_nh4_mg_l", 1.0),
            do_mg_l           = inputs.do_aerobic_mg_l,
        )
        r.performance.additional.update({
            "aerobic_srt_days":         round(_nit.aerobic_srt_days, 1),
            "nit_min_aerobic_srt_days": (round(_nit.min_aerobic_srt_days, 1)
                                         if _nit.min_aerobic_srt_days != float("inf") else None),
            "nit_srt_safety_factor":    round(_nit.safety_factor, 2),
            "nit_srt_status":           _nit.status,
        })
        if _nit.status == NIT_ADEQUATE:
            r.notes.add_assumption("Nitrification sludge age: " + _nit.message)
        else:
            r.notes.warn("⚠ Nitrification sludge age: " + _nit.message)

        # ── 11. Effluent quality ───────────────────────────────────────────
        r.performance.effluent_bod_mg_l = eff_bod
        r.performance.effluent_tss_mg_l = eff_tss
        r.performance.effluent_nh4_mg_l = eff_nh4
        r.performance.effluent_tn_mg_l  = eff_tn
        r.performance.effluent_tp_mg_l  = (
            eff_tp if inputs.chemical_p_removal else min(eff_tp + 0.3, 0.8)
        )
        r.performance.reactor_volume_m3           = round(reactor, 0)
        r.performance.hydraulic_retention_time_hr = round(hrt_hr, 1)
        r.performance.footprint_m2 = round(reactor * 0.20, 0)
        # Footprint = full bioreactor (pre-anoxic + aerobic/membrane zones) at ~5m depth.
        # No secondary clarifier required — this is the primary footprint saving vs BNR.
        # The high bioreactor MLSS is what drives the compact reactor volume.
        # Excludes: screening building, chemical dosing area, sludge handling.
        r.performance.additional.update({
            "membrane_area_m2":          round(mem_area_m2, 0),
            "membrane_configuration":    inputs.membrane_configuration,
            "design_flux_lmh":           design_flux,
            "effective_flux_lmh":        round(effective_flux, 1),
            "peak_flux_lmh":             round(peak_flux, 1),
            "membrane_area_average_m2":  round(mem_area_av, 0),
            "membrane_area_peak_m2":     round(mem_area_pk, 0),
            "membrane_area_governed_by": area_governed_by,
            "mlss_mg_l":                 mlss,
            "srt_days":                  inputs.srt_days,
            "cip_interval_days":         cip_days,
            "tmp_kpa":                   tmp_kpa,
            "lrv_cryptosporidium":       4.0,    # NRMMC 2008 Table B3
            "lrv_virus":                 2.0,    # hollow-fibre at 20°C
            "o2_demand_kg_day":          round(o2_kg, 0),
            "scour_aeration_kwh_kl":     round(scour_kwh / flow_m3_day * 1000, 2),
        })

        # ── 12. Scope 1 emissions ──────────────────────────────────────────
        n2o_ef  = self._get_eng("n2o_emission_factor_g_n2o_per_g_n_removed", 0.016)
        n2o_gwp = self._get_eng("n2o_gwp", 273)
        r.carbon.n2o_biological_tco2e_yr = round(
            tn_removed * n2o_ef * 365 * n2o_gwp / 1000.0, 1
        )
        r.notes.add_assumption(
            f"N2O EF = {n2o_ef} kg N2O/kg N removed (IPCC 2019 Tier 1)"
        )
        r.notes.add_limitation(
            "Membrane replacement cost (~$25–50/m²/yr) is the dominant OPEX driver. "
            "Use vendor quotes for detailed studies; unit rates vary significantly by "
            "configuration and contract structure."
        )
        r.notes.add_limitation(
            "LRV credits are based on NRMMC/EPHC (2008) and may require "
            "site-specific validation for reuse licensing."
        )
        r.notes.add_assumption(
            f"Footprint basis: full bioreactor (pre-anoxic {inputs.anoxic_fraction:.0%} + "
            f"aerobic/membrane {1-inputs.anoxic_fraction:.0%}) at ~5m depth. "
            f"No secondary clarifier required. High MLSS ({mlss:,.0f} mg/L) is the primary "
            "driver of compact footprint vs conventional BNR (4,000 mg/L)."
        )

        # ── 13. Risk ──────────────────────────────────────────────────────
        r.risk.reliability_risk       = "Low"
        r.risk.regulatory_risk        = "Low"
        r.risk.technology_maturity    = "Established"
        r.risk.operational_complexity = "Moderate"   # Fouling management, CIP scheduling
        r.risk.site_constraint_risk   = "Low"        # Compact footprint
        r.risk.implementation_risk    = "Low"

        r.risk.additional_flags["membrane_fouling_risk"] = "Moderate"
        r.risk.additional_flags["rag_accumulation_risk"]  = (
            "High" if not inputs.include_fine_screening else "Low"
        )
        if mlss > 12000:
            r.risk.additional_flags["high_mlss_fouling_risk"] = "Moderate"

        # ── 14. CAPEX ─────────────────────────────────────────────────────
        mem_key = (
            "mbr_membrane_per_m2"
            if inputs.membrane_configuration == "hollow_fibre"
            else "mbr_membrane_flat_sheet_per_m2"
        )
        r.capex_items = [
            CostItem(
                "MBR membrane cassettes",
                mem_key,
                mem_area_m2,
                "m² protected area",
                notes="Include cassette modules, manifolds, air diffusers",
            ),
            CostItem(
                "MBR bioreactor tankage",
                "aeration_tank_per_m3",
                reactor,
                "m³",
            ),
            CostItem(
                "Blower system (biological + scour)",
                "blower_per_kw",
                (bio_aer_kwh + scour_kwh) / 24.0,
                "kW installed",
                notes="Combined biological and membrane scour air",
            ),
            CostItem(
                "Permeate + RAS pump systems",
                "pump_per_kw",
                (perm_kwh + ras_kwh) / 24.0,
                "kW installed",
            ),
        ]
        if inputs.include_fine_screening:
            r.capex_items.append(CostItem(
                "Fine screening (1 mm drum screen)",
                "fine_screen_per_unit",
                max(1, int(design_flow_mld / 5) + 1),
                "unit",
                notes="Critical — protects membranes from rags and fibres",
            ))

        # ── 15. OPEX ──────────────────────────────────────────────────────
        mem_repl_key = (
            "mbr_membrane_replacement_per_m2_yr"
            if inputs.membrane_configuration == "hollow_fibre"
            else "mbr_membrane_flat_sheet_replacement_per_m2_yr"
        )
        r.opex_items = [
            CostItem(
                "Electricity — biological aeration",
                "electricity_per_kwh",
                bio_aer_kwh,
                "kWh/day",
            ),
            CostItem(
                "Electricity — membrane scour",
                "electricity_per_kwh",
                scour_kwh,
                "kWh/day",
                notes="Largest single energy item in MBR; reduce via intermittent aeration control",
            ),
            CostItem(
                "Electricity — pumping & screening",
                "electricity_per_kwh",
                perm_kwh + ras_kwh + screen_kwh,
                "kWh/day",
            ),
            CostItem(
                "Membrane replacement (annualised)",
                mem_repl_key,
                mem_area_m2 / 365.0,
                "m²/day (annualised over 7–10 yr life)",
            ),
            CostItem(
                "CIP chemicals (NaOCl + citric acid)",
                "sodium_hypochlorite_per_kg",
                chems["sodium_hypochlorite_kg_day"],
                "kg/day NaOCl",
            ),
            CostItem(
                "Sludge disposal",
                "sludge_disposal_per_tds",
                total_sludge / 1000.0,
                "t DS/day",
            ),
        ]
        if inputs.chemical_p_removal and "ferric_chloride_kg_day" in chems:
            r.opex_items.append(CostItem(
                "Ferric chloride (P removal)",
                "ferric_chloride_per_kg",
                chems["ferric_chloride_kg_day"],
                "kg/day",
            ))

        # ── 16. Assumptions log ───────────────────────────────────────────
        r.assumptions_used = {
            "design_flux_lmh":           design_flux,
            "effective_flux_lmh":        round(effective_flux, 1),
            "membrane_configuration":    inputs.membrane_configuration,
            "net_gross_factor":          net_gross,
            "srt_days":                  inputs.srt_days,
            "mlss_mg_l":                 mlss,
            "y_obs_kgvss_kgbod":         round(y_obs, 3),
            "peak_flux_ratio":           round(peak_flux / design_flux, 2),
            "alpha_factor":              alpha,
            "sae_process_kg_o2_kwh":     round(sae, 2),
            "mbr_sad_m3_m2_h":          sad,
            "tmp_kpa":                   tmp_kpa,
            "cip_interval_days":         cip_days,
            "n2o_ef":                    n2o_ef,
            "design_temperature_celsius": T,
        }

        # ── 17. Finalise ──────────────────────────────────────────────────
        return r.finalise(
            design_flow_mld,
            influent_bod_mg_l=inf["bod_mg_l"],
            influent_nh4_mg_l=inf["tn_mg_l"] * nh4_frac,
            influent_tn_mg_l=inf["tn_mg_l"],
            influent_tp_mg_l=inf["tp_mg_l"],
        )
