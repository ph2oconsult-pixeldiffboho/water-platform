"""
BioPoint — sidestream nitrogen treatment sizing for the bill of quantities.

Dewatering liquor from digestion, thermal hydrolysis and HTC carries a concentrated
ammonia load. Where a pathway or configuration needs it treated separately, this module
sizes the plant from the nitrogen load: reactor volume, aeration, blowers, balance tank,
alkalinity dosing and instruments.

Process basis: nitrification in sequencing batch reactors, which matches the oxygen and
alkalinity factors the configuration comparison already uses (4.6 kg O2 and 7.14 kg CaCO3
per kg ammonia-N). Deammonification (partial nitritation / anammox) needs roughly 60% less
oxygen and little alkalinity; if it is chosen, set the factors in SidestreamBasis.

All rules are fields of SidestreamBasis, editable, and printed with the BoQ. They are
generic concept-stage values, not confirmed for any site.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from core.engineering.blowers import adiabatic_blower_kw


@dataclass
class SidestreamBasis:
    volumetric_loading_kg_n_m3_d: float = 0.5    # reactor volume = load ÷ this
    reactors: int = 2
    reactor_swd_m: float = 5.0
    o2_per_kg_n: float = 4.6                      # kg O2 per kg ammonia-N
    alkalinity_per_kg_n: float = 7.14             # kg CaCO3 per kg ammonia-N
    peak_load_factor: float = 1.3
    o2_per_nm3_air: float = 0.279                 # kg O2 in a normal cubic metre of air
    field_transfer_efficiency: float = 0.12       # fraction of oxygen transferred, in liquor
    blower_pressure_kpa: float = 60.0
    blower_efficiency: float = 0.65
    mixing_w_m3: float = 8.0
    liquor_ammonia_mg_l: float = 1000.0           # to estimate flow when only the load is known
    balance_tank_days: float = 1.0
    balance_tank_swd_m: float = 4.0
    # estimating the load when a pathway gives only the liquor flow
    feed_n_pct_of_ds: float = 5.0
    n_fraction_to_liquor: float = 0.40

    def notes(self) -> List[str]:
        return [
            f"Sidestream treatment: nitrification in {self.reactors} sequencing batch reactors at "
            f"{self.volumetric_loading_kg_n_m3_d:g} kg N/m³·d, {self.reactor_swd_m:g} m deep; "
            f"{self.o2_per_kg_n:g} kg O₂ and {self.alkalinity_per_kg_n:g} kg CaCO₃ per kg ammonia-N; "
            f"aeration at × {self.peak_load_factor:g} peak load.",
            f"Air demand from {self.o2_per_nm3_air:g} kg O₂/Nm³ at {self.field_transfer_efficiency:.0%} field transfer; "
            f"blowers at {self.blower_pressure_kpa:g} kPa and {self.blower_efficiency:g} efficiency, one duty and one standby.",
            f"Balance tank: {self.balance_tank_days:g} day of liquor. Where only the load is known, flow is taken at "
            f"{self.liquor_ammonia_mg_l:,.0f} mg/L ammonia-N. Where only the flow is known, load is taken as "
            f"{self.feed_n_pct_of_ds:g}% nitrogen in the feed dry solids with {self.n_fraction_to_liquor:.0%} released to the liquor.",
            "Deammonification would need about 60% less oxygen and little alkalinity: set the factors in the basis if it is chosen.",
        ]


@dataclass
class SidestreamSizing:
    n_load_kg_d: float
    flow_m3_d: float
    load_estimated: bool
    flow_estimated: bool
    reactor_volume_m3: float
    reactors: int
    o2_kg_d: float
    air_nm3_h: float
    blower_kw: float
    mixer_kw_each: float
    balance_tank_m3: float
    alkalinity_kg_d: float


def size_sidestream(n_load_kg_d: float = 0.0, flow_m3_d: float = 0.0, feed_ds_tpd: float = 0.0,
                    basis: SidestreamBasis = None) -> SidestreamSizing:
    """Give the load, the flow, or both. A missing one is estimated from the basis."""
    b = basis or SidestreamBasis()
    load_est = flow_est = False
    if n_load_kg_d <= 0:
        n_load_kg_d = feed_ds_tpd * 1000.0 * b.feed_n_pct_of_ds / 100.0 * b.n_fraction_to_liquor
        load_est = True
    if flow_m3_d <= 0:
        flow_m3_d = n_load_kg_d / (b.liquor_ammonia_mg_l / 1000.0)        # kg/d ÷ kg/m³
        flow_est = True
    volume = n_load_kg_d / b.volumetric_loading_kg_n_m3_d
    o2 = n_load_kg_d * b.o2_per_kg_n
    air = o2 * b.peak_load_factor / 24.0 / (b.o2_per_nm3_air * b.field_transfer_efficiency)
    return SidestreamSizing(
        n_load_kg_d=n_load_kg_d, flow_m3_d=flow_m3_d, load_estimated=load_est, flow_estimated=flow_est,
        reactor_volume_m3=volume, reactors=b.reactors, o2_kg_d=o2, air_nm3_h=air,
        blower_kw=adiabatic_blower_kw(air, b.blower_pressure_kpa, b.blower_efficiency),
        mixer_kw_each=b.mixing_w_m3 * volume / b.reactors / 1000.0,
        balance_tank_m3=flow_m3_d * b.balance_tank_days,
        alkalinity_kg_d=n_load_kg_d * b.alkalinity_per_kg_n,
    )


def sidestream_scope(sz: SidestreamSizing, basis: SidestreamBasis = None, civil_basis=None, motor_margin: float = 1.10) -> dict:
    """
    BoQ content for a sized sidestream plant, for a builder to append:
      B, C, E, F   lists of (description, quantity, unit, basis)
      motors       core.boq MotorGroup list (also listed in C)
      instruments  list of (name, number, basis)
      concrete     m³ of structural concrete in the E lines
    """
    import math
    from core.boq.boq import CivilBasis
    from core.boq.me_scope import MotorGroup, std_motor
    b = basis or SidestreamBasis()
    cb = civil_basis or CivilBasis()
    out = {"B": [], "C": [], "E": [], "F": [], "motors": [], "instruments": [], "concrete": 0.0}

    def box(n, volume_total, depth):
        plan = volume_total / n / depth
        w = math.sqrt(plan / 2.0); l = 2.0 * w
        wall_h = depth + cb.freeboard_m
        wall_len = 2.0 * (l + w)
        wall = wall_len * wall_h * cb.wall_thickness_m * n
        sl, sw = l + 2 * cb.wall_thickness_m, w + 2 * cb.wall_thickness_m
        slab = sl * sw * cb.base_slab_thickness_m * n
        exc = (sl + 2 * cb.working_space_m) * (sw + 2 * cb.working_space_m) * (cb.buried_fraction * wall_h + cb.base_slab_thickness_m) * n
        return l, w, wall, slab, 2.0 * wall_len * wall_h * n, exc

    def civil(name, n, volume, depth, word):
        l, w, wall, slab, form, exc = box(n, volume, depth)
        shape = f"{n} {word}, {l:.1f} m × {w:.1f} m, {depth:g} m water depth"
        out["E"] += [
            (f"{name}: wall concrete", wall, "m³", shape),
            (f"{name}: base slab concrete", slab, "m³", f"{cb.base_slab_thickness_m} m slab"),
            (f"{name}: wall formwork", form, "m²", "both faces"),
            (f"{name}: reinforcement", (wall + slab) * cb.reinforcement_kg_per_m3 / 1000.0, "t", f"{cb.reinforcement_kg_per_m3:g} kg/m³"),
            (f"{name}: bulk excavation", exc, "m³", f"{cb.buried_fraction:.0%} buried"),
        ]
        out["concrete"] += wall + slab
        return shape

    def motor(desc, n_duty, n_standby, duty_kw, detail, vsd=True, absorbed=None):
        rating = std_motor(max(duty_kw, 0.1) * motor_margin)
        out["motors"].append(MotorGroup(desc, n_duty, n_standby, rating,
                                        n_duty * duty_kw if absorbed is None else absorbed, vsd, detail))
        cfg = f"{n_duty} duty" + (f" + {n_standby} standby" if n_standby else ", no installed standby")
        out["C"].append((f"{desc}: {rating:g} kW each", n_duty + n_standby, "No.", f"{cfg}; {detail}"))

    load_src = "estimated from feed nitrogen" if sz.load_estimated else "from the mass balance"
    flow_src = f"estimated at {b.liquor_ammonia_mg_l:,.0f} mg/L ammonia-N" if sz.flow_estimated else "from the mass balance"
    shape = civil("Sidestream reactors", sz.reactors, sz.reactor_volume_m3, b.reactor_swd_m, "reactors")
    out["B"].append(("Sidestream nitrogen treatment reactors", sz.reactor_volume_m3, "m³",
                     f"{sz.n_load_kg_d:,.0f} kg ammonia-N/d ({load_src}) at {b.volumetric_loading_kg_n_m3_d:g} kg N/m³·d; {shape}"))
    shape = civil("Liquor balance tank", 1, sz.balance_tank_m3, b.balance_tank_swd_m, "tank")
    out["B"].append(("Sidestream liquor balance tank", sz.balance_tank_m3, "m³",
                     f"{b.balance_tank_days:g} day of {sz.flow_m3_d:,.0f} m³/d ({flow_src}); {shape}"))
    motor("Sidestream aeration blowers", 1, 1, sz.blower_kw,
          f"{sz.air_nm3_h:,.0f} Nm³/h at {b.blower_pressure_kpa:g} kPa for {sz.o2_kg_d:,.0f} kg O₂/d × {b.peak_load_factor:g}",
          absorbed=sz.blower_kw / b.peak_load_factor)
    out["C"].append(("Sidestream fine-bubble diffuser grids", sz.reactors, "No.", "one per reactor"))
    motor("Sidestream reactor mixers", sz.reactors, 0, sz.mixer_kw_each, f"{b.mixing_w_m3:g} W/m³", vsd=False)
    motor("Sidestream feed pumps", 1, 1, max(1.5, sz.flow_m3_d / 24.0 * 0.05), f"{sz.flow_m3_d / 24.0:,.1f} m³/h average")
    out["C"].append(("Sidestream decanters", sz.reactors, "No.", "one per reactor"))
    out["C"].append(("Alkalinity storage and dosing system", 1, "No.",
                     f"{sz.alkalinity_kg_d:,.0f} kg CaCO₃ equivalent per day"))
    out["instruments"] += [
        ("Sidestream dissolved oxygen probes", sz.reactors, "one per reactor"),
        ("Sidestream ammonia and nitrate analysers", sz.reactors, "one per reactor"),
        ("Sidestream pH and temperature probes", sz.reactors, "one per reactor"),
        ("Sidestream level transmitters", sz.reactors + 1, "reactors and balance tank"),
        ("Sidestream flow meters", 2, "feed and air"),
    ]
    out["F"] += [
        ("Sidestream ammonia-N treated", sz.n_load_kg_d * 365.0 / 1000.0, "t N/yr", load_src),
        ("Sidestream alkalinity", sz.alkalinity_kg_d * 365.0 / 1000.0, "t CaCO₃/yr", f"{b.alkalinity_per_kg_n:g} kg per kg ammonia-N"),
        ("Sidestream aeration electricity", sz.blower_kw / b.peak_load_factor * 8.76, "MWh/yr", "blower at average load × 8,760 h"),
    ]
    return out
