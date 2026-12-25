"""
Carbonaceous oxygen demand.

The oxygen used to oxidise organic matter is the ultimate (biodegradable COD) demand removed, less the oxygen
equivalent of the cells that leave as sludge (Metcalf & Eddy, Ro = Q(S0 - S) - 1.42 Px). S0 and S are ultimate
demand, not five-day BOD: five-day BOD is about 0.68 of ultimate for domestic sewage, so the BOD removed is
divided by that before the cell credit is taken. Using five-day BOD directly understates the demand by a third
or more.
"""
from __future__ import annotations

BOD5_TO_ULTIMATE = 0.68          # five-day BOD as a share of ultimate BOD, domestic sewage
O2_PER_KG_VSS = 1.42             # kg oxygen equivalent per kg of cells (VSS)

# Aeration efficiency of fine bubble diffused air before the alpha factor: kg of oxygen per kWh at the blower,
# at the operating dissolved oxygen. Each technology multiplies it by its own alpha (0.55 for conventional
# activated sludge, giving 1.5 kg/kWh in the process). The earlier value of 1.8 was already close to a field
# figure, so applying alpha to it discounted twice; that hid an oxygen demand which was a third too low.
STANDARD_AERATION_EFFICIENCY_KG_O2_KWH = 2.7


def carbonaceous_o2_kg_d(bod5_removed_kg_d: float, y_obs_kg_vss_per_kg_bod5: float,
                         bod5_to_ultimate: float = BOD5_TO_ULTIMATE) -> float:
    """Oxygen for carbon oxidation, kg/d. y_obs is observed yield in kg VSS per kg of five-day BOD removed."""
    if bod5_removed_kg_d <= 0:
        return 0.0
    return max(0.0, bod5_removed_kg_d / bod5_to_ultimate - O2_PER_KG_VSS * y_obs_kg_vss_per_kg_bod5 * bod5_removed_kg_d)
