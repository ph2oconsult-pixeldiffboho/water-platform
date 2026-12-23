"""Blower power from air flow and pressure. Shared by the MBR process models and the BoQ."""


def adiabatic_blower_kw(air_nm3_h: float, gauge_kpa: float, efficiency: float = 0.70,
                        inlet_c: float = 20.0) -> float:
    """
    Shaft power (kW) for adiabatic compression of air from atmosphere.
    P = w R T1 / (n e) x [(p2/p1)^n - 1], n = 0.283 (Metcalf & Eddy form).
    """
    w = air_nm3_h * 1.293 / 3600.0                       # kg/s
    n = 0.283
    ratio = (101.325 + gauge_kpa) / 101.325
    return w * 0.287 * (273.15 + inlet_c) / (n * efficiency) * (ratio ** n - 1.0)


# Membrane scour air: aerators at the base of the cassettes, about 3 m submergence plus losses.
SCOUR_PRESSURE_KPA = 40.0
SCOUR_BLOWER_EFFICIENCY = 0.70


def scour_kwh_per_nm3(gauge_kpa: float = SCOUR_PRESSURE_KPA, efficiency: float = SCOUR_BLOWER_EFFICIENCY) -> float:
    return adiabatic_blower_kw(1.0, gauge_kpa, efficiency)
