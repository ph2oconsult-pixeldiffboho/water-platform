"""
core/engineering/denitrification.py

Pre-anoxic denitrification balance (MLE-type processes)
=======================================================

Effluent nitrate is set by whichever is worse:

    recycle limit   NO3 >= N_c / (1 + a + s)        a = mixed liquor recycle / Q, s = RAS / Q
    carbon limit    NO3 >= N_c − D_p                D_p = denitrification potential of the anoxic zone

    N_c  = TKN to the bioreactor − N taken up in sludge − effluent TKN   (nitrification capacity)
    D_p  = S_bi × [ f_bs × (1 − f_cv × Y_Hv) / 2.86  +  K2(T) × f_x1 × Y_Hv × SRT / (1 + b_H(T) × SRT) ]
           − (a × DO_a + s × DO_s) / 2.86
    after the steady-state design model of the University of Cape Town group (WRC 1984; Ekama &
    Wentzel in Henze et al., Biological Wastewater Treatment, 2008): K2,20 = 0.101 mg N/mg VSS·d
    (theta 1.080), b_H,20 = 0.24 /d (theta 1.029), Y_Hv = 0.45 mg VSS/mg COD, f_cv = 1.48.
    These constants are quoted from memory of that source and should be confirmed.

    S_bi  biodegradable COD to the bioreactor (taken as 1.6 × BOD5)
    f_bs  readily biodegradable fraction of S_bi — the most uncertain input. Typical 0.20–0.30 raw,
          0.30–0.40 settled. The result is reported across that range, not as one number.
    f_x1  anoxic mass fraction

Supplemental carbon, where the carbon limit governs, is sized for the nitrate shortfall
(about 3.0 kg methanol per kg NO3-N), not for a COD/TKN ratio. Carbon cannot improve on the
recycle limit in a pre-anoxic configuration.

Cross-check, December 2026 (one train, 15 °C, settled sewage): an ASM1 simulation with a
generous readily-biodegradable fraction (0.40) denitrified 31 mg N/L against a D_p of 32 from
this module on the same inputs. With default fractions this module is markedly less
favourable for that plant, which is why the range is reported.

Pure functions — no I/O, no Streamlit.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

K2_20, THETA_K2 = 0.101, 1.080
BH_20, THETA_BH = 0.24, 1.029
Y_HV, F_CV = 0.45, 1.48
BCOD_PER_BOD5 = 1.6
METHANOL_KG_PER_KG_N = 3.0
F_BS_RANGE = {"raw": (0.20, 0.25, 0.30), "settled": (0.30, 0.33, 0.40)}   # low, central, high
N_CONTENT_VSS = 0.10          # kg N / kg VSS in waste sludge
EFFLUENT_ORG_N = 1.5          # mg/L soluble unbiodegradable + particulate organic N


def denitrification_potential(
    bcod_mg_l: float, f_bs: float, anoxic_fraction: float, srt_days: float, temperature_c: float,
    mlr_ratio: float = 4.0, ras_ratio: float = 1.0, do_mlr_mg_l: float = 2.0, do_ras_mg_l: float = 0.5,
) -> float:
    """Denitrification potential of the pre-anoxic zone, mg NO3-N per litre of influent (>= 0)."""
    k2 = K2_20 * THETA_K2 ** (temperature_c - 20.0)
    bh = BH_20 * THETA_BH ** (temperature_c - 20.0)
    dp = bcod_mg_l * (f_bs * (1.0 - F_CV * Y_HV) / 2.86
                      + k2 * anoxic_fraction * Y_HV * srt_days / (1.0 + bh * srt_days))
    return max(0.0, dp - (mlr_ratio * do_mlr_mg_l + ras_ratio * do_ras_mg_l) / 2.86)


@dataclass
class TNPrediction:
    nitrification_capacity_mg_l: float
    denit_potential_mg_l:  float       # at the central f_bs
    no3_recycle_limit_mg_l: float
    no3_carbon_limit_mg_l:  float
    no3_mg_l:               float      # the worse of the two
    tn_mg_l:                float      # central estimate
    tn_low_mg_l:            float      # at the high f_bs (favourable)
    tn_high_mg_l:           float      # at the low f_bs (unfavourable)
    tn_recycle_floor_mg_l:  float      # best achievable with unlimited carbon
    governing:              str        # "recycle", "carbon" or "none"
    methanol_kg_d:          float      # to reach the target, 0 if not carbon-limited or target is below the recycle floor
    target_reachable_with_carbon: bool
    message:                str


def predict_tn(
    flow_m3_d: float, tkn_to_bioreactor_mg_l: float, bod_to_bioreactor_mg_l: float,
    vss_wasted_kg_d: float, effluent_nh4_mg_l: float, tn_target_mg_l: float,
    anoxic_fraction: float, srt_days: float, temperature_c: float,
    settled: bool = False, mlr_ratio: float = 4.0, ras_ratio: float = 1.0,
) -> TNPrediction:
    """Effluent total nitrogen from the recycle and carbon limits, with its range on f_bs."""
    n_sludge = N_CONTENT_VSS * vss_wasted_kg_d * 1000.0 / flow_m3_d
    eff_tkn = effluent_nh4_mg_l + EFFLUENT_ORG_N
    nc = max(0.0, tkn_to_bioreactor_mg_l - n_sludge - eff_tkn)
    bcod = BCOD_PER_BOD5 * bod_to_bioreactor_mg_l
    lo, mid, hi = F_BS_RANGE["settled" if settled else "raw"]
    recycle = nc / (1.0 + mlr_ratio + ras_ratio)

    def no3(f):
        dp = denitrification_potential(bcod, f, anoxic_fraction, srt_days, temperature_c, mlr_ratio, ras_ratio)
        return max(recycle, nc - dp), dp

    n_mid, dp_mid = no3(mid)
    tn_mid, tn_lo, tn_hi = n_mid + eff_tkn, no3(hi)[0] + eff_tkn, no3(lo)[0] + eff_tkn
    floor = recycle + eff_tkn
    carbon = (nc - dp_mid) > recycle + 1e-9
    governing = "carbon" if carbon else ("recycle" if recycle > 0.05 else "none")
    reachable = tn_target_mg_l >= floor - 1e-9
    shortfall = max(0.0, tn_mid - max(tn_target_mg_l, floor)) if carbon else 0.0
    meth = shortfall * flow_m3_d / 1000.0 * METHANOL_KG_PER_KG_N
    msg = (
        f"Denitrification balance: {nc:.0f} mg N/L to denitrify; anoxic zone potential {dp_mid:.0f} mg N/L; "
        f"recycle limit {recycle:.1f} mg/L nitrate at a recycle of {mlr_ratio + ras_ratio:g}\u00d7Q. "
        f"Estimated effluent TN {tn_mid:.0f} mg/L (range {tn_lo:.0f}\u2013{tn_hi:.0f} across readily "
        f"biodegradable fractions of {hi:.2f}\u2013{lo:.2f}); {governing} limit governs."
        + (f" About {meth:,.0f} kg/d of methanol closes the gap to {max(tn_target_mg_l, floor):.0f} mg/L."
           if meth > 0 else "")
        + ("" if reachable else f" The {tn_target_mg_l:g} mg/L target is below the {floor:.1f} mg/L recycle floor: "
                                "it needs more recycle or a post-anoxic stage, not only carbon.")
    )
    return TNPrediction(nc, dp_mid, recycle, max(0.0, nc - dp_mid), n_mid, tn_mid, tn_lo, tn_hi, floor,
                        governing, meth, reachable, msg)
