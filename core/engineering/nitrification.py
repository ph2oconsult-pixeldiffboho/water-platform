"""
core/engineering/nitrification.py

Nitrification sludge-age (aerobic SRT) check
============================================

Suspended-growth nitrification is only stable when the aerobic sludge age is
longer than the nitrifiers' minimum (washout) sludge age, with a design margin.

    mu_net  = mu_max(T) × NH4 / (K_N + NH4) × DO / (K_O + DO) − b(T)
    SRT_min = 1 / mu_net                       (aerobic days)
    safety factor = aerobic SRT / SRT_min

Default kinetics are the ammonia-oxidiser values tabulated in Metcalf & Eddy,
Wastewater Engineering, 5th Ed. (2014), Chapter 8:
    mu_max,20 = 0.90 /d   theta 1.072
    b_20      = 0.17 /d   theta 1.029
    K_N       = 0.50 mg N/L
    K_O       = 0.50 mg O2/L
The decay coefficient and both temperature factors match Melcer et al. (WERF);
mu_max and the half-saturation values should be confirmed against the source or
site data before detailed design — mu_max in particular varies widely between
plants. All are overridable through NitrifierKinetics.

The check treats the aerobic zone as one mixed tank at the effluent ammonia. A
staged (plug-flow) aerobic zone holds higher ammonia in its first tanks, so it
nitrifies at a somewhat shorter sludge age than this predicts. Cross-check,
December 2026: an ASM1 simulation of a seven-zone MLE with a layered settler
(Breakpoint Core, BSM1 kinetics, 15 °C) reached 1.8 mg/L at 4.8 d aerobic and
0.9 mg/L at 5.3 d, against the 5.2 d minimum this module gives for 1 mg/L.

A design safety factor of 1.5 (peak-to-average TKN load) is the conventional
minimum; below 1.0 suspended-growth nitrifiers wash out.

Pure functions — no I/O, no Streamlit.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

DESIGN_SAFETY_FACTOR = 1.5

NIT_ADEQUATE     = "Adequate"
NIT_MARGINAL     = "Marginal"
NIT_INSUFFICIENT = "Insufficient"
NIT_UNACHIEVABLE = "Unachievable"   # target cannot be met at any sludge age


@dataclass(frozen=True)
class NitrifierKinetics:
    mu_max_20: float = 0.90     # /d
    b_20:      float = 0.17     # /d
    k_nh4:     float = 0.50     # mg N/L
    k_o:       float = 0.50     # mg O2/L
    theta_mu:  float = 1.072
    theta_b:   float = 1.029


DEFAULT_KINETICS = NitrifierKinetics()

# The autotroph set of the IWA benchmark model BSM1 (ASM1), defined at 15 °C:
# mu_A 0.5 /d, b_A 0.05 /d, K_NH 1.0 mg N/L, K_OA 0.4 mg O2/L. Carried here at 15 °C with the
# same temperature factors as the default set. It is the slower-growing of the two
# sets at design temperatures and is reported beside the default as a range.
BSM1_KINETICS = NitrifierKinetics(
    mu_max_20=0.5 * 1.072 ** 5, b_20=0.05 * 1.029 ** 5, k_nh4=1.0, k_o=0.4,
)


def min_aerobic_srt_range(temperature_c: float, effluent_nh4_mg_l: float, do_mg_l: float = 2.0):
    """(default kinetics, BSM1 kinetics) minimum aerobic sludge ages, days — report both."""
    return (min_aerobic_srt_days(temperature_c, effluent_nh4_mg_l, do_mg_l, DEFAULT_KINETICS),
            min_aerobic_srt_days(temperature_c, effluent_nh4_mg_l, do_mg_l, BSM1_KINETICS))


def effluent_nh4_at_srt(
    aerobic_srt_days: float, temperature_c: float, do_mg_l: float = 2.0,
    kinetics: "NitrifierKinetics" = None,
) -> float:
    """
    Steady effluent ammonia (mg N/L) a single mixed aerobic tank holds at this
    aerobic sludge age:  NH4 = K_N × (1/SRT + b) / (mu × f_DO − (1/SRT + b)).
    Returns float('inf') at or below the washout sludge age. Conservative for a
    staged aerobic zone (see the module note).
    """
    k = kinetics or DEFAULT_KINETICS
    if aerobic_srt_days <= 0:
        return float("inf")
    mu = k.mu_max_20 * k.theta_mu ** (temperature_c - 20.0)
    b  = k.b_20 * k.theta_b ** (temperature_c - 20.0)
    need = 1.0 / aerobic_srt_days + b
    room = mu * do_mg_l / (k.k_o + do_mg_l) - need
    return k.k_nh4 * need / room if room > 1e-9 else float("inf")


def min_aerobic_srt_days(
    temperature_c: float,
    effluent_nh4_mg_l: float,
    do_mg_l: float = 2.0,
    kinetics: NitrifierKinetics = DEFAULT_KINETICS,
) -> float:
    """
    Minimum aerobic sludge age (days) to hold nitrifiers at the given effluent
    ammonia, temperature and dissolved oxygen. Returns float('inf') when net
    growth is not positive, i.e. the target cannot be met at any sludge age.
    """
    k = kinetics
    nh4 = max(0.0, effluent_nh4_mg_l)
    do  = max(0.0, do_mg_l)
    mu  = k.mu_max_20 * k.theta_mu ** (temperature_c - 20.0)
    b   = k.b_20 * k.theta_b ** (temperature_c - 20.0)
    net = mu * nh4 / (k.k_nh4 + nh4) * do / (k.k_o + do) - b
    return 1.0 / net if net > 1e-9 else float("inf")


@dataclass
class NitrificationSRTCheck:
    aerobic_srt_days:      float
    min_aerobic_srt_days:  float    # washout sludge age (inf if unachievable)
    required_aerobic_srt_days: float  # min × design safety factor
    safety_factor:         float    # aerobic / min (0 if unachievable)
    utilisation:           float    # min / aerobic — 1.0 is washout
    status:                str
    temperature_c:         float
    effluent_nh4_mg_l:     float
    do_mg_l:               float
    design_safety_factor:  float
    message:               str
    min_aerobic_srt_days_bsm1: float = 0.0   # the same minimum on the BSM1 (ASM1) kinetic set
    safety_factor_bsm1:        float = 0.0


def assess_nitrification_srt(
    aerobic_srt_days: float,
    temperature_c: float,
    effluent_nh4_mg_l: float,
    do_mg_l: float = 2.0,
    design_safety_factor: float = DESIGN_SAFETY_FACTOR,
    kinetics: NitrifierKinetics = DEFAULT_KINETICS,
) -> NitrificationSRTCheck:
    """Compare an aerobic sludge age with the minimum needed for nitrification."""
    srt_min = min_aerobic_srt_days(temperature_c, effluent_nh4_mg_l, do_mg_l, kinetics)
    basis = f"NH\u2084 {effluent_nh4_mg_l:g} mg/L at {temperature_c:g}\u00b0C, DO {do_mg_l:g} mg/L"
    if srt_min == float("inf"):
        return NitrificationSRTCheck(
            aerobic_srt_days, srt_min, srt_min, 0.0, float("inf"), NIT_UNACHIEVABLE,
            temperature_c, effluent_nh4_mg_l, do_mg_l, design_safety_factor,
            f"Nitrifier growth cannot exceed decay for {basis} \u2014 the ammonia target is "
            "not achievable by suspended growth at any sludge age.",
        )
    sf   = aerobic_srt_days / srt_min if srt_min > 0 else 0.0
    util = srt_min / aerobic_srt_days if aerobic_srt_days > 0 else float("inf")
    req  = srt_min * design_safety_factor
    if sf >= design_safety_factor:
        status = NIT_ADEQUATE
        msg = (f"Aerobic sludge age {aerobic_srt_days:.1f} d gives a nitrification safety factor of "
               f"{sf:.2f} (minimum {srt_min:.1f} d for {basis}).")
    elif sf >= 1.0:
        status = NIT_MARGINAL
        msg = (f"Aerobic sludge age {aerobic_srt_days:.1f} d gives a nitrification safety factor of only "
               f"{sf:.2f} \u2014 below the {design_safety_factor:g} design margin. Minimum {srt_min:.1f} d, "
               f"design requirement {req:.1f} d for {basis}. Nitrification will be sensitive to load "
               "peaks, temperature dips and DO.")
    else:
        status = NIT_INSUFFICIENT
        msg = (f"Aerobic sludge age {aerobic_srt_days:.1f} d is below the {srt_min:.1f} d minimum for "
               f"{basis} (safety factor {sf:.2f}) \u2014 suspended-growth nitrifiers wash out. "
               f"Design requirement {req:.1f} d. Needs longer sludge age, more aerobic volume, "
               "higher MLSS or attached growth (IFAS / MABR).")
    alt = min_aerobic_srt_days(temperature_c, effluent_nh4_mg_l, do_mg_l, BSM1_KINETICS)
    if kinetics is DEFAULT_KINETICS and alt != float("inf"):
        lo, hi = sorted((srt_min, alt))
        msg += (f" Kinetic range: the minimum is {lo:.1f}\u2013{hi:.1f} d across the textbook and "
                f"BSM1 parameter sets (safety factor {aerobic_srt_days / hi:.2f}\u2013{aerobic_srt_days / lo:.2f}).")
    return NitrificationSRTCheck(
        aerobic_srt_days, srt_min, req, sf, util, status,
        temperature_c, effluent_nh4_mg_l, do_mg_l, design_safety_factor, msg,
        min_aerobic_srt_days_bsm1=alt if alt != float("inf") else 0.0,
        safety_factor_bsm1=(aerobic_srt_days / alt) if alt not in (0.0, float("inf")) else 0.0,
    )


def aerobic_srt_from_inventory(
    reactor_volume_m3: Optional[float],
    mlss_mg_l: Optional[float],
    sludge_wasted_kg_d: Optional[float],
    aerobic_volume_m3: Optional[float] = None,
    aerobic_fraction: Optional[float] = None,
) -> Optional[float]:
    """
    Aerobic sludge age from solids inventory:
        SRT_total = V × MLSS / solids leaving (WAS + effluent), aerobic = × aerobic share.
    Returns None when the inputs are incomplete.
    """
    if not (reactor_volume_m3 and mlss_mg_l and sludge_wasted_kg_d):
        return None
    if aerobic_volume_m3:
        frac = aerobic_volume_m3 / reactor_volume_m3
    elif aerobic_fraction:
        frac = aerobic_fraction
    else:
        return None
    frac = max(0.0, min(1.0, frac))
    return reactor_volume_m3 * (mlss_mg_l / 1000.0) / sludge_wasted_kg_d * frac
