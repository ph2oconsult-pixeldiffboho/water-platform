"""
Mechanical and electrical scope for the bill of quantities.

The process models report absorbed power and areas. An estimator needs countable
equipment: how many units, duty and standby, what rating, and the electrical system
that follows from the motor list. This module applies stated, editable rules (MEBasis)
to get there. Nothing here is priced.

Detailed rules cover the suspended-growth family (BNR, MABR + BNR, IFAS, integrated MBR,
BNR + MBR hybrid, granular sludge). Other technologies get a generic treatment: each
powered item becomes a duty/standby motor group.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

STANDARD_MOTORS_KW = [0.37, 0.55, 0.75, 1.1, 1.5, 2.2, 3.0, 4.0, 5.5, 7.5, 11, 15, 18.5, 22, 30, 37, 45,
                      55, 75, 90, 110, 132, 160, 200, 250, 315, 355, 400, 450, 500, 560, 630, 710, 800]
STANDARD_KVA = [100, 160, 200, 315, 500, 750, 1000, 1500, 2000, 2500, 3000]

DETAILED_FAMILY = ("bnr", "mabr_bnr", "ifas_mbbr", "mbr", "bnr_mbr", "granular_sludge")
MEMBRANE_TECHS = ("mbr", "bnr_mbr")

# Return and internal recycle as multiples of average flow. (return, nitrate recycle)
RECYCLE_RATIOS = {
    "bnr": (1.0, 4.0), "mabr_bnr": (1.0, 3.0), "ifas_mbbr": (1.0, 0.0),
    "bnr_mbr": (0.5, 4.0), "mbr": (4.0, 4.0), "granular_sludge": (0.0, 0.0),
}


@dataclass
class MEBasis:
    """Sizing rules for mechanical and electrical scope. All editable."""
    # blowers
    process_air_peak_factor: float = 1.5        # peak oxygen demand / average
    scour_air_margin: float = 1.10
    scour_pressure_kpa: float = 40.0            # gauge, membrane submergence plus losses
    blower_efficiency: float = 0.70
    motor_margin: float = 1.10                  # motor rating over duty shaft power
    blower_standby: int = 1
    # air
    sote_per_m: float = 0.06                    # fine bubble, clean water, per m submergence
    diffuser_height_m: float = 0.3
    do_driving_force: float = 0.75              # (Cs - C)/Cs at the DO setpoint
    o2_per_nm3_air_kg: float = 0.300
    air_per_diffuser_nm3_h: float = 4.0         # at peak
    # mixers
    mixing_w_per_m3: float = 8.0
    max_volume_per_mixer_m3: float = 500.0
    default_unaerated_fraction: float = 0.30
    # pumps
    pump_efficiency: float = 0.70
    recycle_pump_efficiency: float = 0.60
    return_capacity_factor: float = 1.5         # installed return capacity / average return flow
    ras_head_m: float = 4.0
    mlr_head_m: float = 1.0
    was_head_m: float = 10.0
    permeate_head_m: float = 10.0
    was_hours_per_day: float = 8.0
    min_pump_motor_kw: float = 1.5
    # membranes
    max_area_per_membrane_train_m2: float = 12000.0
    min_membrane_trains: int = 2
    # small drives
    scraper_drive_kw: float = 0.75
    fine_screen_drive_kw: float = 2.2
    # electrical
    demand_factor: float = 0.85                 # maximum demand / duty installed rating
    power_factor: float = 0.90
    small_power_allowance: float = 0.10         # lighting, small power, controls on top of motors
    transformer_spare: float = 1.25
    io_per_vsd: int = 8
    io_per_dol: int = 5
    io_per_instrument: int = 2
    io_per_valve: int = 4
    io_spare: float = 1.20

    def notes(self) -> List[str]:
        return [
            f"Blowers: process air sized for {self.process_air_peak_factor:g} × average oxygen demand; "
            f"scour air for {self.scour_air_margin:g} × the scour rate, with blower power from adiabatic compression to "
            f"{self.scour_pressure_kpa:g} kPa gauge at {self.blower_efficiency:g} efficiency. Two duty units up to 200 kW duty, three up to 600 kW, "
            f"four above; {self.blower_standby} standby per group. All on variable speed drives.",
            f"Motor ratings are the next standard size above duty shaft power × {self.motor_margin:g}.",
            f"Air flow: clean-water transfer {self.sote_per_m:.0%} per m of submergence, alpha from the process model, "
            f"driving-force factor {self.do_driving_force:g}, {self.o2_per_nm3_air_kg:g} kg O2 per Nm³. "
            f"Diffusers at {self.air_per_diffuser_nm3_h:g} Nm³/h each at peak.",
            f"Mixers: {self.mixing_w_per_m3:g} W/m³ of unaerated volume, one per train and at most "
            f"{self.max_volume_per_mixer_m3:g} m³ each; no installed standby (hold a spare).",
            f"Return pumps: installed for {self.return_capacity_factor:g} × average return flow at {self.ras_head_m:g} m, "
            f"efficiency {self.pump_efficiency:g}, one standby. Internal recycle at {self.mlr_head_m:g} m, one per train, "
            "no installed standby. Recycle ratios are listed against each line.",
            f"Waste sludge pumps run {self.was_hours_per_day:g} h/d at {self.was_head_m:g} m, one duty one standby. "
            f"Permeate pumps: peak flow at {self.permeate_head_m:g} m, one per membrane train plus one standby.",
            f"Membrane trains: at least {self.min_membrane_trains}, at most {self.max_area_per_membrane_train_m2:,.0f} m² each.",
            f"Electrical: maximum demand = duty motor ratings × {self.demand_factor:g} + {self.small_power_allowance:.0%} "
            f"small power, at power factor {self.power_factor:g}. Two transformers, each rated for the whole demand × "
            f"{self.transformer_spare:g}. Standby generator rated for the whole demand; whether one is needed is a project decision.",
            f"Control: {self.io_per_vsd} I/O per variable speed drive, {self.io_per_dol} per direct-on-line starter, "
            f"{self.io_per_instrument} per instrument, {self.io_per_valve} per actuated valve or penstock, × {self.io_spare:g} spare.",
            "Head, efficiency and standby rules are generic. Confirm against the hydraulic profile and the client's redundancy standard.",
        ]


@dataclass
class MotorGroup:
    description: str
    n_duty: int
    n_standby: int
    rating_kw: float            # each
    absorbed_avg_kw: float      # whole group at average conditions
    vsd: bool = True
    detail: str = ""

    @property
    def n(self) -> int:
        return self.n_duty + self.n_standby


def std_motor(kw: float) -> float:
    for s in STANDARD_MOTORS_KW:
        if s >= kw - 1e-9:
            return float(s)
    return float(math.ceil(kw / 50.0) * 50)


def std_kva(kva: float) -> Tuple[int, float]:
    """Returns (number of units, rating each) using standard sizes."""
    for s in STANDARD_KVA:
        if s >= kva:
            return 1, float(s)
    n = int(math.ceil(kva / STANDARD_KVA[-1]))
    return n, float(STANDARD_KVA[-1])


def _n_duty_blowers(peak_kw: float) -> int:
    return 2 if peak_kw <= 200 else 3 if peak_kw <= 600 else 4


def adiabatic_blower_kw(air_nm3_h: float, gauge_kpa: float, efficiency: float, inlet_c: float = 20.0) -> float:
    """Shaft power for adiabatic compression of air from atmosphere (Metcalf & Eddy form)."""
    w = air_nm3_h * 1.293 / 3600.0                               # kg/s
    n = 0.283
    ratio = (101.325 + gauge_kpa) / 101.325
    return w * 0.287 * (273.15 + inlet_c) / (n * efficiency) * (ratio ** n - 1.0)


def _pump_kw(flow_m3_d: float, head_m: float, eff: float) -> float:
    return flow_m3_d / 86400.0 * 1000.0 * 9.81 * head_m / 1000.0 / eff


def membrane_trains(area_m2: float, mb: MEBasis) -> int:
    return max(mb.min_membrane_trains, int(math.ceil(area_m2 / mb.max_area_per_membrane_train_m2)))


def mechanical_scope(code: str, t: Any, q_avg_mld: float, q_peak_mld: float, n_trains: int,
                     n_clarifiers: int, swd_m: float, main_tank_m3: float,
                     mb: MEBasis) -> Tuple[List[Tuple[str, float, str, str]], List[MotorGroup], Dict[str, int]]:
    """
    Returns (lines, motors, counts).
      lines  : (description, quantity, unit, basis) for non-motor mechanical items
      motors : MotorGroup list
      counts : valves, membrane_trains, aerated_trains ... for the electrical and instrument lists
    """
    lines: List[Tuple[str, float, str, str]] = []
    motors: List[MotorGroup] = []
    counts = {"valves": 0, "membrane_trains": 0, "trains": n_trains, "clarifiers": n_clarifiers, "detailed": 0}
    ad = t.performance.additional
    au = getattr(t, "assumptions_used", {}) or {}
    kw_items = [i for i in t.capex_items if i.unit.strip().lower().startswith("kw") and "kwh" not in i.unit.lower()]

    if code not in DETAILED_FAMILY:
        for i in kw_items:
            if i.quantity <= 0:
                continue
            rating = std_motor(max(i.quantity * 1.25, 0.37))
            motors.append(MotorGroup(i.name, 1, 1, rating, i.quantity, True,
                                     "generic rule: one duty, one standby, rated 1.25 × absorbed power"))
        return lines, motors, counts

    counts["detailed"] = 1
    Q, Qp = q_avg_mld * 1000.0, q_peak_mld * 1000.0
    mem_area = float(ad.get("membrane_area_m2") or 0.0) if code in MEMBRANE_TECHS else 0.0
    scour_kw = (t.energy.membrane_kwh_day or 0.0) / 24.0 if code in MEMBRANE_TECHS else 0.0
    sae = float(au.get("sae_process_kg_o2_kwh") or au.get("sae_process") or 0.99)
    alpha = float(au.get("alpha_factor") or 0.55)
    aote = mb.sote_per_m * max(swd_m - mb.diffuser_height_m, 1.0) * alpha * mb.do_driving_force

    # ── blowers ──────────────────────────────────────────────────────────────
    peak_process_air = 0.0
    for i in kw_items:
        name = i.name.lower()
        if not any(k in name for k in ("blower", "aeration", "gas supply")):
            continue
        absorbed = i.quantity
        if "scour" in name and scour_kw > 0:
            absorbed = max(i.quantity - scour_kw, 0.0)
        label = "MABR process air blowers (low pressure)" if "gas supply" in name else "Process air blowers"
        if absorbed > 0:
            peak = absorbed * mb.process_air_peak_factor
            nd = _n_duty_blowers(peak)
            rating = std_motor(peak / nd * mb.motor_margin)
            detail = f"peak duty {peak:,.0f} kW total"
            if "gas supply" not in name:
                air = absorbed * 24.0 * sae * mb.process_air_peak_factor / 24.0 / (mb.o2_per_nm3_air_kg * aote)
                peak_process_air += air
                detail += f"; {air / nd:,.0f} Nm³/h each at peak"
            motors.append(MotorGroup(label, nd, mb.blower_standby, rating, absorbed, True, detail))
    if scour_kw > 0:
        sad = float(au.get("mbr_sad_m3_m2_h") or 0.30)
        scour_air = sad * mem_area                                   # Nm³/h
        phys_kw = adiabatic_blower_kw(scour_air, mb.scour_pressure_kpa, mb.blower_efficiency)
        peak = phys_kw * mb.scour_air_margin
        nd = _n_duty_blowers(peak)
        motors.append(MotorGroup("Membrane scour air blowers", nd, mb.blower_standby,
                                 std_motor(peak / nd * mb.motor_margin), phys_kw, True,
                                 f"{scour_air * mb.scour_air_margin / nd:,.0f} Nm³/h each at {mb.scour_pressure_kpa:g} kPa "
                                 f"({sad:g} Nm³/m²·h over {mem_area:,.0f} m²); {phys_kw:,.0f} kW absorbed"))
        if scour_kw > 0 and abs(phys_kw - scour_kw) / phys_kw > 0.20:
            counts["scour_model_kw"] = int(round(scour_kw)); counts["scour_phys_kw"] = int(round(phys_kw))
    if peak_process_air > 0:
        n_diff = int(math.ceil(peak_process_air / mb.air_per_diffuser_nm3_h / 10.0) * 10)
        lines.append(("Fine bubble diffusers, with grids and droppers", n_diff, "No.",
                      f"{peak_process_air:,.0f} Nm³/h peak process air at {mb.air_per_diffuser_nm3_h:g} Nm³/h each; "
                      f"field transfer efficiency {aote:.1%}"))
        lines.append(("Peak process air flow", peak_process_air, "Nm³/h", "for air main and header sizing"))

    ras_ratio, mlr_ratio = RECYCLE_RATIOS.get(code, (1.0, 0.0))

    # ── mixers ───────────────────────────────────────────────────────────────
    if code != "granular_sludge":
        unaer = sum(float(ad.get(k) or 0.0) for k in ("v_anaerobic_m3", "v_anoxic_m3", "bnr_anoxic_volume_m3"))
        src = "anaerobic and anoxic zones from the process model"
        if unaer <= 0 and main_tank_m3 > 0 and code != "ifas_mbbr":
            unaer = main_tank_m3 * mb.default_unaerated_fraction
            src = f"{mb.default_unaerated_fraction:.0%} of the bioreactor taken as unaerated"
        if unaer > 0:
            n_mix = max(n_trains, int(math.ceil(unaer / mb.max_volume_per_mixer_m3)))
            total = unaer * mb.mixing_w_per_m3 / 1000.0
            motors.append(MotorGroup("Submersible mixers", n_mix, 0, std_motor(total / n_mix * mb.motor_margin),
                                     total, False, f"{unaer:,.0f} m³ unaerated; {src}"))

    # ── pumps ────────────────────────────────────────────────────────────────
    n_mem = membrane_trains(mem_area, mb) if mem_area > 0 else 0
    counts["membrane_trains"] = n_mem
    if ras_ratio > 0:
        nd = n_mem if code == "mbr" else max(n_clarifiers, n_mem if code == "bnr_mbr" else 0, 2)
        flow = Q * ras_ratio * mb.return_capacity_factor
        head = 3.0 if code == "mbr" else mb.ras_head_m
        each = _pump_kw(flow / nd, head, mb.pump_efficiency)
        label = "Mixed liquor return pumps (membrane tanks)" if code in MEMBRANE_TECHS else "Return activated sludge pumps"
        motors.append(MotorGroup(label, nd, 1, std_motor(max(each * mb.motor_margin, mb.min_pump_motor_kw)),
                                 _pump_kw(Q * ras_ratio, head, mb.pump_efficiency), True,
                                 f"{flow / nd / 86.4:,.0f} L/s each at {head:g} m; return ratio {ras_ratio:g} × average flow"))
    if mlr_ratio > 0:
        flow = Q * mlr_ratio
        each = _pump_kw(flow / n_trains, mb.mlr_head_m, mb.recycle_pump_efficiency)
        motors.append(MotorGroup("Internal (nitrate) recycle pumps", n_trains, 0,
                                 std_motor(max(each * mb.motor_margin, mb.min_pump_motor_kw)),
                                 _pump_kw(flow, mb.mlr_head_m, mb.recycle_pump_efficiency), True,
                                 f"{flow / n_trains / 86.4:,.0f} L/s each at {mb.mlr_head_m:g} m; recycle ratio {mlr_ratio:g} × average flow"))
    sludge = float(t.sludge.biological_sludge_kgds_day or 0.0)
    mlss = float(au.get("mlss_mg_l") or ad.get("mlss_mg_l") or 4000.0)
    if sludge > 0 and code != "granular_sludge":
        conc = mlss / 1000.0 * ((1.0 + 1.0 / ras_ratio) if (ras_ratio > 0 and code not in MEMBRANE_TECHS) else 1.0)
        was_m3_d = sludge / conc
        flow = was_m3_d * 24.0 / mb.was_hours_per_day
        each = _pump_kw(flow, mb.was_head_m, 0.5)
        motors.append(MotorGroup("Waste activated sludge pumps", 1, 1, std_motor(max(each * mb.motor_margin, mb.min_pump_motor_kw)),
                                 each * mb.was_hours_per_day / 24.0, True,
                                 f"{flow / 86.4:,.1f} L/s at {mb.was_head_m:g} m; {was_m3_d:,.0f} m³/d at {conc:,.1f} kg/m³"))
    if n_mem > 0:
        each = _pump_kw(Qp / n_mem, mb.permeate_head_m, mb.pump_efficiency)
        motors.append(MotorGroup("Permeate pumps", n_mem, 1, std_motor(max(each * mb.motor_margin, mb.min_pump_motor_kw)),
                                 _pump_kw(Q, mb.permeate_head_m, mb.pump_efficiency), True,
                                 f"{Qp / n_mem / 86.4:,.0f} L/s each at peak flow, {mb.permeate_head_m:g} m"))
        lines.append(("Membrane trains (tanks with cassettes, isolation and permeate header)", n_mem, "No.",
                      f"{mem_area / n_mem:,.0f} m² of membrane per train"))
        lines.append(("Membrane cleaning (CIP) system with chemical dosing pumps", 1, "No.", "serves all trains"))
        lines.append(("Cassette lifting crane or monorail", 1, "No.", "over the membrane tanks"))
    for i in kw_items:
        name = i.name.lower()
        if "pump" in name and code == "granular_sludge":
            motors.append(MotorGroup(i.name, 1, 1, std_motor(max(i.quantity * 1.25, mb.min_pump_motor_kw)), i.quantity, True,
                                     "generic rule: one duty, one standby"))

    # ── small drives ─────────────────────────────────────────────────────────
    if n_clarifiers > 0:
        motors.append(MotorGroup("Clarifier scraper drives", n_clarifiers, 0, mb.scraper_drive_kw,
                                 n_clarifiers * mb.scraper_drive_kw * 0.6, False, "one per clarifier"))
    for i in t.capex_items:
        if "screen" in i.name.lower() and i.unit.strip().lower().startswith("unit") and code in MEMBRANE_TECHS:
            n = int(round(i.quantity))
            motors.append(MotorGroup("Fine screen drives", max(n - 1, 1), 1 if n > 1 else 0, mb.fine_screen_drive_kw,
                                     max(n - 1, 1) * mb.fine_screen_drive_kw * 0.7, False, "one per screen"))

    # ── valves and penstocks ─────────────────────────────────────────────────
    pen = 2 * n_trains + n_clarifiers + n_mem
    lines.append(("Actuated penstocks", pen, "No.",
                  "inlet and outlet per bioreactor train; inlet per clarifier and per membrane train"))
    air_valves = 2 * n_trains + n_mem
    lines.append(("Actuated air control valves", air_valves, "No.",
                  "two aerated zones per train; one per membrane train for scour air"))
    counts["valves"] = pen + air_valves
    return lines, motors, counts


def electrical_scope(motors: List[MotorGroup], counts: Dict[str, int], code_list: List[str],
                     mb: MEBasis) -> List[Tuple[str, Optional[float], str, str]]:
    """Electrical, instrumentation and control lines derived from the motor list."""
    out: List[Tuple[str, Optional[float], str, str]] = []
    if not motors:
        return out
    connected = sum(m.n * m.rating_kw for m in motors)
    duty = sum(m.n_duty * m.rating_kw for m in motors)
    absorbed = sum(m.absorbed_avg_kw for m in motors)
    demand_kw = duty * mb.demand_factor * (1.0 + mb.small_power_allowance)
    demand_kva = demand_kw / mb.power_factor
    n_tx, tx = std_kva(demand_kva * mb.transformer_spare)
    n_gen, gen = std_kva(demand_kva)
    n_vsd = sum(m.n for m in motors if m.vsd)
    n_dol = sum(m.n for m in motors if not m.vsd)

    def sizes(vsd: bool) -> str:
        agg: Dict[float, int] = {}
        for m in motors:
            if m.vsd == vsd:
                agg[m.rating_kw] = agg.get(m.rating_kw, 0) + m.n
        return ", ".join(f"{n} × {k:g} kW" for k, n in sorted(agg.items(), reverse=True))

    out.append(("Connected motor load, all installed units", connected, "kW", "duty and standby, nameplate"))
    out.append(("Duty motor load", duty, "kW", "nameplate of duty units"))
    out.append(("Running load at average conditions", absorbed, "kW", "absorbed power from the process model and pump duties"))
    out.append(("Estimated maximum demand", demand_kva, "kVA",
                f"{demand_kw:,.0f} kW at power factor {mb.power_factor:g}; includes {mb.small_power_allowance:.0%} small power"))
    out.append(("Supply transformers", 2 * n_tx, "No.", f"{tx:,.0f} kVA each; two sets, each carrying the whole demand"))
    out.append(("Standby generator", n_gen, "No.", f"{gen:,.0f} kVA each; whole-plant rating, include only if the project requires it"))
    out.append(("Main switchboard", 1, "No.", "two incomers and bus-tie, generator changeover"))
    out.append(("Motor control centre: outgoing motor starters", n_vsd + n_dol, "No.", "total of the two lines below"))
    if n_vsd:
        out.append(("  Variable speed drives", n_vsd, "No.", sizes(True)))
    if n_dol:
        out.append(("  Direct-on-line or soft starters", n_dol, "No.", sizes(False)))
    out.append(("Local control stations and field isolators", n_vsd + n_dol, "No.", "one per motor"))

    inst = 0
    if counts.get("detailed"):
        tr, cl, mt = counts.get("trains", 0), counts.get("clarifiers", 0), counts.get("membrane_trains", 0)
        aerated = not all(c == "anmbr" for c in code_list)
        rows = [
            ("Dissolved oxygen probes", 2 * tr if aerated else 0, "two aerated zones per train"),
            ("Mixed liquor suspended solids probes", tr, "one per train"),
            ("Ammonia analysers", tr, "one per train, for aeration control"),
            ("Nitrate analysers", 1 if tr else 0, "one, on the anoxic zone or final effluent"),
            ("Magnetic flow meters", 1 + max(cl, mt, 1) + 1 + mt, "influent, return per clarifier or membrane train, waste sludge, permeate per train"),
            ("Air flow meters", tr + (mt if mt else 0), "one per train; one per membrane train for scour air"),
            ("Level transmitters", tr + mt, "one per bioreactor train and per membrane tank"),
            ("Pressure transmitters", 2 + 2 * mt, "blower headers; permeate suction and backpulse per membrane train"),
            ("Sludge blanket detectors", cl, "one per clarifier"),
            ("Permeate turbidity meters", mt, "one per membrane train"),
        ]
        for label, n, basis in rows:
            if n > 0:
                out.append((label, n, "No.", basis))
                inst += n
    else:
        out.append(("Field instruments", None, "", "not itemised for this technology; allow from the supplier's scope"))
    io = (n_vsd * mb.io_per_vsd + n_dol * mb.io_per_dol + inst * mb.io_per_instrument
          + counts.get("valves", 0) * mb.io_per_valve) * mb.io_spare
    out.append(("PLC input/output points", math.ceil(io / 10.0) * 10, "No.",
                f"{n_vsd} drives, {n_dol} starters, {inst} instruments, {counts.get('valves', 0)} actuated valves, with spare"))
    out.append(("PLC and SCADA system", 1, "No.", "plant controller with remote I/O at the motor control centre; operator workstation"))
    return out
