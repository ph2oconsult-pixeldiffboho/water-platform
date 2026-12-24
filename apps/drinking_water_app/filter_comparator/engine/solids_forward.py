"""filter_comparator.engine.solids_forward

Forward run-length model based on solids capture through the depth of the bed.

The rest of the engine works backwards: it takes an observed or stated run length and
derives the solids holding capacity K from it, then checks the head budget with one
empirical curve (Mints-Tien, dH = 0.92 * sigma^(2/3)) on the average bed loading. It
cannot say what ends a run, and it has no breakthrough.

This module runs the other way. Given the media, the filtration rate and the solids
applied, it marches down the bed and forward in time and reports when the run ends and
why: terminal headloss or breakthrough.

  Removal (Iwasaki):            dC/dz = -lambda * C
  Declining coefficient (Ives): lambda = lambda0 * (1 - sigma / sigma_u)
  Ultimate deposit:             sigma_u = f * eps0 * rho_d        [kg per m3 of bed]
  Solids balance:               d(sigma)/dt = -u * dC/dz
  Clogged-bed gradient:         i / i0 = [ (eps0 / (eps0 - sv))^3 * ((1 - eps0 + sv) / (1 - eps0))^2 ]^m
                                with sv = sigma / rho_d
  Optional surface deposit:     dH_surface = mu * alpha_s * w_s * u / (rho * g)
                                with w_s the mass held at the surface [kg/m2]
  Optional floc modifiers:      lambda0 -> lambda0 * lambda_multiplier
                                rho_d   -> rho_d * K,  alpha_s -> alpha_s / K   (K = floc compactness)

The bracket in the clogged-bed gradient is the Kozeny porosity ratio. m = 1 is plain Kozeny,
which under-predicts headloss because floc deposits add surface area and deposit unevenly.
m is an empirical calibration exponent on the whole ratio; the default of 3 is a starting
value only. (Before the version 3.1 alignment the exponent sat on the porosity term alone, so
the old default of 3 was plain Kozeny: headloss now builds faster for the same deposit.)

A compactness K above 1 is a denser deposit in the bed and a less resistant surface deposit,
so headloss builds more slowly; below 1 the reverse. It is how coagulation conditions (pH,
dose, season) act on a calibrated plant. The relationships themselves are plant-specific and
are not held here: pass K and the capture multiplier in from a calibration.

The clean-bed gradient i0 of each layer is taken from the engine's own clean-bed
calculation (same equation, uniformity correction and supplier curves), so the fixed
losses agree with the rest of the Filter Comparator.

STATUS OF THE DEFAULTS. lambda0, f, rho_d and m are illustrative starting values, not
measurements. A run-by-run calibration against one plant's headloss curves (clarified,
alum-coagulated water at low solids loading) moved every one of them a long way from these
defaults: a much lighter deposit, a much larger pore fill fraction, capture coefficients
several times lower, and a surface deposit carrying part of the rise. Headloss data alone
cannot fix the solids mass: deposit density, solids per unit turbidity and surface
resistance trade off exactly. Fit rho_d, the surface share and alpha_s to the whole
headloss-versus-time curve, not only the end-of-run value, before using run lengths for
design. Uncalibrated, treat headloss-limited results as indicative only; the solids
ceiling and the breakthrough behaviour are the more robust outputs.

COAGULANTS AND DIRECT FILTRATION. Two planning helpers sit beside the model. applied_solids_mgL
counts the solids applied in direct filtration from turbidity, colour, coagulant metal dose and
polymer. deposit_density_kg_m3 gives a deposit density for alum, ferric or polyaluminium
chloride from the alum value. direct_filtration_params gives a matching set of deposit density,
exponent (1), surface share and surface resistance, fitted to a direct filtration headloss curve
that rose close to linearly with time; its surface resistance follows the hydroxide share of
the solids. All are planning values, not a plant calibration.

Pure calculation: no UI, no I/O. Uses numpy.
"""

import math

import numpy as np

from .physics import (clean_bed_headloss, underdrain_headloss, total_filter_area,
                      filtration_velocity, water_dynamic_viscosity, water_density)

G = 9.81

# Initial filter coefficient scales roughly with 1 / grain size. 9 / d_mm reproduces the
# usual starting values: 8 /m for 1.2 mm anthracite, 16 /m for 0.55 mm sand, 30 /m for
# 0.30 mm garnet.
LAMBDA0_TIMES_D_MM = 9.0

# Fraction of the pore volume that can fill before shear stops further deposition.
PORE_FILL_FRACTION = {"anthracite": 0.15, "gac": 0.15, "sand": 0.10, "garnet": 0.08}
PORE_FILL_DEFAULT = 0.10

DEFAULTS = {
    "rho_d_kg_m3": 40.0,          # dry solids density of the deposit (hydroxide floc: tens of kg/m3)
    "m_exponent": 3.0,            # calibration exponent on the Kozeny porosity ratio (1 = plain Kozeny)
    "compactness": 1.0,           # floc compactness K: multiplies rho_d, divides the surface resistance
    "lambda_multiplier": 1.0,     # multiplies every layer's initial filter coefficient
    "clean_bed_scale": 1.0,       # scale on the clean-bed gradient (1 unless calibrated)
    "surface_share": 0.0,         # fraction of applied solids held as a surface deposit
    "alpha_surface_m_per_kg": 0.0,  # specific resistance of the surface deposit
    "effluent_limit_mgL": 0.1,    # breakthrough criterion on filtered solids
    "run_cap_h": 200.0,           # stop the simulation here if nothing else ends the run
    "pore_fill_fraction": None,   # {media: fraction} to replace the media defaults; a layer's own value wins
    "dz_m": 0.005,                # slice thickness
    "dt_h": 0.25,                 # largest time step; shortened so no slice fills by more than 5% in a step
}


# ── Coagulant and direct filtration planning values ─────────────────────────────────────────
# Solids applied to a filter fed with coagulated, unclarified water (direct filtration), on the
# loading basis: turbidity and colour each carry solids, the coagulant metal precipitates as its
# hydroxide, and polymer counts at its dose.
#     solids (mg/L) = 1.1 x turbidity (NTU) + 0.2 x colour (Hazen) + k x metal dose (mg/L) + polymer
# k is stoichiometry: Al(OH)3 / Al = 78.0 / 27.0 and Fe(OH)3 / Fe = 106.9 / 55.85.
SOLIDS_PER_NTU_MG_L = 1.1
SOLIDS_PER_HAZEN_MG_L = 0.2
SOLIDS_PER_MG_METAL = {"alum": 2.9, "pacl": 2.9, "ferric": 1.9}

# Deposit density relative to an alum deposit formed on the same water. Planning values from
# side-by-side direct filtration trials: a ferric deposit is about as dense as alum's (ferric
# needs more metal, so it still loads the filter more), a polyaluminium chloride deposit is
# lighter. Polymer and flocculation conditions move these as much as the coagulant does
# (observed ranges roughly 1.1 to 2 for ferric and 0.5 to 1.1 for PACl): replace with a plant
# calibration where one exists.
DEPOSIT_DENSITY_FACTOR = {"alum": 1.0, "ferric": 1.1, "pacl": 0.6}

# Planning set for alum direct filtration of low turbidity upland water on dual media, with the
# solids counted on the loading basis above. The four values go together and belong with that
# solids basis only. They were fitted to a measured headloss curve that rose close to linearly
# with time: half the solids act as a surface deposit, whose headloss is linear in the mass
# held, and the in-depth deposit follows plain Kozeny (m = 1). With the default exponent of 3
# and no surface deposit the same curve cannot be reproduced.
#
# The surface headloss follows the coagulant hydroxide, not the whole solids load. Across runs
# at four sites, turbidity and colour added mass (so they still fill the bed and bring on
# breakthrough) but no measurable surface headloss: the cleaner the raw water, the more
# headloss each unit of applied solids produced. The surface resistance is therefore stated per
# unit of hydroxide and scaled by the hydroxide share of the applied solids. At 2.5 m of
# clogging head, three waters with colour of 15 to 30 Hazen then fitted within about 15 per
# cent of one value.
#
# The resistance also falls on low-colour water. A limed, low-colour upland water (about
# 7 Hazen) gave deposits about three times less resistant per unit of hydroxide than the
# coloured waters, in two separate trials (ferric and alum, 6 and 15 m/h, with and without
# polymer). The resistance is therefore multiplied by (colour / 15 Hazen)^1.6, held between
# 0.3 and 1. One unlimed, low-colour river water did not follow this and behaved like the
# coloured waters; it was left out of the fit, so on raw, flashy river water of low colour the
# factor may make runs look up to three times longer than they will be. Treat run lengths from
# the set as planning estimates.
#
# The surface share depends on the grain size of the top media layer. In a side-by-side trial of
# seven media on one coagulated water, fine sand took the deposit at its surface while coarse
# media let it penetrate, and the share needed to reproduce the time to terminal headloss fell
# with grain size. The 0.5 fitted above belongs to a 1.5 mm anthracite cap with polymer, so the
# share is anchored there and follows grain size to the power -1.25. It is capped at 0.8; for
# finer media the part of the trend the cap removes is carried by the surface resistance
# instead (a surface deposit on fine media is also more resistant), so the product of share and
# resistance keeps following the trend. The trend came from ferric without polymer and the
# anchor from alum with polymer: the trend is assumed to carry across. With these values twelve
# cases at two sites (three coloured waters; alum at 15 m/h and ferric on seven media on the
# low-colour water) were within about 45 per cent on run length; the colour factor and the
# grain size exponent were fitted to those cases, with the measured runs weighted above the
# extrapolated ones. The fits use this module's default clean-bed headloss (spheres of the
# effective size, no shape or uniformity multipliers, and the 0.6 factor for sand); they would
# need refitting on another. Filtration rate probably acts the same way (deeper penetration at higher
# rates); above about 8 m/h the set is outside its evidence and is likely to run short.
DIRECT_FILTRATION_RHO_D_KG_M3 = 12.0
DIRECT_FILTRATION_SURFACE_SHARE_REF_GRAIN_MM = 1.5
DIRECT_FILTRATION_SURFACE_SHARE_GRAIN_EXPONENT = 1.25
DIRECT_FILTRATION_SURFACE_SHARE_MAX = 0.8
DIRECT_FILTRATION_HYDROXIDE_ALPHA_M_PER_KG = 3.0e10
DIRECT_FILTRATION_TYPICAL_HYDROXIDE_FRACTION = 0.5
DIRECT_FILTRATION_COLOUR_REF_HAZEN = 15.0
DIRECT_FILTRATION_COLOUR_EXPONENT = 1.6
DIRECT_FILTRATION_COLOUR_FACTOR_MIN = 0.3
DIRECT_FILTRATION_PARAMS = {
    "rho_d_kg_m3": DIRECT_FILTRATION_RHO_D_KG_M3,
    "m_exponent": 1.0,
    "surface_share": 0.5,
    "alpha_surface_m_per_kg": DIRECT_FILTRATION_HYDROXIDE_ALPHA_M_PER_KG * DIRECT_FILTRATION_TYPICAL_HYDROXIDE_FRACTION,
    # Pore fill fraction by media, above the general defaults: a polymer-aided deposit is
    # stronger and fills more of the pore space before capture stops. Fitted so breakthrough
    # and the solids held at breakthrough match the same pilot run as the headloss curve
    # (one site; the other sites ended on headloss). Media not listed keep the default.
    "pore_fill_fraction": {"anthracite": 0.20, "gac": 0.20, "sand": 0.15},
}

COAGULANT_LABELS = {"alum": "Alum", "ferric": "Ferric", "pacl": "PACl"}


def _coagulant_key(coagulant):
    key = str(coagulant or "alum").strip().lower()
    if key not in SOLIDS_PER_MG_METAL:
        raise ValueError("coagulant must be one of %s" % ", ".join(sorted(SOLIDS_PER_MG_METAL)))
    return key


def applied_solids_mgL(turbidity_ntu, colour_hazen, metal_dose_mgL, coagulant="alum", polymer_mgL=0.0):
    """Solids applied to a direct filtration filter, on the loading basis (mg/L)."""
    for name, v in (("turbidity", turbidity_ntu), ("colour", colour_hazen),
                    ("metal dose", metal_dose_mgL), ("polymer dose", polymer_mgL)):
        if v is None or v < 0:
            raise ValueError("%s must be zero or more" % name)
    k = SOLIDS_PER_MG_METAL[_coagulant_key(coagulant)]
    return (SOLIDS_PER_NTU_MG_L * turbidity_ntu + SOLIDS_PER_HAZEN_MG_L * colour_hazen
            + k * metal_dose_mgL + polymer_mgL)


def deposit_density_kg_m3(coagulant="alum", alum_rho_d_kg_m3=None):
    """Deposit density for a coagulant, from the alum value (default: the direct filtration value)."""
    base = DIRECT_FILTRATION_RHO_D_KG_M3 if alum_rho_d_kg_m3 is None else float(alum_rho_d_kg_m3)
    if base <= 0:
        raise ValueError("deposit density must be above zero")
    return base * DEPOSIT_DENSITY_FACTOR[_coagulant_key(coagulant)]


def hydroxide_fraction(turbidity_ntu, colour_hazen, metal_dose_mgL, coagulant="alum", polymer_mgL=0.0):
    """Share of the applied solids (loading basis) that is coagulant hydroxide."""
    total = applied_solids_mgL(turbidity_ntu, colour_hazen, metal_dose_mgL, coagulant, polymer_mgL)
    return SOLIDS_PER_MG_METAL[_coagulant_key(coagulant)] * metal_dose_mgL / total if total > 0 else 0.0


def direct_filtration_colour_factor(colour_hazen=None):
    """Multiplier on the hydroxide surface resistance for raw water colour (1 at 15 Hazen and above)."""
    if colour_hazen is None:
        return 1.0
    if colour_hazen < 0:
        raise ValueError("colour must be zero or more")
    f = (float(colour_hazen) / DIRECT_FILTRATION_COLOUR_REF_HAZEN) ** DIRECT_FILTRATION_COLOUR_EXPONENT
    return min(1.0, max(DIRECT_FILTRATION_COLOUR_FACTOR_MIN, f))


def direct_filtration_surface_share(top_grain_mm=None):
    """Share of applied solids held at the surface, from the grain size of the top media layer."""
    base = DIRECT_FILTRATION_PARAMS["surface_share"]
    if top_grain_mm is None:
        return base
    if top_grain_mm <= 0:
        raise ValueError("grain size must be above zero")
    return min(DIRECT_FILTRATION_SURFACE_SHARE_MAX, _uncapped_surface_share(top_grain_mm))


def _uncapped_surface_share(top_grain_mm):
    return (DIRECT_FILTRATION_PARAMS["surface_share"]
            * (DIRECT_FILTRATION_SURFACE_SHARE_REF_GRAIN_MM / float(top_grain_mm)) ** DIRECT_FILTRATION_SURFACE_SHARE_GRAIN_EXPONENT)


def direct_filtration_fine_media_factor(top_grain_mm=None):
    """Multiplier on the surface resistance for media fine enough that the surface share is capped."""
    if top_grain_mm is None:
        return 1.0
    return _uncapped_surface_share(top_grain_mm) / direct_filtration_surface_share(top_grain_mm)


def direct_filtration_params(coagulant="alum", hydroxide_share=None, top_grain_mm=None, colour_hazen=None):
    """The direct filtration planning set for a coagulant, as overrides for DEFAULTS.

    colour_hazen     raw water colour; None applies no colour factor (as for 15 Hazen and above).
                     Low-colour water gives a less resistant deposit.
    top_grain_mm     grain size of the top media layer; None keeps the 0.5 surface share fitted
                     on a 1.5 mm anthracite cap. Coarser media hold less at the surface.

    hydroxide_share  share of the applied solids that is coagulant hydroxide (see
                     hydroxide_fraction); None uses a typical 0.5. The surface resistance is the
                     per-hydroxide value times this share.

    The coagulant acts as a floc compactness: it multiplies the deposit density and divides the
    surface resistance, so a lighter deposit builds headloss faster in the bed and at the surface.
    """
    share = DIRECT_FILTRATION_TYPICAL_HYDROXIDE_FRACTION if hydroxide_share is None else float(hydroxide_share)
    if not 0.0 <= share <= 1.0:
        raise ValueError("hydroxide share must be between 0 and 1")
    p = dict(DIRECT_FILTRATION_PARAMS)
    p["alpha_surface_m_per_kg"] = (DIRECT_FILTRATION_HYDROXIDE_ALPHA_M_PER_KG * share
                                   * direct_filtration_colour_factor(colour_hazen)
                                   * direct_filtration_fine_media_factor(top_grain_mm))
    p["surface_share"] = direct_filtration_surface_share(top_grain_mm)
    p["pore_fill_fraction"] = dict(p["pore_fill_fraction"])
    p["compactness"] = DEPOSIT_DENSITY_FACTOR[_coagulant_key(coagulant)]
    return p


def default_lambda0(d_mm):
    return LAMBDA0_TIMES_D_MM / d_mm if d_mm and d_mm > 0 else 0.0


def build_cells(media_layers, v_m_s, equation="kozeny-carman", apply_uc_correction=False,
                temp_C=10, rho_d=DEFAULTS["rho_d_kg_m3"], clean_bed_scale=1.0, apply_shape_factor=False):
    """Layer properties for the solver. Each mediaLayers entry may override the capture
    defaults with 'lambda0_per_m' and 'pore_fill_fraction'."""
    cb = clean_bed_headloss(media_layers, v_m_s, equation=equation,
                            apply_uc_correction=apply_uc_correction, temp_C=temp_C,
                            apply_shape_factor=apply_shape_factor)
    out = []
    for layer, res in zip(media_layers, cb["layers"]):
        eps = layer["porosity"]
        lam0 = layer.get("lambda0_per_m")
        if lam0 is None:
            lam0 = default_lambda0(layer["d_mm"])
        f = layer.get("pore_fill_fraction")
        if f is None:
            f = PORE_FILL_FRACTION.get(layer["media"], PORE_FILL_DEFAULT)
        out.append({
            "media": layer["media"], "depth_m": layer["depth"], "d_mm": layer["d_mm"],
            "porosity": eps, "i0": res["dH_per_m"] * clean_bed_scale,
            "lambda0_per_m": float(lam0), "pore_fill_fraction": float(f),
            "sigma_u_kg_m3": float(f) * eps * rho_d,
        })
    return out


def simulate_run(cells, u_m_h, c0_mgL, available_clogging_head_m, temp_C=10,
                 rho_d=DEFAULTS["rho_d_kg_m3"], m=DEFAULTS["m_exponent"],
                 surface_share=DEFAULTS["surface_share"],
                 alpha_surface=DEFAULTS["alpha_surface_m_per_kg"],
                 effluent_limit_mgL=DEFAULTS["effluent_limit_mgL"],
                 run_cap_h=DEFAULTS["run_cap_h"], dz=DEFAULTS["dz_m"], dt_h=DEFAULTS["dt_h"],
                 keep_series=True, compactness=DEFAULTS["compactness"],
                 lambda_multiplier=DEFAULTS["lambda_multiplier"]):
    """
    One filter run at constant rate and constant applied solids.

    cells                       output of build_cells (or the same keys by hand)
    available_clogging_head_m   head available for the rise above the clean bed
    compactness                 floc compactness K: the deposit density is rho_d x K and the
                                surface resistance alpha / K. The cells' sigma_u is scaled to match.
    lambda_multiplier           multiplies every layer's initial filter coefficient
    Returns run length, what ended the run, solids held and the headloss and effluent curves.
    """
    if u_m_h <= 0 or c0_mgL < 0:
        raise ValueError("filtration rate must be positive and solids non-negative")
    if compactness <= 0 or lambda_multiplier <= 0:
        raise ValueError("compactness and the capture multiplier must be positive")
    rho_d = rho_d * compactness
    alpha_surface = alpha_surface / compactness
    eps_l, i0_l, lam_l, su_l, idx_l = [], [], [], [], []
    for k, c in enumerate(cells):
        n = max(1, int(round(c["depth_m"] / dz)))
        eps_l += [c["porosity"]] * n
        i0_l += [c["i0"]] * n
        lam_l += [c["lambda0_per_m"] * lambda_multiplier] * n
        su_l += [c["sigma_u_kg_m3"] * compactness] * n
        idx_l += [k] * n
    eps = np.array(eps_l); i0 = np.array(i0_l); lam0 = np.array(lam_l)
    su = np.array(su_l); idx = np.array(idx_l)
    sig = np.zeros(len(eps))

    share = min(max(surface_share, 0.0), 1.0)
    c_depth = c0_mgL * (1.0 - share)                      # solids entering the bed
    mu, rho = water_dynamic_viscosity(temp_C), water_density(temp_C)
    k_surface = mu * alpha_surface * (u_m_h / 3600.0) / (rho * G)   # m of head per kg/m2 at the surface
    # each layer is cut into whole slices, so its slice thickness can differ a little from dz
    dzs = np.array([cells[k]["depth_m"] / max(1, int(round(cells[k]["depth_m"] / dz))) for k in idx_l])
    h_clean = float((i0 * dzs).sum())
    ceiling = float((su * dzs).sum())
    # no slice may fill by more than 5% of its capacity in one step
    fill_rate = float(np.max(lam0 * u_m_h * (c_depth / 1000.0) / np.where(su > 0, su, np.inf))) if len(su) else 0.0
    if fill_rate > 0:
        dt_h = min(dt_h, 0.05 / fill_rate)

    t, w_surface, applied, passed = 0.0, 0.0, 0.0, 0.0
    ts, hs, cs = [], [], []
    limit, end_h, end_c = "time cap", h_clean, 0.0
    n_steps = int(round(run_cap_h / dt_h))
    for step in range(n_steps + 1):
        sv = np.minimum(sig / rho_d, 0.95 * eps)
        kozeny = (eps / (eps - sv)) ** 3 * ((1 - eps + sv) / (1 - eps)) ** 2
        h_bed = float((i0 * kozeny ** m * dzs).sum())
        h_total = h_bed + k_surface * w_surface
        lam = lam0 * np.clip(1.0 - sig / np.where(su > 0, su, 1.0), 0.0, 1.0)
        cz = c_depth * np.exp(-np.concatenate([[0.0], np.cumsum(lam * dzs)]))
        ce = float(cz[-1])
        if keep_series:
            ts.append(t); hs.append(h_total); cs.append(ce)
        end_h, end_c = h_total, ce
        if h_total - h_clean >= available_clogging_head_m:
            limit = "headloss"; break
        if ce >= effluent_limit_mgL and (step > 0 or ce > 0):
            limit = "breakthrough"; break
        if step == n_steps:
            break
        sig = sig + u_m_h * dt_h * (cz[:-1] - cz[1:]) / dzs / 1000.0
        w_surface += u_m_h * dt_h * c0_mgL * share / 1000.0
        applied += u_m_h * dt_h * c0_mgL / 1000.0
        passed += u_m_h * dt_h * ce / 1000.0
        t += dt_h

    by_layer = []
    for k, c in enumerate(cells):
        held = float((sig[idx == k] * dzs[idx == k]).sum())
        by_layer.append({"media": c["media"], "depth_m": c["depth_m"], "held_kg_m2": held,
                         "ceiling_kg_m2": c["sigma_u_kg_m3"] * c["depth_m"],
                         "fill_pct": (100.0 * held / (c["sigma_u_kg_m3"] * c["depth_m"])
                                      if c["sigma_u_kg_m3"] > 0 else 0.0)})
    held_depth = float((sig * dzs).sum())
    held = held_depth + w_surface
    n20 = int(np.searchsorted(np.cumsum(dzs), 0.20 - 1e-9)) + 1
    out = {
        "run_h": t, "limit": limit,
        "initial_breakthrough": limit == "breakthrough" and t == 0.0,
        "held_kg_m2": held, "held_in_depth_kg_m2": held_depth, "held_at_surface_kg_m2": w_surface,
        "ceiling_kg_m2": ceiling, "ceiling_used_pct": 100.0 * held_depth / ceiling if ceiling > 0 else 0.0,
        "applied_kg_m2": applied, "passed_kg_m2": passed,
        "mass_balance_error_kg_m2": applied - held - passed,
        "ufrv_m3_m2": u_m_h * t,
        "clean_bed_m": h_clean, "headloss_end_m": end_h, "rise_m": end_h - h_clean,
        "available_clogging_head_m": available_clogging_head_m,
        "effluent_end_mgL": end_c,
        "top_200mm_share_pct": (100.0 * float((sig[:n20] * dzs[:n20]).sum()) / held_depth) if held_depth > 0 else 0.0,
        "by_layer": by_layer,
        "surface_headloss_m_per_kg_m2": k_surface,
        "time_step_h": dt_h, "rho_d_effective_kg_m3": rho_d,
    }
    if keep_series:
        out["series"] = {"t_h": ts, "headloss_m": hs, "effluent_mgL": cs}
    return out


def assess_solids_forward(filt, flow_MLD, feed_tss_mgL, available_head=None, driving_head_m=None,
                          appurt_m=None, params=None, keep_series=False):
    """
    Forward run length for one design (filter dict) at N, N-1 and N-2.

    available_head   None -> the calculated head budget (driving head less clean bed,
                     underdrain and appurtenances); a number -> that clogging head for
                     every mode; {mode: E} -> per mode
    params           overrides for DEFAULTS (rho_d_kg_m3, m_exponent, surface_share,
                     alpha_surface_m_per_kg, effluent_limit_mgL, run_cap_h, compactness,
                     lambda_multiplier, clean_bed_scale, pore_fill_fraction)
    """
    p = dict(DEFAULTS); p.update(params or {})
    layers = filt["mediaLayers"]
    if p.get("pore_fill_fraction"):
        layers = [dict(l, pore_fill_fraction=p["pore_fill_fraction"][l["media"]])
                  if l.get("pore_fill_fraction") is None and l["media"] in p["pore_fill_fraction"] else l
                  for l in layers]
    temp_C = filt.get("temp_C", 10)
    if appurt_m is None:
        appurt_m = filt.get("appurtenanceLoss_m") or 0.0
    n = filt["numFilters"]
    out = {"modes": {}, "params": p, "meta": {
        "feed_tss_mgL": feed_tss_mgL, "flow_MLD": flow_MLD, "temp_C": temp_C,
        "calibrated": bool(p["alpha_surface_m_per_kg"] > 0 or (params or {}).get("calibrated")),
        "head_source": "calculated" if available_head is None else "manual",
    }}
    for key, n_serv in (("N", n), ("N-1", n - 1), ("N-2", n - 2)):
        if n_serv <= 0:
            out["modes"][key] = {"infeasible": True, "reason": "no filters in service"}
            continue
        v = filtration_velocity(flow_MLD, total_filter_area(n_serv, filt["areaPerFilter_m2"]))
        u = v * 3600.0
        cells = build_cells(layers, v, equation=filt.get("cleanBedEquation", "kozeny-carman"),
                            apply_uc_correction=filt.get("applyUCCorrection") is True,
                            apply_shape_factor=filt.get("applyShapeFactor") is True,
                            temp_C=temp_C, rho_d=p["rho_d_kg_m3"], clean_bed_scale=p["clean_bed_scale"])
        clean = sum(c["i0"] * c["depth_m"] for c in cells)
        ud = underdrain_headloss(filt["underdrain"], v)
        dh = driving_head_m if driving_head_m is not None else filt["drivingHead_m"]
        e_calc = dh - clean - ud - appurt_m
        if isinstance(available_head, dict):
            e = available_head.get(key, e_calc)
        elif available_head is not None:
            e = float(available_head)
        else:
            e = e_calc
        budget = {"driving_head_m": dh, "cleanbed_m": clean, "underdrain_m": ud,
                  "appurt_m": appurt_m, "E_calculated_m": e_calc}
        if e is None or e <= 0:
            out["modes"][key] = {"infeasible": True, "reason": "no head left for clogging",
                                 "u_m_h": u, "E_m": e, "head_budget": budget}
            continue
        r = simulate_run(cells, u, feed_tss_mgL, e, temp_C=temp_C, rho_d=p["rho_d_kg_m3"],
                         m=p["m_exponent"], surface_share=p["surface_share"],
                         alpha_surface=p["alpha_surface_m_per_kg"],
                         effluent_limit_mgL=p["effluent_limit_mgL"], run_cap_h=p["run_cap_h"],
                         dz=p["dz_m"], dt_h=p["dt_h"], keep_series=keep_series,
                         compactness=p["compactness"], lambda_multiplier=p["lambda_multiplier"])
        r.update({"infeasible": False, "u_m_h": u, "E_m": e, "head_budget": budget,
                  "filters_in_service": n_serv})
        out["modes"][key] = r
    return out


def mints_tien_forward(filt, flow_MLD, feed_tss_mgL, removal_pct=98.0, k_multiplier=1.0,
                       n_in_service=None, available_head=None, k_cap=6.0):
    """The existing engine's head budget used forwards, for comparison: run length to the
    available clogging head with dH = 0.92 * (K / L / k_multiplier)^(2/3)."""
    n_serv = n_in_service or filt["numFilters"]
    v = filtration_velocity(flow_MLD, total_filter_area(n_serv, filt["areaPerFilter_m2"]))
    cb = clean_bed_headloss(filt["mediaLayers"], v, equation=filt.get("cleanBedEquation", "kozeny-carman"),
                            apply_uc_correction=filt.get("applyUCCorrection") is True,
                            apply_shape_factor=filt.get("applyShapeFactor") is True,
                            temp_C=filt.get("temp_C", 10))["total_m"]
    ud = underdrain_headloss(filt["underdrain"], v)
    e = available_head if available_head is not None else (
        filt["drivingHead_m"] - cb - ud - (filt.get("appurtenanceLoss_m") or 0.0))
    depth = sum(l["depth"] for l in filt["mediaLayers"])
    load = feed_tss_mgL * v * 3600.0 * removal_pct / 100.0 / 1000.0          # kg/m2/h
    if e <= 0 or load <= 0:
        return {"run_h": 0.0 if e <= 0 else float("inf"), "K_kg_m2": 0.0, "E_m": e, "limit": "no head"}
    k_head = (e / 0.92) ** 1.5 * depth * (k_multiplier if k_multiplier > 0 else 1.0)
    k = min(k_head, k_cap) if k_cap else k_head
    return {"run_h": k / load, "K_kg_m2": k, "K_head_kg_m2": k_head, "E_m": e,
            "limit": "headloss" if k_head <= k else "capacity cap"}
