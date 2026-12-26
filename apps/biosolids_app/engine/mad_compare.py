"""
engine/mad_compare.py

BioPoint V1 — MAD Configuration Comparison Engine.

Runs up to four digestion configurations against the same site inputs
and scores each against eight project drivers. Pure Python — no Streamlit.

Configurations:
  base          Conventional mesophilic AD (no THP, no recup thickening upgrade)
  recup         Recuperative thickening (higher feed TS via centrifuge recirculation)
  pre_thp       Pre-digestion THP (cell disintegration before digesters)
  solidstream   SolidStream post-digestion THP (retrofit of existing digesters)

Eight project drivers (fixed set, user-weighted):
  energy        Biogas / electricity production
  biosolids     Biosolids quality (Class A vs B, pathogen kill)
  dewatering    Cake DS%, wet cake volume reduction
  return_load   NH4-N returned to liquid treatment (lower = better)
  carbon        Net GHG (Scope 1 + 2 + 3, lower = better)
  opex          Operating cost (lower = better)
  capex         Capital cost (lower = better, qualitative)
  headroom      Digester throughput headroom / flexibility

Entry point:
    result = run_comparison(site_inputs, driver_weights, configs_to_run)

ph2o Consulting — BioPoint V1 — v25B02
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Literal

# ── Configuration identifiers ──────────────────────────────────────────────
ConfigID = Literal["base", "recup", "pre_thp", "solidstream"]

ALL_CONFIGS: List[ConfigID] = ["base", "recup", "pre_thp", "solidstream", "separate", "separate_thp", "optimised_mad"]

CONFIG_LABELS = {
    "base":        "Base Case\n(Conventional AD)",
    "recup":       "Recuperative\nThickening",
    "pre_thp":     "Pre-digestion\nTHP",
    "solidstream": "SolidStream\n(Post-THP)",
    "separate":    "Separate\nPS/WAS Digestion",
    "separate_thp":"Separate Digestion\n+ THP",
    "optimised_mad":"Optimised MAD\n(WAS Pre-thickening)",
}

CONFIG_LABELS_SHORT = {
    "base":        "Base Case",
    "recup":       "Recup. Thickening",
    "pre_thp":     "Pre-THP",
    "solidstream": "SolidStream",
    "separate":    "Separate PS/WAS",
    "separate_thp":"Separate + THP",
    "optimised_mad":"Optimised MAD",
}

# ── Driver definitions ─────────────────────────────────────────────────────
ALL_DRIVER_IDS = ["energy", "biosolids", "dewatering", "return_load",
                  "carbon", "opex", "capex", "headroom"]
COST_DRIVER_IDS = ("opex", "capex")


def active_driver_ids() -> list:
    """Drivers used for scoring and display: without the cost drivers when costs are off."""
    try:
        from engine.cost_basis import costs_enabled
    except ImportError:
        from .cost_basis import costs_enabled
    if costs_enabled():
        return list(ALL_DRIVER_IDS)
    return [d for d in ALL_DRIVER_IDS if d not in COST_DRIVER_IDS]


class _ActiveDrivers:
    """Behaves as the list of active drivers, evaluated each time it is used."""
    def __iter__(self):        return iter(active_driver_ids())
    def __len__(self):         return len(active_driver_ids())
    def __getitem__(self, i):  return active_driver_ids()[i]
    def __contains__(self, x): return x in active_driver_ids()
    def __repr__(self):        return repr(active_driver_ids())


DRIVER_IDS = _ActiveDrivers()

DRIVER_LABELS = {
    "energy":      "Energy Recovery",
    "biosolids":   "Biosolids Quality",
    "dewatering":  "Dewatering Performance",
    "return_load": "Return Load (NH4)",   # plain ASCII — sub tag applied in report
    "carbon":      "GHG / Carbon Footprint",
    "opex":        "Operating Cost (OPEX)",
    "capex":       "Capital Cost (CAPEX)",
    "headroom":    "Digester Headroom",
}

DRIVER_DESCRIPTIONS = {
    "energy":      "Biogas production (m³/day) and net electricity output (kW). Higher = better.",
    "biosolids":   "Pathogen classification (Class A / B), regulatory compliance, product marketability.",
    "dewatering":  "Dewatered cake DS%, wet cake volume (t/day), truck movements. Drier = better.",
    "return_load": "NH4-N returned to liquid treatment train (kg/day). Lower = better.",
    "carbon":      "Net GHG kg CO2e/day. Scope 1 (fugitive CH4, N2O) + Scope 2 (grid) + Scope 3 (transport).",
    "opex":        "Annual operating cost: polymer, energy, disposal, sidestream treatment.",
    "capex":       "Capital cost indicator (order-of-magnitude, ±30%). New THP = higher CAPEX.",
    "headroom":    "Digester hydraulic headroom — capacity available for throughput growth.",
}

# Higher score = better for all drivers (scores are normalised 1–4 within comparison)
DRIVER_HIGHER_IS_BETTER = {
    "energy":      True,
    "biosolids":   True,
    "dewatering":  True,
    "return_load": False,   # Lower NH4 return = better → invert
    "carbon":      False,   # Lower GHG = better → invert
    "opex":        False,   # Lower cost = better → invert
    "capex":       False,   # Lower CAPEX = better → invert
    "headroom":    True,
}

DEFAULT_WEIGHTS = {
    "energy":      3,
    "biosolids":   4,
    "dewatering":  3,
    "return_load": 3,
    "carbon":      3,
    "opex":        4,
    "capex":       2,
    "headroom":    2,
}


def scale_adjusted_weights(ds_total: float,
                            base_weights: dict | None = None) -> dict:
    """
    Return driver weights adjusted for plant scale.
    
    At small scale (<15 tDS/d):
      - OPEX matters more (economics marginal, every dollar counts)
      - Headroom matters less (growth capacity less critical)
      - CAPEX matters more (harder to justify THP at small scale)
    
    At large scale (>100 tDS/d):
      - Energy recovery matters more (biogas revenue material at scale)
      - Headroom matters more (growth capacity critical for large plants)
      - OPEX matters slightly less relative to strategic drivers
    
    This produces genuinely different scores by scale while keeping
    the same relative ordering of drivers within each scale.
    """
    w = dict(base_weights or DEFAULT_WEIGHTS)

    if ds_total < 15:
        # Small plant: economics are tight, growth headroom less important
        w["opex"]     = min(5, w.get("opex",     4) + 1)
        w["capex"]    = min(5, w.get("capex",    2) + 1)
        w["headroom"] = max(1, w.get("headroom", 2) - 1)
        w["energy"]   = max(1, w.get("energy",   3) - 1)  # biogas less material at small scale
    elif ds_total > 100:
        # Large plant: energy revenue material, headroom critical, OPEX less dominant
        w["energy"]   = min(5, w.get("energy",   3) + 1)
        w["headroom"] = min(5, w.get("headroom", 2) + 1)
        w["opex"]     = max(2, w.get("opex",     4) - 1)
        w["carbon"]   = min(5, w.get("carbon",   3) + 1)  # GHG more scrutinised at scale
    # Medium (15-100 tDS/d): use DEFAULT_WEIGHTS unchanged

    return w


# ── Site inputs ────────────────────────────────────────────────────────────
@dataclass
class ComparisonSiteInputs:
    """
    Shared site inputs for all four configurations.
    The comparison engine modifies these per config — does not mutate this object.
    """
    # Feed (base case — before any upgrade)
    ps_ds_tpd:   float = 6.0      # PS dry solids, tDS/day
    was_ds_tpd:  float = 4.0      # WAS dry solids, tDS/day
    ps_ts_pct:   float = 4.0      # PS feed TS%, base case (after primary thickening)
    was_ts_pct:  float = 4.0      # WAS feed TS%, base case (after secondary thickening)
    ps_vs_pct:   float = 75.0     # PS volatile solids % of DS
    was_vs_pct:  float = 70.0     # WAS volatile solids % of DS
    ps_n_pct:    float = 3.0      # PS nitrogen % of DS
    was_n_pct:   float = 8.5      # WAS nitrogen % of DS

    # Digester geometry (existing)
    ps_volume_m3:  float = 3000.0
    was_volume_m3: float = 1200.0

    # Recuperative thickening — achievable TS% with centrifuge recirculation
    recup_ps_ts_pct:  float = 6.0   # PS TS% after recup thickening upgrade
    recup_was_ts_pct: float = 5.5   # WAS TS% after recup thickening upgrade
    recup_beta_ps:    float = 2.0   # Recirculation ratio PS
    recup_beta_was:   float = 3.0   # Recirculation ratio WAS

    # Mixing
    mixing_type:  str   = "mechanical"
    mixing_power: float = 15.0     # W/m³

    # Chemistry
    digester_ph:  float = 7.25
    ph_control:   str   = "off"
    nh3_mode:     str   = "acclimated"

    # Recup loop (base case)
    ps_cap:  float = 85.0
    was_cap: float = 85.0
    ps_beta: float = 1.5
    was_beta: float = 2.5

    # CHP
    chp_eff_pct:   float = 40.0
    chp_avail_pct: float = 88.0
    final_dew_cap: float = 92.0

    # Economics
    electricity_buy_per_kwh:  float = 0.18   # $/kWh purchased
    electricity_sell_per_kwh: float = 0.10   # $/kWh exported
    disposal_cost_per_t_wet:  float = 80.0   # $/wet tonne cake
    polymer_cost_per_kg:      float = 3.50   # $/kg polymer
    polymer_dose_kg_per_tds:  float = 9.0    # kg/tDS — dewatering polymer (centrifuge)
    transport_km:             float = 50.0   # km to disposal
    transport_cost_per_t_km:  float = 0.25   # $/t·km

    # GHG
    grid_intensity_kg_co2e_per_kwh: float = 0.55   # kg CO2e/kWh (VIC default)

    # Plant context
    plant_tkn_kg_per_d: float = 500.0   # Total plant TKN load (for % return calc)
    project_name:       str   = "BioPoint Analysis"
    # Sidestream OPEX parameters
    aeration_kwh_per_kg_o2:    float = 2.0    # kWh per kg O2 delivered
    o2_per_kg_n_nitrified:     float = 4.6    # kg O2 per kg NH4-N nitrified
    lime_cost_per_kg:          float = 0.15   # $/kg CaCO3 (lime equivalent)
    alk_per_kg_n:              float = 7.14   # kg CaCO3 per kg NH4-N nitrified
    prepared_by:        str   = "ph2o Consulting"


# ── Per-configuration result ───────────────────────────────────────────────
@dataclass
class ConfigResult:
    config_id:    ConfigID = "base"
    config_label: str = "Base Case"
    included:     bool = True

    # ── Energy ──────────────────────────────────────────────────────────────
    biogas_m3_per_d:    float = 0.0
    biogas_gj_per_d:    float = 0.0
    elec_gross_kw:      float = 0.0
    elec_net_kw:        float = 0.0
    elec_annual_mwh:    float = 0.0
    biogas_uplift_pct:  float = 0.0   # vs base case

    # ── Biosolids quality ────────────────────────────────────────────────────
    pathogen_class:     str   = "Class B"   # "Class A" / "Class B"
    class_a_achieved:   bool  = False
    hygienisation_note: str   = ""

    # ── Dewatering ──────────────────────────────────────────────────────────
    cake_ds_pct:            float = 24.0
    wet_cake_t_per_day:     float = 0.0
    wet_cake_t_per_year:    float = 0.0
    trucks_per_day:         float = 0.0
    eps_factor:             float = 0.0   # mad_v2 only; 0.0 = unset
    polymer_kg_per_tds:     float = 0.0   # mad_v2 only; 0.0 = use site default dose
    cake_vol_reduction_pct: float = 0.0   # vs base case
    vsr_pct:                float = 57.5
    ps_vsr_pct:             float = 0.0   # stream-specific; only set for separate configs
    was_vsr_pct:            float = 0.0   # stream-specific; only set for separate configs

    # ── Return load ─────────────────────────────────────────────────────────
    centrate_nh4_kg_per_d:     float = 0.0
    centrate_pct_of_plant_tkn: float = 0.0
    sidestream_treatment_reqd: bool  = False

    # ── GHG (Scope 1 / 2 / 3) ────────────────────────────────────────────────
    scope1_kg_co2e_per_d:         float = 0.0
    scope1_ch4_kg_co2e_per_d:     float = 0.0   # Fugitive CH4 only
    scope1_n2o_kg_co2e_per_d:     float = 0.0   # N2O from land application
    scope2_kg_co2e_per_d:         float = 0.0   # Grid electricity net
    scope3_kg_co2e_per_d:         float = 0.0
    scope3_transport_kg_co2e_per_d:  float = 0.0  # Cake transport
    scope3_polymer_kg_co2e_per_d:    float = 0.0  # Polymer upstream
    scope3_gas_upstream_kg_co2e_per_d: float = 0.0  # Supplementary boiler gas
    scope1_boiler_kg_co2e_per_d:     float = 0.0  # Supplementary boiler combustion
    heat_self_sufficient:            bool  = True
    heat_surplus_kw:                 float = 0.0
    thp_steam_demand_kw:             float = 0.0
    net_ghg_kg_co2e_per_d:           float = 0.0
    net_ghg_t_co2e_per_yr:           float = 0.0

    # ── OPEX ($/year) ────────────────────────────────────────────────────────
    opex_polymer_per_yr:                 float = 0.0
    opex_energy_net_per_yr:              float = 0.0   # + = cost, - = revenue
    opex_disposal_per_yr:                float = 0.0
    opex_sidestream_per_yr:              float = 0.0   # dedicated PN/A treatment
    opex_sidestream_aeration_per_yr:     float = 0.0   # extra mainstream aeration
    opex_sidestream_alkalinity_per_yr:   float = 0.0   # extra alkalinity dosing
    opex_sidestream_total_impact_per_yr: float = 0.0   # sum of all sidestream impacts
    opex_thp_maintenance_per_yr:         float = 0.0
    opex_total_per_yr:                   float = 0.0
    opex_delta_vs_base_per_yr:           float = 0.0   # vs base (- = saving)
    opex_delta_whole_plant_per_yr:       float = 0.0   # incl. sidestream impacts

    # ── CAPEX — equipment scope only (no dollar estimates) ──────────────────
    capex_low_m:     float = 0.0   # retained for scoring only — not shown in report
    capex_high_m:    float = 0.0   # retained for scoring only — not shown in report
    capex_mid_m:     float = 0.0   # retained for scoring only — not shown in report
    equipment_list:  List[str] = field(default_factory=list)
    capex_scope_summary: str = ""   # one-line scope description
    capex_note:      str = ""

    # ── Hydrolysis and loading ───────────────────────────────────────────────
    hydrolysis_factor:     float = 0.0   # 0=untreated WAS, 1.0=full THP
    hydrolysis_label:      str   = ""    # human-readable HF description
    olr_kg_vs_m3_d:        float = 0.0   # organic loading rate
    olr_flag:              str   = ""    # "within limit" | "above limit"
    controlling_constraint:str   = ""    # HRT | OLR | hydrolysis | none
    complexity_score:      int   = 0     # 1-10 operational complexity
    complexity_label:      str   = ""    # Low / Moderate / High
    n_references:          int   = 0     # number of full-scale reference plants
    maturity_label:        str   = ""    # technology maturity description
    complexity_score:      int   = 0     # 1-10 operational complexity
    complexity_label:      str   = ""    # Low / Moderate / High
    reference_count:       str   = ""    # "100+" | "5-10" | "Very limited"
    reference_confidence:  str   = ""    # very_high / high / medium / low

    # ── Headroom ─────────────────────────────────────────────────────────────
    hrt_ps_d:              float = 0.0
    hrt_was_d:             float = 0.0
    min_stable_srt_d:      float = 6.0
    ps_srt_headroom_d:     float = 0.0   # achievable - minimum
    was_srt_headroom_d:    float = 0.0
    throughput_uplift_pct: float = 0.0   # additional DS% that could be accepted

    # ── Driver raw scores (before normalisation) ─────────────────────────────
    driver_raw: Dict[str, float] = field(default_factory=dict)

    # ── Normalised rank scores (1 = worst, 4 = best among included configs) ──
    driver_scores: Dict[str, int] = field(default_factory=dict)

    # ── Weighted total ────────────────────────────────────────────────────────
    weighted_score: float = 0.0

    # ── MAD engine result (for detailed view) ────────────────────────────────
    mad_result: object = None
    mad_status: str = "SAFE"

    # ── Narrative ─────────────────────────────────────────────────────────────
    recommendation_text: str = ""
    key_risks: List[str] = field(default_factory=list)
    key_benefits: List[str] = field(default_factory=list)


@dataclass
class ComparisonResult:
    configs:        Dict[ConfigID, ConfigResult] = field(default_factory=dict)
    included_ids:   List[ConfigID] = field(default_factory=list)
    driver_weights: Dict[str, int] = field(default_factory=dict)
    winner_id:      Optional[ConfigID] = None
    winner_label:   str = ""
    is_tie:         bool = False
    tie_ids:        List[str] = field(default_factory=list)
    executive_summary: str = ""
    site: Optional[ComparisonSiteInputs] = None


# ── CAPEX reference data ───────────────────────────────────────────────────
CAPEX_DATA = {
    "base": {
        "low": 0.0, "high": 0.0, "mid": 0.0,
        "scope_summary": "No new capital — existing plant optimisation only.",
        "note": "No new capital — existing plant, operational optimisation only.",
        "equipment": [
            "No new major equipment required",
            "Possible polymer system optimisation",
            "Possible mixing system audit/upgrade",
        ],
    },
    "recup": {
        "low": 0.5, "high": 2.0, "mid": 1.0,
        "scope_summary": "Centrifuge upgrade, polymer system, recirculation pipework.",
        "note": (
            "Recuperative thickening upgrade: centrifuge(s), polymer station, "
            "pipework, instrumentation. Cost scales with throughput. "
            "±30% order-of-magnitude. Source: WEF MOP 8, vendor budgets."
        ),
        "equipment": [
            "High-performance centrifuge(s) — duty + standby",
            "Polymer preparation and dosing system",
            "Thickened sludge pumps and pipework",
            "Recirculation loop instrumentation",
            "Sludge storage/buffer tank (optional)",
        ],
    },
    "pre_thp": {
        "low": 4.0, "high": 12.0, "mid": 7.0,
        "scope_summary": "THP reactors, steam boiler, pre-dewatering centrifuge, civil works. New building likely required.",
        "note": (
            "Pre-digestion THP: B6–B12 module(s), steam boiler or composite boiler, "
            "pre-dewatering centrifuge, pulper, flash tank, pipework, civil works. "
            "Cost highly scale-dependent. ±30%. "
            "Source: PYREG/Cambi/Veolia vendor data; WEF MOP 8."
        ),
        "equipment": [
            "CambiTHP or equivalent — B6/B8/B12 hydrolysis reactors",
            "Pulper and flash tank",
            "Steam boiler (composite or dedicated)",
            "Pre-dewatering centrifuge (duty + standby)",
            "Polymer preparation and dosing — pre-dewatering",
            "Sludge storage silo and feed pumps",
            "Heat recovery system",
            "Instrumentation and control upgrades",
            "Civil/structural works — new building or extension",
        ],
    },
    "solidstream": {
        "low": 3.0, "high": 9.0, "mid": 5.5,
        "scope_summary": "THP reactors, composite boiler, pre- and post-dewatering centrifuges, coolveyor, cake storage.",
        "note": (
            "SolidStream (post-THP): hydrolysis reactors, composite steam boiler, "
            "pre-dewatering centrifuge, final dewatering centrifuge, coolveyor, "
            "polymer station, pipework. Lower CAPEX than pre-THP as existing digesters "
            "are retained at full volume. ±30%. "
            "Source: Cambi conceptual design memo (2026); Antwerp Schijnpoort 2025."
        ),
        "equipment": [
            "CambiTHP SolidStream — B6/B8 hydrolysis reactors (post-digestion)",
            "Composite steam boiler (exhaust gas + biogas burner)",
            "Pre-dewatering centrifuge — duty + standby",
            "Final dewatering centrifuge (hot, 80–90°C) — duty + standby",
            "Coolveyor/air-cooled screw conveyor",
            "Polymer preparation and dosing — final dewatering",
            "Centrate recycle pumps and pipework",
            "Foul air scrubber",
            "Dry cake storage silo",
            "Instrumentation and control upgrades",
        ],
    },
    "separate": {
        "low": 1.5, "high": 4.5, "mid": 2.5,
        "scope_summary": "Digester train separation, inter-digester transfer pumps, stream monitoring, control upgrades.",
        "note": (
            "Separate PS/WAS digestion: civil works to partition existing digesters "
            "or add dedicated WAS digestion volume. "
            "Lower CAPEX than THP — no thermal equipment required. "
            "Enables stream-optimised HRTs without process intensification."
        ),
        "items": [
            "Digester train separation and isolation valves",
            "Inter-digester and recycle pumping",
            "Independent feed and withdrawal systems per stream",
            "Stream flow metering and control",
            "Additional WAS digestion volume (if required)",
        ],
    },
    "separate_thp": {
        "low": 5.0, "high": 13.0, "mid": 8.5,
        "scope_summary": "Separate PS/WAS digestion + THP on WAS stream only. Most CAPEX-intensive but highest performance.",
        "note": (
            "Separate digestion with THP on WAS stream (or both streams). "
            "Combines optimised stream HRTs with pathogen compliance and "
            "enhanced biogas yield from WAS thermal hydrolysis."
        ),
        "items": [
            "All items from Separate PS/WAS Digestion scope",
            "THP reactors on WAS stream (or both streams)",
            "Steam boiler (composite or dedicated)",
            "Dewatering centrifuge upgrades",
        ],
    },
    "optimised_mad": {
        "low": 1.0, "high": 8.0, "mid": 4.0,
        "scope_summary": "WAS pre-thickener, mixing upgrade, instrumentation.",
        "note": (
            "WAS pre-thickening: gravity belt thickener or drum thickener, "
            "polymer dosing upgrade, mixing system upgrade (staged or draft-tube). "
            "CAPEX range $1\u20138M depending on plant scale and existing equipment. "
            "Class 5 estimate \u00b150%."
        ),
        "equipment": [
            "Gravity belt thickener or drum thickener (duty+standby)",
            "Polymer dosing system upgrade",
            "Mixing system upgrade (staged mixing or draft-tube impellers)",
            "WAS feed pipework and flow control",
        ],
    },
}

# OPEX reference rates ($/unit/year, per tDS/day capacity)
OPEX_THP_MAINTENANCE_PER_TDS_PER_YR = 25000.0   # $/tDS/day/yr for THP O&M
OPEX_RECUP_MAINTENANCE_PER_TDS_PER_YR = 8000.0  # $/tDS/day/yr for recup centrifuge O&M

# ── Heat recovery constants ────────────────────────────────────────────────
# CHP heat recovery: jacket water + exhaust HRSG
# Typical gas engine: 40% electrical, 45% heat recovery, 15% radiated losses
CHP_HEAT_RECOVERY_FRAC  = 0.45   # fraction of fuel input recoverable as useful heat
# THP steam demand per tDS/day feed (from Cambi Melbourne memo, scaled)
# Scenario 1: 6,215 kg/h steam for 219.5 tDS/day = 28.3 kg steam/tDS
# At 2,700 kJ/kg: 28.3 × 2700 / 3600 = 21.2 kW thermal per tDS/day
THP_STEAM_KW_PER_TDS_PER_DAY = 21.2
# Digester heating: Q = m_dot × Cp × ΔT
# Feed at 4%TS: 1 tDS/day → 25 m³/day feed → at 22°C rise → 26.7 kW/tDS/day
DIGESTER_HEAT_KW_PER_TDS_PER_DAY = 26.7
# SolidStream hot centrate recycle heat credit
# Hot centrate ~77°C at ~1,200/219.5 = 5.47 m³/tDS/day → at 40°C rise → 10.5 kW/tDS/day
SOLIDSTREAM_CENTRATE_HEAT_CREDIT_KW_PER_TDS = 10.5
# Natural gas upstream emission factor (for supplementary boiler if needed)
# IPCC / Ecoinvent: ~0.20 kg CO2e / kWh (LHV) upstream extraction + transport
NG_UPSTREAM_EF_KG_CO2E_PER_KWH = 0.20
# Natural gas combustion EF (Scope 1 direct): 0.202 kg CO2e/kWh LHV
NG_COMBUSTION_EF_KG_CO2E_PER_KWH = 0.202

# GHG constants
GWP_CH4 = 28.0         # AR5
CH4_FUGITIVE_FRAC = 0.015
CH4_DENSITY = 0.717    # kg/m³
CH4_FRACTION_BIOGAS = 0.64
N2O_EF_LAND = 0.01
GWP_N2O = 265.0
N2O_MW_RATIO = 44.0/28.0
TRANSPORT_EF = 0.10    # kg CO2e / t·km
POLYMER_EF = 3.5       # kg CO2e / kg polymer
BIOGAS_LHV_MJ_M3 = 35.8 * CH4_FRACTION_BIOGAS   # CH4 fraction only


# ── mad_v2 cutover (physics engine) ─────────────────────────────────────────
# Master switch for the physics-based digestion engine (mad_v2). Default OFF so
# the comparison engine reproduces the validated baseline exactly until the
# diff has been reviewed and the flip is made deliberately. Flip to True (or set
# site.use_mad_v2 = True) to route the five "survivor" configs
# (base, recup, pre_thp, solidstream, optimised_mad) through mad_v2.
# The separate / separate_thp configs always use separate_digestion.py and are
# unaffected by this flag.
USE_MAD_V2 = True

# Kinetics calibration preset for mad_v2 ("spec" matches mad.py biogas to <0.1%
# at ETP; "mangere" is the plant-anchored variant).
MAD_V2_PRESET = "spec"

# mad_v2 reasons in HRT / OLR / hydrolysis, not SRT / geometric feasibility.
# This mesophilic floor is used as a documented PROXY so the existing
# throughput_uplift_pct calc keeps working without inventing precision.
_V2_MIN_STABLE_SRT_D = 12.0

# config_id → (THPMode name, olr_max_kg_vs_m3_d). Only the five survivor configs
# are routed through v2; separate/separate_thp are handled elsewhere.
_V2_CONFIG_MAP = {
    "base":          ("NONE",        3.0),
    "recup":         ("NONE",        3.0),
    "pre_thp":       ("FULL",        6.0),
    "solidstream":   ("SOLIDSTREAM", 6.0),
    "optimised_mad": ("NONE",        3.0),
}


def _run_mad_v2_config(site: ComparisonSiteInputs, config_id: ConfigID):
    """
    Run mad_v2 for a survivor config and adapt the result into a
    MADResult-compatible shim, so run_comparison's existing consumer code is
    unchanged. Returns (shim, None) to mirror _run_mad_config's (result, inputs)
    signature (the second element is unused downstream).
    """
    try:
        from engine.mad_v2 import (run_mad_v2, StreamInput, DigesterConfig,
                                    SludgeType, THPMode, HydrolysisState)
    except ImportError:
        import sys as _sys_v2
        _sys_v2.path.insert(0, "/mnt/user-data/outputs")
        from mad_v2 import (run_mad_v2, StreamInput, DigesterConfig,
                            SludgeType, THPMode, HydrolysisState)
    from types import SimpleNamespace

    thp_name, olr_max = _V2_CONFIG_MAP.get(config_id, ("NONE", 3.0))
    thp_mode = getattr(THPMode, thp_name)

    # Per-config feed TS% — mirrors the MADInputs construction in _run_mad_config
    if config_id == "recup":
        ps_ts, was_ts = site.recup_ps_ts_pct, site.recup_was_ts_pct
    elif config_id == "optimised_mad":
        ps_ts = site.ps_ts_pct
        was_ts = min(site.was_ts_pct * 1.5, 5.5)   # WAS pre-thickening
    else:
        ps_ts, was_ts = site.ps_ts_pct, site.was_ts_pct

    ps = StreamInput(ds_tpd=site.ps_ds_tpd, ts_pct=ps_ts, vs_pct=site.ps_vs_pct,
                     sludge_type=SludgeType.PRIMARY)
    was = StreamInput(ds_tpd=site.was_ds_tpd, ts_pct=was_ts, vs_pct=site.was_vs_pct,
                      sludge_type=SludgeType.WAS_CONVENTIONAL)

    # Separate-volume mode reproduces mad.py's per-stream kinetic HRTs
    # (ETP: PS 21.9d, WAS 10.2d) — these are the volume-split diagnostics the
    # report consumes, not a reactor-split decision.
    cfg = DigesterConfig(
        volume_m3=site.ps_volume_m3 + site.was_volume_m3,
        ps_volume_m3=site.ps_volume_m3,
        was_volume_m3=site.was_volume_m3,
        temperature_c=35.0,
        thp_mode=thp_mode,
        hrt_criterion_d=15.0,
        olr_max_kg_vs_m3_d=olr_max,
        kinetics_preset=MAD_V2_PRESET,
    )

    v2 = run_mad_v2([ps, was], cfg)
    shim = _madv2_to_madresult(v2, site, config_id)
    # Item 3: surface the hydrolysis state mad_v2 actually used (same call
    # run_mad_v2 makes internally), so the report's HF comes from the physics
    # engine rather than the hardcoded _hf_map.
    hstate = HydrolysisState.from_thp_mode(
        thp_mode, cfg.thp_temperature_c, cfg.thp_retention_min)
    shim.hydrolysis_factor = hstate.factor
    shim.hydrolysis_label = hstate.mechanism
    return shim, None


def _madv2_to_madresult(v2, site, config_id):
    """
    Adapt a MADv2Result into a MADResult-compatible shim.

    Faithful fields (from physics): biogas, biogas GJ, gross/net electricity,
    per-stream VS destruction and HRT, centrate NH4-N.
    PROXY fields: SRT_eff_d := hrt_d and minStableSRT_d := mesophilic floor,
    because mad_v2 does not model SRT / geometric feasibility. Status is mapped
    from mad_v2 diagnostics onto mad.py's StatusLiteral.
    """
    try:
        from engine.mad_v2 import SludgeType, N_FRACTION
    except ImportError:
        from mad_v2 import SludgeType, N_FRACTION
    from types import SimpleNamespace

    def _find(*types_):
        return next((s for s in v2.streams if s.sludge_type in types_), None)

    ps_sr = _find(SludgeType.PRIMARY) or (v2.streams[0] if v2.streams else None)
    was_sr = _find(SludgeType.WAS_CONVENTIONAL, SludgeType.WAS_AGS) or (
        v2.streams[1] if len(v2.streams) > 1 else None)

    def _stream(sr):
        if sr is None:
            return SimpleNamespace(VS_destruction_pct=0.0, HRT_nominal_d=0.0,
                                   SRT_nominal_d=0.0, SRT_eff_d=0.0)
        return SimpleNamespace(
            VS_destruction_pct=sr.vsr_frac * 100.0,
            HRT_nominal_d=sr.hrt_d,
            SRT_nominal_d=sr.hrt_d,
            SRT_eff_d=sr.hrt_d,            # PROXY — see docstring
        )

    diag = v2.diagnostics
    if getattr(diag, "hrt_limited", False) or getattr(diag, "olr_limited", False):
        status = "LIMITING"
    elif getattr(diag, "hydrolysis_limited", False):
        status = "WATCH"
    else:
        status = "SAFE"

    # mad_v2 computes NH4-N off built-in N_FRACTION defaults (PRIMARY 3.0%,
    # WAS_CONVENTIONAL 8.5%) and ignores the site's ps_n_pct / was_n_pct. Rescale
    # to the site nitrogen basis so user N inputs are honoured. nh4 is linear in
    # feed N (nh4 = total_n * n_release), so this rescale is exact, not an
    # approximation. NOTE: the release FRACTION model itself was validated in A22
    # against measured Mangere/Malabar centrate NH4-N (implied 32-43% of feed N;
    # mad_v2 predicts 41-47%, accurate; mad.py predicted ~63%, inflated ~1.6x).
    # The fraction is therefore left as mad_v2 computes it — only the N basis is
    # corrected here.
    v2_basis_kg = (site.ps_ds_tpd * N_FRACTION[SludgeType.PRIMARY]
                   + site.was_ds_tpd * N_FRACTION[SludgeType.WAS_CONVENTIONAL]) * 1000.0
    site_basis_kg = (site.ps_ds_tpd * site.ps_n_pct / 100.0
                     + site.was_ds_tpd * site.was_n_pct / 100.0) * 1000.0
    n_scale = site_basis_kg / v2_basis_kg if v2_basis_kg > 1e-9 else 1.0
    centrate_n = v2.nh4_n_kg_d * n_scale
    total_n = site_basis_kg
    cake_n = max(0.0, total_n - centrate_n)

    return SimpleNamespace(
        status=status,
        primary_constraint=diag.controlling_constraint,
        feasibility_warning=(status in ("LIMITING", "FAILURE")),
        confidence_grade=str(getattr(v2, "confidence_overall", "")),
        ps=_stream(ps_sr),
        was=_stream(was_sr),
        feasibility=SimpleNamespace(minStableSRT_d=_V2_MIN_STABLE_SRT_D),
        biogas_m3_per_d=v2.energy.biogas_nm3_d,
        biogas_GJ_per_d=v2.energy.biogas_lhv_mj_d / 1000.0,
        elecGross_kW=v2.energy.gross_elec_kw,
        mixingParasitic_kW=max(0.0, v2.energy.gross_elec_kw - v2.energy.net_elec_kw),
        netElec_kW=v2.energy.net_elec_kw,
        centrate_N_kg_per_d=centrate_n,
        cake_N_kg_per_d=cake_n,
        totalN_released_kg_per_d=centrate_n,
        effective_pH=site.digester_ph,
        effective_KI=0.0,
        diagnostic_flags={"engine": "mad_v2", "preset": MAD_V2_PRESET,
                          "constraint_chain": list(getattr(diag, "constraint_chain", []))},
        _v2=v2,
    )


# ── Physics helpers ────────────────────────────────────────────────────────

def _run_mad_config(site: ComparisonSiteInputs, config_id: ConfigID):
    """Run MAD engine for a given config. Returns MADResult or None."""
    try:
        # mad_v2 cutover: route survivor configs through the physics engine when
        # enabled (module flag or per-site override). Separate configs and any
        # config not in the v2 map fall through to mad.py below.
        _use_v2 = getattr(site, "use_mad_v2", None)
        if _use_v2 is None:
            _use_v2 = USE_MAD_V2
        if _use_v2 and config_id in _V2_CONFIG_MAP:
            return _run_mad_v2_config(site, config_id)

        try:
            from engine.mad import MADInputs, run_mad
        except ImportError:
            import sys as _sys_mad
            _sys_mad.path.insert(0, "/mnt/user-data/outputs")
            from mad import MADInputs, run_mad

        # Build MADInputs per config
        if config_id == "base":
            inp = MADInputs(
                psV=site.ps_volume_m3, wasV=site.was_volume_m3,
                psDS=site.ps_ds_tpd,  wasDS=site.was_ds_tpd,
                psTS=site.ps_ts_pct,  wasTS=site.was_ts_pct,
                psVS=site.ps_vs_pct,  wasVS=site.was_vs_pct,
                psN=site.ps_n_pct,    wasN=site.was_n_pct,
                psCap=site.ps_cap, wasCap=site.was_cap,
                psBeta=site.ps_beta, wasBeta=site.was_beta,
                mixingSystemType=site.mixing_type,
                mixingPower=site.mixing_power,
                digester_pH=site.digester_ph,
                pHControl=site.ph_control,
                nh3Mode=site.nh3_mode,
                pretreatment="none",
                finalDewateringCap=site.final_dew_cap,
                chpE=site.chp_eff_pct, chpAvail=site.chp_avail_pct,
            )

        elif config_id == "recup":
            inp = MADInputs(
                psV=site.ps_volume_m3, wasV=site.was_volume_m3,
                psDS=site.ps_ds_tpd,  wasDS=site.was_ds_tpd,
                psTS=site.recup_ps_ts_pct,  wasTS=site.recup_was_ts_pct,
                psVS=site.ps_vs_pct,  wasVS=site.was_vs_pct,
                psN=site.ps_n_pct,    wasN=site.was_n_pct,
                psCap=site.ps_cap, wasCap=site.was_cap,
                psBeta=site.recup_beta_ps, wasBeta=site.recup_beta_was,
                mixingSystemType=site.mixing_type,
                mixingPower=site.mixing_power,
                digester_pH=site.digester_ph,
                pHControl=site.ph_control,
                nh3Mode=site.nh3_mode,
                pretreatment="none",
                finalDewateringCap=site.final_dew_cap,
                chpE=site.chp_eff_pct, chpAvail=site.chp_avail_pct,
            )

        elif config_id == "pre_thp":
            inp = MADInputs(
                psV=site.ps_volume_m3, wasV=site.was_volume_m3,
                psDS=site.ps_ds_tpd,  wasDS=site.was_ds_tpd,
                psTS=site.ps_ts_pct,  wasTS=site.was_ts_pct,
                psVS=site.ps_vs_pct,  wasVS=site.was_vs_pct,
                psN=site.ps_n_pct,    wasN=site.was_n_pct,
                psCap=site.ps_cap, wasCap=site.was_cap,
                psBeta=site.ps_beta, wasBeta=site.was_beta,
                mixingSystemType=site.mixing_type,
                mixingPower=site.mixing_power,
                digester_pH=site.digester_ph,
                pHControl=site.ph_control,
                nh3Mode="thp",   # THP acclimated community
                pretreatment="thp",
                finalDewateringCap=site.final_dew_cap,
                chpE=site.chp_eff_pct, chpAvail=site.chp_avail_pct,
            )


        elif config_id == "optimised_mad":
            # WAS pre-thickening: increase WAS TS% to reduce hydraulic load
            # This achieves adequate WAS HRT without new capital (volume redistribution
            # or gravity belt thickener). Assumes upgraded mixing (draft-tube or staged)
            # to handle higher TS% without mixing efficiency penalty.
            _opt_was_ts = min(site.was_ts_pct * 1.5, 5.5)  # target ~5.5%TS, max 1.5x
            inp = MADInputs(
                psV=site.ps_volume_m3, wasV=site.was_volume_m3,
                psDS=site.ps_ds_tpd,  wasDS=site.was_ds_tpd,
                psTS=site.ps_ts_pct,  wasTS=_opt_was_ts,
                psVS=site.ps_vs_pct,  wasVS=site.was_vs_pct,
                psN=site.ps_n_pct,    wasN=site.was_n_pct,
                psCap=site.ps_cap, wasCap=site.was_cap,
                psBeta=site.ps_beta, wasBeta=site.was_beta,
                mixingSystemType="staged",  # upgraded mixing for higher TS%
                mixingPower=site.mixing_power,
                digester_pH=site.digester_ph,
                pHControl=site.ph_control,
                nh3Mode=site.nh3_mode,
                pretreatment="none",
                finalDewateringCap=site.final_dew_cap,
                chpE=site.chp_eff_pct, chpAvail=site.chp_avail_pct,
            )

        else:  # solidstream
            inp = MADInputs(
                psV=site.ps_volume_m3, wasV=site.was_volume_m3,
                psDS=site.ps_ds_tpd,  wasDS=site.was_ds_tpd,
                psTS=site.ps_ts_pct,  wasTS=site.was_ts_pct,
                psVS=site.ps_vs_pct,  wasVS=site.was_vs_pct,
                psN=site.ps_n_pct,    wasN=site.was_n_pct,
                psCap=site.ps_cap, wasCap=site.was_cap,
                psBeta=site.ps_beta, wasBeta=site.was_beta,
                mixingSystemType=site.mixing_type,
                mixingPower=site.mixing_power,
                digester_pH=site.digester_ph,
                pHControl=site.ph_control,
                nh3Mode="thp",
                pretreatment="solidstream",
                finalDewateringCap=site.final_dew_cap,
                chpE=site.chp_eff_pct, chpAvail=site.chp_avail_pct,
            )

        return run_mad(inp), inp

    except Exception:
        return None, None


def _cake_ds_from_hrt(config_id: ConfigID, hrt_d: float,
                      base_cake_ds_pct: float = 24.0) -> float:
    """
    HRT-aware cake DS (THP model v0.2, calibrated Mangere/Malabar).
    Dewaterability deteriorates through digestion: most loss in first ~10d.
    Mangere 2015 full THP (20d HRT) -> 30% DS confirmed.
    SolidStream (Cambi guarantee) -> 38% DS.
    """
    from math import exp as _e
    if config_id == "solidstream":
        return max(36.0, min(43.0, 42.0 - max(0.0, hrt_d - 10.0) * 0.12))
    if config_id in ("pre_thp", "separate_thp"):
        loss = 16.5 * (1.0 - _e(-0.28 * max(hrt_d, 0)))
        ds = 46.0 - loss
        if config_id == "separate_thp":
            ds += 2.0
        return max(28.0, min(36.0, ds))
    return min(base_cake_ds_pct + 4.0, 28.0)


def _cake_properties(config_id: ConfigID, vsr_pct: float,
                     ds_tpd: float, base_cake_ds_pct: float = 24.0,
                     hrt_d: float = 15.0):
    """
    Compute dewatered cake DS%, wet cake volume, and trucks/day.
    Cake DS varies with THP mode and HRT (saturation model).
    Calibration: Mangere 2015 full THP (20d) -> 30% DS; SolidStream -> 38% DS.
    """
    cake_ds = {"base": base_cake_ds_pct,
               "recup": base_cake_ds_pct + 3.0,
               "separate": base_cake_ds_pct}.get(config_id)
    if cake_ds is None:
        cake_ds = _cake_ds_from_hrt(config_id, hrt_d, base_cake_ds_pct)


    # VS destroyed → DS remaining in cake
    # DS_feed × (1 - VSR × VS_fraction) = DS remaining
    # Simplified: VS fraction of feed ≈ 0.72 (site-specific, use avg)
    vs_fraction = 0.72
    ds_remaining_frac = 1.0 - (vsr_pct / 100.0) * vs_fraction
    ds_remaining_tpd = ds_tpd * ds_remaining_frac

    # Wet cake = DS_remaining / (cake_DS% / 100)
    wet_cake_tpd = ds_remaining_tpd / (cake_ds / 100.0)
    wet_cake_tpy = wet_cake_tpd * 365
    trucks_per_day = wet_cake_tpd / 40.0  # 40t per truck

    return cake_ds, wet_cake_tpd, wet_cake_tpy, trucks_per_day


def _heat_balance(config_id: str, elec_gross_kw: float,
                    ds_total: float, site) -> dict:
    """
    Compute CHP waste heat available vs THP steam + digester heating demand.
    Returns dict with heat budget components in kW.

    Physics:
    - CHP fuel input = elec_gross_kw / (chp_eff/100)
    - CHP heat available = fuel_input × CHP_HEAT_RECOVERY_FRAC
    - THP steam demand = ds_total × THP_STEAM_KW_PER_TDS_PER_DAY (pre_thp/solidstream only)
    - Digester heat demand = ds_total × DIGESTER_HEAT_KW_PER_TDS_PER_DAY
    - SolidStream: hot centrate recycle reduces digester demand
    - If CHP heat >= (steam + digester): self-sufficient, no gas boiler
    - If deficit: supplementary boiler required → Scope 1 + Scope 3 gas emissions

    Source: Cambi conceptual design memo (2026); typical CHP heat recovery literature.
    """
    chp_eff_frac = site.chp_eff_pct / 100.0
    fuel_input_kw = elec_gross_kw / max(chp_eff_frac, 0.01)
    heat_available_kw = fuel_input_kw * CHP_HEAT_RECOVERY_FRAC

    # THP steam demand (only for THP configurations)
    thp_steam_kw = 0.0
    if config_id in ("pre_thp", "solidstream"):
        thp_steam_kw = ds_total * THP_STEAM_KW_PER_TDS_PER_DAY

    # Digester heating demand (all configs)
    digester_heat_gross_kw = ds_total * DIGESTER_HEAT_KW_PER_TDS_PER_DAY

    # SolidStream hot centrate recycle reduces digester heating demand
    centrate_heat_credit_kw = 0.0
    if config_id == "solidstream":
        centrate_heat_credit_kw = ds_total * SOLIDSTREAM_CENTRATE_HEAT_CREDIT_KW_PER_TDS

    digester_heat_net_kw = max(0.0, digester_heat_gross_kw - centrate_heat_credit_kw)

    total_heat_demand_kw = thp_steam_kw + digester_heat_net_kw
    heat_surplus_kw = heat_available_kw - total_heat_demand_kw
    supplementary_boiler_kw = max(0.0, -heat_surplus_kw)
    heat_self_sufficient = heat_surplus_kw >= 0

    return {
        "fuel_input_kw":           fuel_input_kw,
        "heat_available_kw":       heat_available_kw,
        "thp_steam_kw":            thp_steam_kw,
        "digester_heat_gross_kw":  digester_heat_gross_kw,
        "digester_heat_net_kw":    digester_heat_net_kw,
        "centrate_heat_credit_kw": centrate_heat_credit_kw,
        "total_heat_demand_kw":    total_heat_demand_kw,
        "heat_surplus_kw":         heat_surplus_kw,
        "supplementary_boiler_kw": supplementary_boiler_kw,
        "heat_self_sufficient":    heat_self_sufficient,
    }


def _ghg(config_id, biogas_m3_d, elec_net_kw, wet_cake_tpd,
         centrate_n_kg_d, site: ComparisonSiteInputs,
         elec_gross_kw: float = 0.0, polymer_kg_per_tds: float = None):
    """Scope 1/2/3 GHG calculation including heat recovery assessment."""
    # Scope 1: fugitive CH4
    ch4_fugitive_kg_d = (biogas_m3_d * CH4_FRACTION_BIOGAS
                         * CH4_FUGITIVE_FRAC * CH4_DENSITY)
    s1_ch4 = ch4_fugitive_kg_d * GWP_CH4

    # Scope 1: N2O from land application (if Class B → land applied)
    cake_ds_pct = _cake_ds_from_hrt(config_id, 15.0)  # GHG calc: use 15d default
    ds_remaining = site.ps_ds_tpd + site.was_ds_tpd  # simplified
    n_applied_kg_d = ds_remaining * (site.ps_n_pct / 100.0 + site.was_n_pct / 100.0) / 2.0
    n2o_n = n_applied_kg_d * N2O_EF_LAND
    n2o_kg = n2o_n * N2O_MW_RATIO
    s1_n2o = n2o_kg * GWP_N2O

    scope1 = s1_ch4 + s1_n2o

    # Scope 2: grid electricity — CHP availability applied, result in kg CO2e/day
    # elec_net_kw > 0 = net export (credit = negative), < 0 = net import (cost = positive)
    chp_avail_frac = site.chp_avail_pct / 100.0
    if elec_net_kw > 0:
        scope2 = -(elec_net_kw * 24 * chp_avail_frac / 1000
                   * site.grid_intensity_kg_co2e_per_kwh)   # credit
    else:
        scope2 = (abs(elec_net_kw) * 24 * chp_avail_frac / 1000
                  * site.grid_intensity_kg_co2e_per_kwh)

    # Scope 3: transport — scales with actual wet cake volume per config
    transport_t_km = wet_cake_tpd * site.transport_km
    s3_transport = transport_t_km * TRANSPORT_EF

    # Scope 3: polymer upstream — scales with DS load + dewatering type
    if polymer_kg_per_tds is not None and polymer_kg_per_tds > 0:
        # mad_v2 physics polymer demand (already EPS/hydrolysis/tech adjusted)
        poly_kg_d = (site.ps_ds_tpd + site.was_ds_tpd) * polymer_kg_per_tds
    else:
        poly_kg_d = (site.ps_ds_tpd + site.was_ds_tpd) * site.polymer_dose_kg_per_tds
        if config_id == "solidstream":
            poly_kg_d *= 1.5   # higher polymer for hot centrifuge dewatering
        elif config_id == "pre_thp":
            poly_kg_d *= 1.2   # pre-dewatering + final dewatering — two centrifuge stages
    s3_polymer = poly_kg_d * POLYMER_EF

    # Scope 3c: supplementary boiler gas — only if CHP waste heat insufficient
    # Heat balance determines if a gas boiler is needed beyond CHP exhaust recovery
    ds_total = site.ps_ds_tpd + site.was_ds_tpd
    heat = _heat_balance(config_id, elec_gross_kw, ds_total, site)
    supp_kw = heat["supplementary_boiler_kw"]
    # Upstream gas extraction + transport (Scope 3)
    s3_gas_upstream  = supp_kw * 24 / 1000 * NG_UPSTREAM_EF_KG_CO2E_PER_KWH
    # Supplementary boiler combustion (Scope 1 — direct on-site)
    s1_boiler = supp_kw * 24 / 1000 * NG_COMBUSTION_EF_KG_CO2E_PER_KWH
    # Add boiler combustion to Scope 1
    scope1 = scope1 + s1_boiler
    scope3 = s3_transport + s3_polymer + s3_gas_upstream
    # Store breakdown for report use
    _ghg_s3_transport = s3_transport
    _ghg_s3_polymer   = s3_polymer
    net = scope1 + scope2 + scope3

    return (scope1, scope2, scope3, net, s1_ch4, s1_n2o, s3_transport, s3_polymer,
            s3_gas_upstream, s1_boiler, heat)


def _opex(config_id, elec_net_kw, wet_cake_tpy,
          centrate_n_kg_d, ds_total, site: ComparisonSiteInputs,
          base_centrate_n_kg_d: float = 0.0, polymer_kg_per_tds: float = None):
    """Annual OPEX breakdown."""
    # Polymer
    if polymer_kg_per_tds is not None and polymer_kg_per_tds > 0:
        poly_dose = polymer_kg_per_tds   # mad_v2 physics polymer demand
    else:
        poly_dose = site.polymer_dose_kg_per_tds
        if config_id == "solidstream":
            poly_dose *= 1.5
    poly_cost = ds_total * 365 * poly_dose * site.polymer_cost_per_kg

    # Energy net (positive = cost, negative = revenue)
    if elec_net_kw > 0:
        energy_cost = -elec_net_kw * 8760 * (site.chp_avail_pct/100) * site.electricity_sell_per_kwh
    else:
        energy_cost = abs(elec_net_kw) * 8760 * (site.chp_avail_pct/100) * site.electricity_buy_per_kwh

    # Disposal
    disposal_cost = wet_cake_tpy * site.disposal_cost_per_t_wet

    # Transport (included in disposal assumption above — or separate)
    transport_cost = wet_cake_tpy / 365 * site.transport_km * site.transport_cost_per_t_km * 365

    # Sidestream nitrogen impacts
    # Every THP configuration increases centrate NH4-N vs conventional AD.
    # This creates two unavoidable mainstream costs:
    # (1) Extra aeration: delta_N × O2_per_N × kWh_per_O2 × electricity_price
    # (2) Extra alkalinity: delta_N × alk_per_N × lime_cost
    # These are ALWAYS incurred regardless of whether dedicated sidestream
    # treatment is installed. They are currently excluded from most THP
    # screening assessments, leading to overstatement of OPEX savings.
    sidestream_cost = 0.0
    aeration_extra_cost = 0.0
    alkalinity_extra_cost = 0.0

    if config_id in ("pre_thp", "solidstream", "recup"):
        delta_n = max(0.0, centrate_n_kg_d - base_centrate_n_kg_d)
        # ss_pct: is THP-caused N increase large enough to warrant dedicated treatment?
        ss_pct = delta_n / max(site.plant_tkn_kg_per_d, 1) * 100
        aeration_extra_cost = (
            delta_n * 365
            * site.o2_per_kg_n_nitrified
            * site.aeration_kwh_per_kg_o2
            * site.electricity_buy_per_kwh
        )
        alkalinity_extra_cost = (
            delta_n * 365
            * site.alk_per_kg_n
            * site.lime_cost_per_kg
        )

    # Dedicated sidestream treatment: only warranted when THP-caused NH4-N
    # increase exceeds ~500 kg/day — below this, mainstream plant absorbs it
    # (industry rule: dedicated SHARON/ANAMMOX economic above ~500 kg NH4-N/day)
    SIDESTREAM_DEDICATED_THRESHOLD_KG_D = 500.0
    if config_id in ("pre_thp", "solidstream"):
        delta_n_pna = max(0.0, centrate_n_kg_d - base_centrate_n_kg_d)
        if delta_n_pna > SIDESTREAM_DEDICATED_THRESHOLD_KG_D:
            # THP increases centrate N enough for dedicated PN/A to be economic
            sidestream_cost = delta_n_pna * 365 * 4.0
            # Dedicated treatment handles the sidestream fraction
            # Mainstream still handles residual N; costs mostly replaced by sidestream_cost
            aeration_extra_cost   *= 0.20
            alkalinity_extra_cost *= 0.20

    # THP maintenance
    thp_maint = 0.0
    if config_id in ("pre_thp", "solidstream"):
        thp_maint = ds_total * OPEX_THP_MAINTENANCE_PER_TDS_PER_YR
    elif config_id == "recup":
        thp_maint = ds_total * OPEX_RECUP_MAINTENANCE_PER_TDS_PER_YR

    total = poly_cost + energy_cost + disposal_cost + transport_cost + sidestream_cost + thp_maint

    sidestream_total = sidestream_cost + aeration_extra_cost + alkalinity_extra_cost
    total = poly_cost + energy_cost + disposal_cost + transport_cost + sidestream_total + thp_maint

    return {
        "polymer":              poly_cost,
        "energy":               energy_cost,
        "disposal":             disposal_cost + transport_cost,
        "sidestream":           sidestream_cost,
        "aeration_extra":       aeration_extra_cost,
        "alkalinity_extra":     alkalinity_extra_cost,
        "sidestream_total":     sidestream_total,
        "thp_maint":            thp_maint,
        "total":                total,
    }


def _narratives(config_id: ConfigID, cr: ConfigResult,
                base: ConfigResult, site: ComparisonSiteInputs):
    """Plain-language benefits, risks, and recommendation text."""
    benefits, risks = [], []

    if config_id == "base":
        benefits = ["Potentially low capital depending on existing digester configuration",
                    "Lowest operational complexity",
                    "Established, proven operation"]
        risks    = ["No biosolids quality upgrade — Class B only",
                    "Highest wet cake volume and disposal cost",
                    "No resilience against tightening land application regulations",
                    "Lowest energy recovery of all options"]

    elif config_id == "recup":
        uplift = cr.biogas_uplift_pct
        benefits = [f"Biogas uplift ~{uplift:.0f}% vs base case through improved VS loading",
                    "Improved dewatering — marginally drier cake",
                    "Moderate CAPEX compared to THP options",
                    "No change to digester hydraulics"]
        risks    = ["Class B biosolids only — no pathogen upgrade",
                    "Limited VS destruction improvement vs pre-THP or SolidStream",
                    "Higher TS% increases diffusion limitations at TS > 5–6%",
                    "NH3 inhibition risk increases with higher feed TS%"]

    elif config_id == "pre_thp":
        uplift = cr.biogas_uplift_pct
        # Flag if uplift is unexpectedly low — indicates VSmax saturation at this scale
        if uplift < 25:
            uplift_note = (
                f"~{uplift:.0f}% vs base case at this digester scale "
                f"(note: VS destruction near VSmax ceiling — actual uplift at larger "
                f"scale typically 40–50% per literature)"
            )
        else:
            uplift_note = f"~{uplift:.0f}% vs base case (consistent with THP literature)"
        benefits = [f"Highest biogas uplift of all options — {uplift_note}",
                    "Class A pathogen classification — expands market options",
                    "Improved dewatering (~30–35% DS)",
                    "Enables digester volume reduction for same throughput",
                    "Removes stockpiling requirement for Class A compliance"]
        risks    = ["Highest CAPEX of all options",
                    "Higher N mineralisation → larger centrate return load",
                    "Requires sidestream N treatment if plant TKN headroom is limited",
                    "Greater operational complexity — steam system, high-pressure vessels",
                    "Longer construction programme"]

    else:  # solidstream
        benefits = ["Class A equivalent pathogen kill without thermal drying",
                    f"Dewatered cake ≥38% DS — eliminates or greatly reduces drying",
                    f"~{cr.cake_vol_reduction_pct:.0f}% reduction in wet cake volume vs base",
                    f"~{cr.biogas_uplift_pct:.0f}% biogas uplift from COD centrate recycle",
                    "Retrofit of existing digesters — no new digester volume required",
                    "Removes stockpiling requirement for Class A compliance"]
        risks    = ["Minimum 15d HRT required — check digester volume adequacy",
                    "Performance is vendor-estimated (pre-contract) — verify at detailed design",
                    "Higher centrate N load than base case",
                    "Hot centrate (77°C) recycle requires careful process control",
                    "CAPEX lower than pre-THP but still significant"]

    # Recommendation text
    score = cr.weighted_score
    rank  = sorted([c.weighted_score for c in [cr]], reverse=True)
    rec = (
        f"{cr.config_label} achieves a weighted driver score of "
        f"{score:.1f}. "
    )
    if config_id == "base":
        rec += ("The base case is the lowest-risk, lowest-cost option but provides no "
                "pathway to improved biosolids quality or regulatory resilience.")
    elif config_id == "recup":
        rec += ("Recuperative thickening is a moderate-cost upgrade that improves "
                "biogas yield and dewatering without THP capital. Best suited to "
                "plants where biogas uplift is the primary driver and Class B "
                "biosolids remain acceptable.")
    elif config_id == "pre_thp":
        rec += ("Pre-digestion THP delivers the highest energy uplift and Class A "
                "biosolids. Recommended where land application regulation is tightening "
                "or where new digester capacity is planned and THP can be sized in.")
    else:
        rec += ("SolidStream is the recommended retrofit pathway for existing AD plants "
                "where dewatering performance and pathogen compliance are primary drivers "
                "and the existing digester volume is adequate (HRT ≥15d). "
                "Vendor performance guarantee required before financial commitment.")

    cr.key_benefits = benefits
    cr.key_risks    = risks
    cr.recommendation_text = rec
    return cr


# ── Raw score computation ──────────────────────────────────────────────────

def _raw_scores(configs: Dict[ConfigID, ConfigResult]) -> Dict[ConfigID, ConfigResult]:
    """
    Assign raw scores for each driver — higher always means better performance.
    Scores are 1–4 based on rank among included configs.
    """
    included = {k: v for k, v in configs.items() if v.included}
    n = len(included)

    # For each driver, collect raw metric values, rank them
    driver_metrics = {
        "energy":      {k: v.biogas_m3_per_d for k, v in included.items()},
        "biosolids":   {k: 4 if v.class_a_achieved else 1 for k, v in included.items()},
        "dewatering":  {k: v.cake_ds_pct for k, v in included.items()},
        "return_load": {k: v.centrate_nh4_kg_per_d for k, v in included.items()},
        "carbon":      {k: v.net_ghg_kg_co2e_per_d for k, v in included.items()},
        "opex":        {k: v.opex_total_per_yr for k, v in included.items()},
        "capex":       {k: v.capex_mid_m for k, v in included.items()},
        "headroom":    {k: v.ps_srt_headroom_d + v.was_srt_headroom_d
                       for k, v in included.items()},
    }

    for driver, metrics in driver_metrics.items():
        higher_better = DRIVER_HIGHER_IS_BETTER[driver]
        sorted_ids = sorted(metrics.keys(),
                            key=lambda k: metrics[k],
                            reverse=higher_better)
        for rank, cfg_id in enumerate(sorted_ids, 1):
            # rank 1 = best (highest score), rank n = worst
            score = n - rank + 1   # n for best, 1 for worst
            included[cfg_id].driver_scores[driver] = score
            included[cfg_id].driver_raw[driver] = metrics[cfg_id]

    return configs


def _weighted_totals(configs: Dict[ConfigID, ConfigResult],
                     weights: Dict[str, int]) -> Dict[ConfigID, ConfigResult]:
    """Compute weighted total score for each config."""
    included = {k: v for k, v in configs.items() if v.included}
    total_weight = sum(weights.get(d, 1) for d in DRIVER_IDS)

    for cfg_id, cr in included.items():
        wt = sum(cr.driver_scores.get(d, 1) * weights.get(d, 1)
                 for d in DRIVER_IDS)
        # Per-driver rank score runs 1..n_included (best = n_included), so the
        # maximum achievable weighted total is total_weight * n_included. Scale by
        # the ACTUAL included count, not a hardcoded 4 — with 7 configs the old
        # "* 4" pushed scores past 100 (e.g. "133/100" in the exec summary).
        n_included = len(included)
        denom = total_weight * n_included
        cr.weighted_score = round(wt / denom * 100, 1) if denom else 0.0  # 0–100

    return configs


# ── Main entry point ────────────────────────────────────────────────────────

def run_comparison(
    site: ComparisonSiteInputs,
    driver_weights: Dict[str, int] = None,
    configs_to_run: List[ConfigID] = None,
) -> ComparisonResult:
    """
    Run the four-configuration comparison.

    Parameters
    ----------
    site           : ComparisonSiteInputs
    driver_weights : dict of driver_id → weight (1–5). Defaults to DEFAULT_WEIGHTS.
    configs_to_run : list of ConfigIDs to include. Defaults to all four.

    Returns
    -------
    ComparisonResult
    """
    if driver_weights is None:
        # Apply scale-adjusted weights if no explicit weights provided
        ds_total_init = site.ps_ds_tpd + site.was_ds_tpd
        driver_weights = scale_adjusted_weights(ds_total_init, DEFAULT_WEIGHTS)
    if configs_to_run is None:
        configs_to_run = ALL_CONFIGS.copy()

    configs: Dict[ConfigID, ConfigResult] = {}
    base_result = None   # keep reference for delta calculations

    for config_id in ALL_CONFIGS:
        included = config_id in configs_to_run
        cr = ConfigResult(
            config_id=config_id,
            config_label=CONFIG_LABELS_SHORT[config_id],
            included=included,
        )

        if not included:
            configs[config_id] = cr
            continue

        # ── Run MAD engine ──────────────────────────────────────────────────
        mad_result, mad_inputs = _run_mad_config(site, config_id)
        cr.mad_result = mad_result
        cr.mad_status = mad_result.status if mad_result else "ERROR"

        if mad_result:
            cr.biogas_m3_per_d = mad_result.biogas_m3_per_d
            cr.biogas_gj_per_d = mad_result.biogas_GJ_per_d
            cr.elec_gross_kw   = mad_result.elecGross_kW
            cr.elec_net_kw     = mad_result.netElec_kW
            cr.elec_annual_mwh = (mad_result.netElec_kW * 8760
                                  * site.chp_avail_pct / 100 / 1000)
            cr.centrate_nh4_kg_per_d = mad_result.centrate_N_kg_per_d
            cr.centrate_pct_of_plant_tkn = (
                mad_result.centrate_N_kg_per_d
                / max(site.plant_tkn_kg_per_d, 1) * 100)
            cr.sidestream_treatment_reqd = cr.centrate_pct_of_plant_tkn > 10.0

            # VSR — weighted average of PS and WAS
            cr.vsr_pct = (
                mad_result.ps.VS_destruction_pct * 0.55
                + mad_result.was.VS_destruction_pct * 0.45
            )

            cr.ps_vsr_pct  = mad_result.ps.VS_destruction_pct
            cr.was_vsr_pct = mad_result.was.VS_destruction_pct
            # HRT/SRT headroom
            cr.hrt_ps_d  = mad_result.ps.HRT_nominal_d
            cr.hrt_was_d = mad_result.was.HRT_nominal_d
            cr.ps_srt_headroom_d  = max(0, mad_result.ps.SRT_eff_d
                                        - mad_result.feasibility.minStableSRT_d)
            cr.was_srt_headroom_d = max(0, mad_result.was.SRT_eff_d
                                        - mad_result.feasibility.minStableSRT_d)
            cr.throughput_uplift_pct = min(
                cr.ps_srt_headroom_d / max(cr.hrt_ps_d, 1) * 100, 30.0)

        # ── Dewatering / cake ──────────────────────────────────────────────
        ds_total = site.ps_ds_tpd + site.was_ds_tpd
        _v2res = getattr(mad_result, "_v2", None)
        if _v2res is not None:
            # mad_v2 cutover: cake DS, wet cake, EPS and polymer demand from the
            # physics dewatering model (EPS water-binding + hydrolysis effects).
            _dew = _v2res.dewatering
            cr.cake_ds_pct         = _dew.cake_ds_pct
            cr.wet_cake_t_per_day  = _dew.wet_cake_tpd
            cr.wet_cake_t_per_year = _dew.wet_cake_tpy
            cr.trucks_per_day      = _dew.wet_cake_tpd / 40.0
            cr.eps_factor          = _dew.eps_factor
            cr.polymer_kg_per_tds  = _dew.polymer_kg_per_tds
        else:
            _hrt_for_cake = getattr(cr, "hrt_was_d",
                                    getattr(cr, "hrt_ps_d", 15.0))
            cake_ds, wet_tpd, wet_tpy, trucks = _cake_properties(
                config_id, cr.vsr_pct, ds_total, hrt_d=_hrt_for_cake)
            cr.cake_ds_pct         = cake_ds
            cr.wet_cake_t_per_day  = wet_tpd
            cr.wet_cake_t_per_year = wet_tpy
            cr.trucks_per_day      = trucks

        # Hydrolysis factor, OLR, controlling constraint, complexity, reference count
        try:
            from tier1_data import OPERATIONAL_COMPLEXITY, THP_CONFIG_LIBRARY
        except ImportError:
            try:
                from engine.tier1_data import OPERATIONAL_COMPLEXITY, THP_CONFIG_LIBRARY
            except ImportError:
                OPERATIONAL_COMPLEXITY = {}; THP_CONFIG_LIBRARY = {}

        _oc = OPERATIONAL_COMPLEXITY.get(config_id, {})
        cr.complexity_score = _oc.get("score", 0)
        cr.complexity_label = _oc.get("label", "")

        _ref_map = {
            "base":         ("10,000+",  "very_high"),
            "recup":        ("500+",     "high"),
            "pre_thp":      ("100+",     "high"),
            "solidstream":  ("5-10",     "medium"),
            "separate":     ("10-30",    "medium"),
            "separate_thp": ("3-8",      "medium"),
            "optimised_mad":("100+",     "high"),
        }
        cr.reference_count, cr.reference_confidence = _ref_map.get(
            config_id, ("unknown", "low"))

        # Hydrolysis factor, OLR and controlling constraint (unconditional)
        # Operational complexity and reference count
        try:
            from tier1_data import OPERATIONAL_COMPLEXITY, THP_CONFIG_LIBRARY
        except ImportError:
            from engine.tier1_data import OPERATIONAL_COMPLEXITY, THP_CONFIG_LIBRARY
        _oc = OPERATIONAL_COMPLEXITY.get(config_id, {"score":3,"label":"Moderate","notes":""})
        cr.complexity_score = _oc["score"]
        cr.complexity_label = _oc["label"]
        _thp_key = {"pre_thp":"full_thp","solidstream":"solidstream",
                    "separate_thp":"was_only","base":"none","recup":"none",
                    "separate":"none","optimised_mad":"none"}.get(config_id,"none")
        _tcfg = THP_CONFIG_LIBRARY.get(_thp_key, {})
        cr.n_references  = _tcfg.get("n_references", 10000 if config_id=="base" else 0)
        cr.maturity_label= _tcfg.get("maturity", "Conventional MAD — universal reference base"
                                      if config_id=="base" else "See THP configuration library")

        # Hydrolysis factor: from the physics engine when mad_v2 produced this
        # config (item 3); otherwise fall back to the hardcoded map for mad.py.
        if getattr(mad_result, "_v2", None) is not None and \
                getattr(mad_result, "hydrolysis_factor", None) is not None:
            cr.hydrolysis_factor = mad_result.hydrolysis_factor
            cr.hydrolysis_label = mad_result.hydrolysis_label
        else:
            _hf_map = {
                "base":         (0.0,  "Conventional MAD — WAS hydrolysis rate-limiting"),
                "recup":        (0.1,  "Recuperative thickening — marginal hydrolysis improvement"),
                "pre_thp":      (1.0,  "Full THP — hydrolysis barrier removed"),
                "solidstream":  (0.88, "WAS-only THP — secondary stream hydrolysed"),
                "separate":     (0.0,  "Separate PS/WAS — architecture benefit only"),
                "separate_thp": (0.88, "Separate+THP — WAS hydrolysed"),
                "optimised_mad":(0.1,  "Optimised MAD — thickening only, no hydrolysis change"),
            }
            cr.hydrolysis_factor, cr.hydrolysis_label = _hf_map.get(
                config_id, (0.0, "unknown"))
        _vs_total_hf = (site.ps_ds_tpd * site.ps_vs_pct/100
                        + site.was_ds_tpd * site.was_vs_pct/100)
        _vol_total_hf = site.ps_volume_m3 + site.was_volume_m3
        cr.olr_kg_vs_m3_d = round(_vs_total_hf * 1000 / max(_vol_total_hf, 1), 2)
        _olr_limit_hf = 6.0 if config_id in ("pre_thp","solidstream","separate_thp") else 3.0
        cr.olr_flag = ("above limit ⚠" if cr.olr_kg_vs_m3_d > _olr_limit_hf
                       else f"within limit ({_olr_limit_hf:.0f} kgVS/m\u00b3/d max)")
        _hrt_was_hf = getattr(cr, "hrt_was_d", 0.0)
        if _hrt_was_hf > 0 and _hrt_was_hf < 15.0:
            cr.controlling_constraint = f"WAS HRT ({_hrt_was_hf:.1f}d < 15d)"
        elif cr.olr_kg_vs_m3_d > _olr_limit_hf:
            cr.controlling_constraint = f"OLR ({cr.olr_kg_vs_m3_d:.2f} > {_olr_limit_hf:.0f})"
        elif cr.hydrolysis_factor < 0.3:
            cr.controlling_constraint = "WAS hydrolysis rate-limiting"
        else:
            cr.controlling_constraint = "architecture opportunity"

        # ── Pathogen class ─────────────────────────────────────────────────
        if config_id in ("pre_thp", "solidstream"):
            cr.pathogen_class   = "Class A"
            cr.class_a_achieved = True
            cr.hygienisation_note = (
                "THP operates at 150–165°C for ≥20 min (pre-THP) or "
                "145–165°C / 6 bar for 40 min (SolidStream). "
                "Sterilisation-level pathogen kill — Class A equivalent. "
                "Jurisdiction-specific regulatory acceptance required."
            )
        else:
            cr.pathogen_class   = "Class B"
            cr.class_a_achieved = False
            cr.hygienisation_note = (
                "Conventional mesophilic digestion (35–37°C) achieves "
                "Class B pathogen reduction only."
            )

        # ── GHG ───────────────────────────────────────────────────────────
        (s1, s2, s3, net, s1_ch4, s1_n2o, s3_transport, s3_polymer,
         s3_gas_upstream, s1_boiler, heat_bal) = _ghg(
            config_id, cr.biogas_m3_per_d, cr.elec_net_kw,
            cr.wet_cake_t_per_day, cr.centrate_nh4_kg_per_d, site,
            elec_gross_kw=cr.elec_gross_kw,
            polymer_kg_per_tds=(cr.polymer_kg_per_tds or None))
        cr.scope1_kg_co2e_per_d  = s1
        cr.scope1_ch4_kg_co2e_per_d = s1_ch4
        cr.scope1_n2o_kg_co2e_per_d = s1_n2o
        cr.scope2_kg_co2e_per_d  = s2
        cr.scope3_kg_co2e_per_d  = s3
        cr.scope3_transport_kg_co2e_per_d    = s3_transport
        cr.scope3_polymer_kg_co2e_per_d      = s3_polymer
        cr.scope3_gas_upstream_kg_co2e_per_d = s3_gas_upstream
        cr.scope1_boiler_kg_co2e_per_d       = s1_boiler
        cr.heat_self_sufficient = heat_bal['heat_self_sufficient']
        cr.heat_surplus_kw      = heat_bal['heat_surplus_kw']
        cr.thp_steam_demand_kw  = heat_bal['thp_steam_kw']
        cr.net_ghg_kg_co2e_per_d = net
        cr.net_ghg_t_co2e_per_yr = net * 365 / 1000

        # ── OPEX ──────────────────────────────────────────────────────────
        _base_centrate = base_result.centrate_nh4_kg_per_d if base_result else 0.0
        opex = _opex(config_id, cr.elec_net_kw, cr.wet_cake_t_per_year,
                     cr.centrate_nh4_kg_per_d, ds_total, site,
                     base_centrate_n_kg_d=_base_centrate,
                     polymer_kg_per_tds=(cr.polymer_kg_per_tds or None))
        cr.opex_polymer_per_yr                = opex["polymer"]
        cr.opex_energy_net_per_yr             = opex["energy"]
        cr.opex_disposal_per_yr               = opex["disposal"]
        cr.opex_sidestream_per_yr             = opex["sidestream"]
        cr.opex_sidestream_aeration_per_yr    = opex["aeration_extra"]
        cr.opex_sidestream_alkalinity_per_yr  = opex["alkalinity_extra"]
        cr.opex_sidestream_total_impact_per_yr= opex["sidestream_total"]
        cr.opex_thp_maintenance_per_yr        = opex["thp_maint"]
        cr.opex_total_per_yr                  = opex["total"]

        # ── CAPEX ─────────────────────────────────────────────────────────
        capex_ref = CAPEX_DATA[config_id]
        tds = ds_total
        cr.capex_low_m          = capex_ref["low"]
        cr.capex_high_m         = capex_ref["high"]
        cr.capex_mid_m          = capex_ref["mid"]
        cr.capex_note           = capex_ref["note"]
        cr.capex_scope_summary  = capex_ref.get("scope_summary", "")
        cr.equipment_list       = capex_ref.get("equipment", capex_ref.get("items", []))

        configs[config_id] = cr

        if config_id == "base":
            base_result = cr

    # ── Separate digestion configs (using dedicated engine) ──────────────────
    for sep_id in ("separate", "separate_thp"):
        if sep_id not in configs_to_run:
            continue
        try:
            from engine.separate_digestion import run_separate_analysis
        except ImportError:
            try:
                import sys as _sys3
                _sys3.path.insert(0, "/mnt/user-data/outputs")
                from separate_digestion import run_separate_analysis
            except ImportError:
                continue

        # Determine THP mode for separate_thp
        sep_mode = "separate"  # both configs use separate digestion mode
        # For separate_thp: THP added on WAS stream provides Class A
        base_bg  = configs["base"].biogas_m3_per_d if "base" in configs else 0.0

        try:
            sr = run_separate_analysis(
                ps_ds_tpd    = site.ps_ds_tpd,
                was_ds_tpd   = site.was_ds_tpd,
                ps_ts_pct    = site.ps_ts_pct,
                was_ts_pct   = site.was_ts_pct,
                ps_vs_pct    = site.ps_vs_pct,
                was_vs_pct   = site.was_vs_pct,
                ps_volume_m3 = site.ps_volume_m3,
                was_volume_m3= site.was_volume_m3,
                mode         = sep_mode,
                reference_bg = base_bg,
            )
        except Exception:
            continue  # silently skip if separate engine fails

        capex_ref = CAPEX_DATA.get(sep_id, {"low":2.0,"high":5.0,"mid":3.5,
                                             "note":"Separate digestion scope.",
                                             "scope_summary":"Separate PS/WAS digestion.",
                                             "items":[],
                                             "equipment":[]})
        ds_total = site.ps_ds_tpd + site.was_ds_tpd

        # Class A achieved only for separate_thp (THP provides pathogen kill)
        class_a = (sep_id == "separate_thp")

        # Estimate cake: PS stream DS × (1-VSR/100) / (cake_ds%), WAS similar
        ps_vsr = sr.ps.vsr_pct / 100
        was_vsr= sr.was.vsr_pct / 100
        ps_cake= (site.ps_ds_tpd * site.ps_vs_pct/100 * (1-ps_vsr)
                  + site.ps_ds_tpd * (1-site.ps_vs_pct/100)) / (0.28 if sep_id=="separate_thp" else 0.22)
        was_cake=(site.was_ds_tpd * site.was_vs_pct/100 * (1-was_vsr)
                  + site.was_ds_tpd * (1-site.was_vs_pct/100)) / (0.38 if sep_id=="separate_thp" else 0.22)
        cake_tpd = ps_cake + was_cake
        # HRT-aware cake DS for separate configs
        _sep_hrt = getattr(sr, "sep_was_hrt", was_hrt if "was_hrt" in dir() else 15.0)
        cake_ds = _cake_ds_from_hrt(sep_id, _sep_hrt)

        # Centrate N — approximate (no THP hydrolysis, similar to base)
        centrate_n = configs["base"].centrate_nh4_kg_per_d if "base" in configs else 0.0

        # OPEX — disposal saves from cake reduction, energy credit from higher biogas
        base_cr_sep = configs.get("base")
        base_disposal = base_cr_sep.opex_disposal_per_yr if base_cr_sep else 0.0
        base_total   = base_cr_sep.opex_total_per_yr     if base_cr_sep else 0.0
        disposal_save = (base_cr_sep.wet_cake_t_per_day - cake_tpd) * 365 * site.disposal_cost_per_t_wet if base_cr_sep else 0.0
        energy_rev   = sr.sep_elec_kw * 8760 * site.chp_avail_pct/100 * site.electricity_sell_per_kwh
        base_energy  = base_cr_sep.opex_energy_net_per_yr if base_cr_sep else 0.0
        energy_delta = energy_rev - (-base_energy)  # improvement vs base
        maint_add    = (1500 * ds_total) if sep_id=="separate_thp" else (200 * ds_total)
        opex_total   = base_total - disposal_save - energy_delta + maint_add

        # Scope 1 GHG — approximate (no change to fugitive vs base, land app similar)
        ghg_day = base_cr_sep.net_ghg_kg_co2e_per_d if base_cr_sep else 0.0
        ghg_yr  = base_cr_sep.net_ghg_t_co2e_per_yr if base_cr_sep else 0.0

        # Headroom — separate digestion optimises HRT, so headroom improves significantly
        ps_hrt  = sr.ps.hrt_days
        was_hrt = sr.was.hrt_days
        ps_head  = max(0, ps_hrt  - 15.0)
        was_head = max(0, was_hrt - 15.0)

        class_a_txt = "Class A pathogen classification, " if class_a else ""
        cr_sep = ConfigResult(
            config_id            = sep_id,
            config_label         = CONFIG_LABELS_SHORT.get(sep_id, sep_id),
            included             = True,
            biogas_m3_per_d      = round(sr.sep_biogas),
            biogas_gj_per_d      = round(sr.sep_biogas * 0.63 * 35.8 / 1000, 1),
            biogas_uplift_pct    = round(sr.biogas_uplift_pct, 1),
            elec_gross_kw        = round(sr.sep_elec_kw),
            elec_net_kw          = round(sr.sep_elec_kw * 0.95),
            elec_annual_mwh      = round(sr.sep_elec_kw * 8760 * site.chp_avail_pct/100 / 1000),
            wet_cake_t_per_day   = round(cake_tpd, 1),
            cake_ds_pct          = cake_ds,
            vsr_pct              = round(
                (sr.sep_ps_vsr_pct * site.ps_ds_tpd + sr.sep_was_vsr_pct * site.was_ds_tpd)
                / ds_total, 1),
            ps_vsr_pct           = round(sr.sep_ps_vsr_pct, 1),
            was_vsr_pct          = round(sr.sep_was_vsr_pct, 1),
            class_a_achieved     = class_a,
            pathogen_class       = "Class A" if class_a else "Class B",
            centrate_nh4_kg_per_d= round(centrate_n),
            hrt_ps_d             = round(ps_hrt, 1),
            hrt_was_d            = round(was_hrt, 1),
            hydrolysis_factor    = 0.88 if sep_id == "separate_thp" else 0.0,
            hydrolysis_label     = ("Separate+THP — WAS stream hydrolysed"
                                    if sep_id == "separate_thp"
                                    else "Separate PS/WAS — architecture benefit only"),
            olr_kg_vs_m3_d       = round((site.ps_ds_tpd * site.ps_vs_pct/100
                                          + site.was_ds_tpd * site.was_vs_pct/100)
                                         * 1000 / max(site.ps_volume_m3 + site.was_volume_m3, 1), 2),
            olr_flag             = ("within limit (3 max)" if
                                    (site.ps_ds_tpd * site.ps_vs_pct/100
                                     + site.was_ds_tpd * site.was_vs_pct/100)
                                    * 1000 / max(site.ps_volume_m3 + site.was_volume_m3, 1) <= 3.0
                                    else "above limit ⚠"),
            controlling_constraint=("WAS HRT — below 15d" if was_hrt < 15.0
                                    else "architecture opportunity"),
            complexity_score    = {"separate":3,"separate_thp":7}.get(sep_id,3),
            complexity_label    = {"separate":"Low-Moderate","separate_thp":"High"}.get(sep_id,"Low-Moderate"),
            reference_count     = {"separate":"10-30","separate_thp":"3-8"}.get(sep_id,"10-30"),
            reference_confidence= {"separate":"medium","separate_thp":"medium"}.get(sep_id,"medium"),
            scope1_kg_co2e_per_d = base_cr_sep.scope1_kg_co2e_per_d if base_cr_sep else 0,
            scope2_kg_co2e_per_d = base_cr_sep.scope2_kg_co2e_per_d if base_cr_sep else 0,
            scope3_kg_co2e_per_d = base_cr_sep.scope3_kg_co2e_per_d if base_cr_sep else 0,
            net_ghg_kg_co2e_per_d= round(ghg_day),
            net_ghg_t_co2e_per_yr= round(ghg_yr, 1),
            opex_disposal_per_yr = round(base_disposal - disposal_save),
            opex_energy_net_per_yr= round(-(energy_rev)),
            opex_total_per_yr    = round(opex_total),
            opex_delta_vs_base_per_yr     = round(opex_total - base_total),
            opex_delta_whole_plant_per_yr = round(opex_total - base_total),
            capex_low_m          = capex_ref["low"],
            capex_high_m         = capex_ref["high"],
            capex_mid_m          = capex_ref["mid"],
            capex_note           = capex_ref.get("note", ""),
            capex_scope_summary  = capex_ref.get("scope_summary", ""),
            equipment_list       = capex_ref.get("equipment", []),
            ps_srt_headroom_d    = ps_head,
            was_srt_headroom_d   = was_head,
            recommendation_text  = (
                f"{CONFIG_LABELS_SHORT[sep_id]} achieves "
                f"+{sr.biogas_uplift_pct:.1f}% biogas uplift vs blended baseline, "
                f"{'Class A pathogen classification, ' if class_a else ''}"
                f"PS HRT {ps_hrt:.1f}d / WAS HRT {was_hrt:.1f}d "
                f"(optimised per stream), "
                f"and {cake_ds:.0f}%DS dewatered cake at {ds_total:.0f} tDS/day."
            ),
        )
        configs[sep_id] = cr_sep

    # ── Biogas uplift vs base ──────────────────────────────────────────────
    base_biogas = configs.get("base", ConfigResult()).biogas_m3_per_d or 1.0
    base_cake   = configs.get("base", ConfigResult()).wet_cake_t_per_day or 1.0
    for cfg_id, cr in configs.items():
        if cr.included and base_result:
            cr.biogas_uplift_pct = (cr.biogas_m3_per_d - base_biogas) / base_biogas * 100
            cr.cake_vol_reduction_pct = (base_cake - cr.wet_cake_t_per_day) / base_cake * 100
            cr.opex_delta_vs_base_per_yr = (
                cr.opex_total_per_yr - base_result.opex_total_per_yr)
        # Whole-plant delta: subtract the BASE sidestream impacts
        # (base already includes its own aeration/alkalinity cost)
        # then add back THIS config's sidestream impacts vs base
        base_ss_impact = base_result.opex_sidestream_total_impact_per_yr
        cr.opex_delta_whole_plant_per_yr = (
            cr.opex_total_per_yr - base_result.opex_total_per_yr
            # The sidestream costs are already included in opex_total;
            # delta_whole_plant IS the true net saving including sidestream
        )

    # ── Scoring ────────────────────────────────────────────────────────────
    configs = _raw_scores(configs)
    configs = _weighted_totals(configs, driver_weights)

    # ── Narratives ─────────────────────────────────────────────────────────
    base_cr = configs.get("base", ConfigResult())
    for cfg_id, cr in configs.items():
        if cr.included:
            configs[cfg_id] = _narratives(cfg_id, cr, base_cr, site)

    # ── Winner — with tie detection ─────────────────────────────────────────
    included_scored = [(k, v.weighted_score) for k, v in configs.items() if v.included]
    if not included_scored:
        winner_id    = None
        winner_label = ""
        is_tie       = False
        tie_ids      = []
    else:
        top_score  = max(s for _, s in included_scored)
        # Tie threshold: within 5 points (out of 100) — screening-grade margin
        tie_ids    = [k for k, s in included_scored if abs(s - top_score) <= 5.0]
        is_tie     = len(tie_ids) > 1
        winner_id  = max(tie_ids, key=lambda k: configs[k].weighted_score)
        # highest-scoring among the tied set (not first in config order); the
        # report still flags the tie via is_tie / tie_ids
        winner_label = CONFIG_LABELS_SHORT.get(winner_id, "") if winner_id else ""

    # Store tie info on result for report use
    # (attached to ComparisonResult below)

    # ── Executive summary ──────────────────────────────────────────────────
    if winner_id:
        wc = configs[winner_id]
        if is_tie:
            tie_labels = " and ".join(CONFIG_LABELS_SHORT.get(k,"") for k in tie_ids)
            exec_summary = (
                f"<b>Effectively tied:</b> {tie_labels} both achieve a weighted score of "
                f"<b>{top_score:.0f}/100</b> under the current driver weightings. "
                "A change in any single driver weighting could shift the recommendation. "
                "The configurations are differentiated below — review the key risks and benefits "
                "for each before making a decision, and consider adjusting driver weightings "
                "to reflect your specific project priorities."
            )
        elif winner_id == "solidstream":
            exec_summary = (
                f"Based on the configured driver weightings, "
                f"<b>{winner_label}</b> achieves the highest weighted score "
                f"({wc.weighted_score:.0f}/100). "
                "SolidStream delivers the best overall balance of dewatering "
                "performance, biosolids quality, and operating cost reduction. "
                "The minimum 15d HRT requirement should be confirmed before "
                "proceeding to detailed design."
            )
        elif winner_id == "pre_thp":
            exec_summary = (
                f"Based on the configured driver weightings, "
                f"<b>{winner_label}</b> achieves the highest weighted score "
                f"({wc.weighted_score:.0f}/100). "
                "Pre-digestion THP delivers the highest energy uplift and "
                "Class A biosolids. Recommended where land application regulation "
                "is tightening or where new digester capacity is planned."
            )
        elif winner_id == "recup":
            exec_summary = (
                f"Based on the configured driver weightings, "
                f"<b>{winner_label}</b> achieves the highest weighted score "
                f"({wc.weighted_score:.0f}/100). "
                "Recuperative thickening offers the best risk-adjusted outcome "
                "at this site — meaningful biogas uplift at moderate CAPEX "
                "without the complexity of THP."
            )
        else:
            exec_summary = (
                f"Based on the configured driver weightings, "
                f"<b>{winner_label}</b> (Base Case) achieves the highest weighted score "
                f"({wc.weighted_score:.0f}/100). "
                "The base case performs best against the current driver mix. "
                "Review driver weightings if regulatory or quality drivers "
                "are expected to tighten."
            )
    else:
        exec_summary = "No configurations included — check selection."
        is_tie = False
        tie_ids = []

    return ComparisonResult(
        configs=configs,
        included_ids=[k for k, v in configs.items() if v.included],
        driver_weights=driver_weights,
        winner_id=winner_id,
        winner_label=winner_label,
        is_tie=is_tie,
        tie_ids=tie_ids,
        executive_summary=exec_summary,
        site=site,
    )
