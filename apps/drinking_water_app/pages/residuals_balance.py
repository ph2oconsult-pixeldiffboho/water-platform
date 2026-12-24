"""AquaPoint page: residuals system matched to the main process, its balance and zero discharge sizing."""
import streamlit as st

from ..ui_helpers import info_box, warning_box, success_box
from ..engine.residuals_balance import (ResidualsBasis, ResidualsCase, simulate_residuals, select_residuals_system,
                                        size_for_zero_discharge, steady_requirement)

_CLARIFIERS = {"none": "No clarifier (direct filtration)", "sedimentation": "Sedimentation", "daf": "DAF, float scraped",
               "daff": "DAFF, float flooded off", "densadeg": "Densadeg", "actiflo": "Actiflo", "actiflo_carb": "Actiflo Carb"}
_DEWATERING = {"centrifuge": "Centrifuges", "none": "None: liquid sludge off site or to lagoons"}


def _num(label, key, value, lo=0.0, hi=1e7, step=None, help=None):
    return st.number_input(label, min_value=lo, max_value=hi, value=value, step=step, key=key, help=help)


def _fill_from_analysis(case: dict) -> None:
    """Put the train analysis values into the inputs (runs before the widgets are drawn)."""
    st.session_state["rb_flow"] = float(case["flow_ml_d"])
    st.session_state["rb_kgml"] = float(case["solids_kg_ml"])
    st.session_state["rb_share"] = 100.0 * float(case["share_to_filters"])
    st.session_state["rb_washes"] = int(case["washes_per_day"])
    st.session_state["rb_washv"] = float(case["wash_volume_kl"])
    st.session_state["rb_evflow"] = float(case["flow_ml_d"])
    st.session_state["rb_evkgml"] = float(case["solids_kg_ml"])
    st.session_state["rb_evw"] = int(case["washes_per_day"])
    st.session_state["rb_clar"] = case.get("clarifier") if case.get("clarifier") in _CLARIFIERS else "none"


def flowsheet_dot(system: dict, need: dict) -> str:
    """The selected system as a flowsheet, with the daily flows in kL/d."""
    f = lambda v: f"{v:,.0f}"
    lam, thick, cent = bool(need["lamella_feed_kl_d"]), system["thickener"], system["centrate_to"] is not None
    L = ['digraph G { rankdir=LR; node [shape=box, style="rounded", fontsize=10]; edge [fontsize=9];',
         'filters [label="Filters"]; wwt [label="Wash water\\nrecovery tank"]; tank [label="Sludge tank"];',
         'ret [label="Supernatant\\nreturn tank"]; head [label="Head of plant", shape=plaintext];',
         f'filters -> wwt [label="wash water {f(need["wash_water_kl_d"])}"];',
         f'ret -> head [label="one return {f(need["return_to_inlet_kl_d"])}", penwidth=2];']
    if system.get("reservoir_return"):
        L += ['resv [label="Raw water\nreservoir", shape=plaintext];',
              f'ret -> resv [label="above the cap or off spec {f(need["return_to_reservoir_kl_d"])}", style=dashed];']
    if lam:
        L += ['lam [label="Wash water\\nlamella"];', f'wwt -> lam [label="{f(need["lamella_feed_with_centrate_kl_d"])}"];',
              f'lam -> ret [label="overflow {f(need["lamella_return_kl_d"])}"];']
    if thick:
        L += ['thk [label="Gravity\\nthickener"];', f'thk -> ret [label="supernatant {f(need["thickener_supernatant_kl_d"])}"];',
              f'thk -> tank [label="thickened {f(need["thickened_sludge_kl_d"])}"];',
              ('lam -> thk [label="lamella sludge"];' if lam else 'wwt -> thk;')]
    if need["clarifier_sludge_kl_d"] > 0:
        L += ['clar [label="Clarifier"];',
              f'clar -> {"tank" if system["clarifier_sludge_direct"] else "thk"} [label="sludge {need["clarifier_sludge_pct"]:g}% {f(need["clarifier_sludge_kl_d"])}"];']
    if cent:
        L += ['cen [label="Centrifuges"]; cake [label="Cake off site", shape=plaintext];',
              f'tank -> cen [label="{f(need["sludge_tank_feed_kl_d"])}"];', f'cen -> cake [label="{need["cake_wet_t_d"]:,.1f} t/d"];',
              f'cen -> {"wwt" if lam else "thk"} [label="centrate {f(need["centrate_kl_d"])}", style=dashed];']
    else:
        L += ['off [label="Liquid sludge\\noff site or lagoons", shape=plaintext];', f'tank -> off [label="{f(need["sludge_out_kl_d"])}"];']
    return "\n".join(L) + "\n}"


def render():
    st.markdown("""
        <div style="margin-bottom:1rem">
            <h2 style="color:#1a1a2e;font-size:1.4rem;font-weight:600;margin-bottom:0.3rem">Residuals balance</h2>
            <p style="color:#555;font-size:0.9rem;margin:0">
                The residuals system that matches the main process: wash water and clarifier sludge kept apart,
                one capped supernatant return, sludge tank and dewatering. Sizes it for no discharge, or checks an existing one.
            </p>
        </div>
    """, unsafe_allow_html=True)
    info_box("The flow, solids production, clarifier, share reaching the filters, washes a day and wash volume can be taken "
             "from the last train analysis and its filter capacity check, then changed here. Sludge concentrations and unit "
             "performance are planning values: see the values register, and confirm them with suppliers.")

    b0 = ResidualsBasis()
    linked = (st.session_state.get("last_results") or {}).get("residuals_balance")
    if linked:
        st.caption("Last train analysis: " + linked["source"])
        for n in linked.get("notes", []):
            warning_box(n)
        st.button("Use the last train analysis", key="rb_fill", on_click=_fill_from_analysis, args=(linked["case"],))
    else:
        st.caption("No train analysis with filters has been run in this session, so the values below are examples.")
    mode = st.radio("Purpose", ["Size for zero liquid discharge", "Check an existing system"], key="rb_mode", horizontal=True)
    sizing = mode.startswith("Size")

    c1, c2, c3 = st.columns(3)
    with c1:
        flow = _num("Raw water treated (ML/d)", "rb_flow", 100.0, 0.1, 5000.0)
        kgml = _num("Dry solids produced (kg/ML)", "rb_kgml", 16.0, 0.0, 2000.0)
        clar = st.selectbox("Clarifier", list(_CLARIFIERS), index=1, format_func=_CLARIFIERS.get, key="rb_clar",
                            help="Sets the sludge concentration as drawn off, and with it whether the sludge is thickened.")
        share = _num("Share of solids reaching the filters (%)", "rb_share", 10.0, 0.0, 100.0,
                     help="100 with no clarifier. With a clarifier, the carryover share.") / 100.0
    with c2:
        washes = int(_num("Filter washes a day", "rb_washes", 8, 0, 500, 1))
        washv = _num("Volume of one wash (kL)", "rb_washv", 250.0, 0.0, 5000.0, help="Include drain down and any filter to waste.")
        lam = st.checkbox("Wash water has its own lamella", value=True, key="rb_lam",
                          help="Lamella overflow is returned; only the lamella sludge goes to the thickeners.")
        dew = st.selectbox("Dewatering", list(_DEWATERING), format_func=_DEWATERING.get, key="rb_dew")
    with c3:
        cap_pct = _num("Return cap (% of raw water, 0 = none)", "rb_cappct", b0.return_cap_share * 100, 0.0, 100.0)
        lim = _num("Fixed return limit as well (L/s, 0 = none)", "rb_lim", 0.0, 0.0, 5000.0)
        resv = st.checkbox("Reservoir return available", value=False, key="rb_resv",
                           help="Supernatant the inlet cannot take, or that is off specification, is pumped back to the raw "
                                "water reservoir. Nothing leaves the site as liquid.")
        resv_lim = _num("Reservoir return limit (L/s, 0 = size it)", "rb_resvlim", 0.0, 0.0, 5000.0) if resv else 0.0
        area = _num("Thickener area (m², 0 = not limiting)", "rb_area", 0.0, 0.0, 1e5)
        days = int(_num("Run length (days)", "rb_days", 28, 2, 120, 1))
        storage = None if sizing else _num("Storage, all three tanks (kL)", "rb_store", 1500.0, 0.0, 1e7)
    if clar == "none":
        share = 1.0

    with st.expander("Dirty water event, return outage and lagoons"):
        e1, e2, e3 = st.columns(3)
        with e1:
            ev_h = int(_num("Event length (hours, 0 = none)", "rb_evh", 0, 0, 5000, 1))
            ev_start = int(_num("Event starts at hour", "rb_evs", 72, 0, 5000, 1))
            ev_flow = _num("Event raw water (ML/d)", "rb_evflow", flow, 0.0, 5000.0)
        with e2:
            ev_kgml = _num("Event dry solids (kg/ML)", "rb_evkgml", kgml, 0.0, 5000.0)
            ev_w = int(_num("Event washes a day", "rb_evw", washes, 0, 500, 1))
        with e3:
            out_h = int(_num("Return to the inlet out of service or off spec (hours, 0 = none)", "rb_outh", 0, 0, 5000, 1))
            out_start = int(_num("Outage starts at hour", "rb_outs", 240, 0, 5000, 1))
            lag_v = _num("Sludge lagoon volume (kL, 0 = not tracked)", "rb_lagv", 0.0, 0.0, 1e8)
            lag_d = _num("Lagoon feed lost as decant and evaporation (%)", "rb_lagd", 0.0, 0.0, 100.0) / 100.0

    with st.expander("Planning values"):
        p1, p2, p3 = st.columns(3)
        with p1:
            clr = _num("Clarifier sludge as drawn (% dry solids, 0 = by clarifier type)", "rb_clr", 0.0, 0.0, 15.0,
                       help="By type: " + "; ".join(f"{_CLARIFIERS.get(k, k)} {v:g}" for k, v in b0.clarifier_sludge_pct_by_type.items()))
            dmin = _num("Sludge above this goes straight to the sludge tank (%)", "rb_dmin", b0.direct_dewatering_min_pct, 0.1, 15.0)
        with p2:
            lam_s = _num("Lamella: share of wash water leaving as sludge (%)", "rb_lams", b0.lamella_sludge_share * 100, 0.5, 50.0) / 100.0
            lam_c = _num("Lamella: solids capture (%)", "rb_lamc", b0.lamella_capture * 100, 1.0, 100.0) / 100.0
            rise = _num("Thickener rise rate (m/h)", "rb_rise", b0.thickener_rise_m_h, 0.1, 10.0)
        with p3:
            cap = _num("Thickener solids capture (%)", "rb_cap", b0.thickener_capture * 100, 1.0, 100.0) / 100.0
            thk = _num("Thickened sludge (% dry solids)", "rb_thk", b0.thickened_solids_pct, 0.05, 30.0)
            ccap = _num("Centrifuge solids capture (%)", "rb_ccap", b0.centrifuge_capture * 100, 1.0, 100.0) / 100.0
            cake = _num("Cake (% dry solids)", "rb_cake", b0.cake_solids_pct, 5.0, 45.0)
    basis = ResidualsBasis(thickener_capture=cap, thickened_solids_pct=thk, thickener_rise_m_h=rise, lamella_sludge_share=lam_s,
                           lamella_capture=lam_c, direct_dewatering_min_pct=dmin, centrifuge_capture=ccap, cake_solids_pct=cake)

    case = ResidualsCase(flow_ml_d=flow, solids_kg_ml=kgml, washes_per_day=washes, wash_volume_kl=washv,
                         share_to_filters=share, clarifier=None if clar == "none" else clar,
                         clarifier_sludge_pct=clr or None, wash_water_lamella=lam, dewatering=dew,
                         return_cap_share=(cap_pct / 100.0) if cap_pct > 0 else None, return_limit_l_s=lim or None,
                         thickener_area_m2=area or None, storage_kl=storage, days=days, event_start_h=ev_start, event_hours=ev_h,
                         event_flow_ml_d=ev_flow, event_solids_kg_ml=ev_kgml, event_washes_per_day=ev_w,
                         outage_start_h=out_start, outage_hours=out_h, reservoir_return=resv,
                         reservoir_limit_l_s=resv_lim or None, lagoon_volume_kl=lag_v, lagoon_decant_share=lag_d)
    try:
        system = select_residuals_system(case, basis)
        need = steady_requirement(case, basis)
        if sizing:
            z = size_for_zero_discharge(case, basis); run = z["run"]
        else:
            z = None; run = simulate_residuals(case, basis)
    except Exception as exc:                                              # noqa: BLE001
        warning_box("The balance could not be run: %s" % exc)
        return

    st.markdown("#### Residuals system selected")
    st.write(system["description"])
    try:
        st.graphviz_chart(flowsheet_dot(system, need), use_container_width=True)
        st.caption("Flows are kL/d in normal conditions with nothing held back.")
    except Exception:                                                     # the drawing is not the result
        pass

    st.markdown("#### Result")
    if need["return_over_cap"] and resv:
        info_box("The return needed is %.1f%% of raw water, above the %.0f%% cap: %s L/s goes back to the reservoir in normal "
                 "conditions." % (100 * need["return_share_of_flow"], cap_pct, f"{need['return_to_reservoir_l_s']:,.1f}"))
    elif need["return_over_cap"]:
        warning_box("The return needed is %.1f%% of raw water, above the %.0f%% cap. The wash water has to come down, or "
                    "not all of it can be returned." % (100 * need["return_share_of_flow"], cap_pct))
    if sizing:
        if z["contained"]:
            success_box("Zero liquid discharge: %s kL of storage is needed for no overflow in this run: wash water tank %s kL, "
                        "thickener feed %s kL, sludge tank %s kL." % tuple(f"{v:,.0f}" for v in (
                            z["storage_needed_kl"], z["wash_water_tank_kl"], z["thickener_feed_tank_kl"], z["sludge_tank_kl"])))
        else:
            warning_box("Zero liquid discharge cannot be met at any tank size with these settings: the stored volume "
                        "is still rising by %s kL a day at the end of the run." % f"{z['growth_kl_d']:,.0f}")
        for n in z["notes"]:
            warning_box(n)
    else:
        if run["overflow_kl"] > 1e-6:
            warning_box("The storage overflows: %s kL over the run, first at hour %d."
                        % (f"{run['overflow_kl']:,.0f}", run["first_overflow_h"]))
        else:
            success_box("No overflow in this run. The storage peaks at %s kL." % f"{run['peak_stored_kl']:,.0f}")

    m = st.columns(4)
    m[0].metric("Return needed", f"{need['return_l_s']:,.1f} L/s",
                help="Normal conditions, nothing held back.")
    m[1].metric("Return, share of raw water", f"{100 * (need['return_share_of_flow'] or 0):.1f}%",
                help="Cap %s." % (f"{cap_pct:g}%" if cap_pct > 0 else "not applied"))
    m[2].metric("Thickener area needed", f"{need['thickener_area_m2']:,.0f} m²", help="At %.1f m/h." % rise)
    m[3].metric("To the sludge tank", f"{need['sludge_tank_feed_kl_d']:,.0f} kL/d",
                help="At %.1f%% solids." % (need["sludge_tank_feed_pct"] or 0))
    m2 = st.columns(4)
    if need["cake_wet_t_d"] is not None:
        m2[0].metric("Cake", f"{need['cake_wet_t_d']:,.1f} t/d", help="%s kg dry solids a day at %g%% solids." % (f"{need['cake_dry_solids_kg_d']:,.0f}", cake))
    else:
        m2[0].metric("Liquid sludge out", f"{need['sludge_out_kl_d']:,.0f} kL/d")
    m2[1].metric("Return achieved, peak", f"{run['return_l_s_peak']:,.1f} L/s")
    if resv:
        r = st.columns(4)
        r[0].metric("To the reservoir, peak", f"{run['reservoir_l_s_peak']:,.1f} L/s", help="Size the reservoir return pumps and main for this.")
        r[1].metric("To the reservoir, average", f"{run['reservoir_l_s_avg']:,.1f} L/s")
        r[2].metric("Hours pumping to the reservoir", f"{run['reservoir_hours']:,d}", help="Of %d hours in the run." % run["hours"])
        r[3].metric("Share of the return", f"{100 * run['reservoir_share_of_return']:.1f}%")
    if run["thickener_rise_m_h_peak"] is not None:
        m2[2].metric("Thickener peak rise rate", f"{run['thickener_rise_m_h_peak']:.2f} m/h")
    if run.get("lagoon"):
        d = run["lagoon"]["days_to_fill"]
        m2[3].metric("Lagoons", "not filling" if d is None else f"{d:,.0f} days to fill")

    st.markdown("#### Stored volume, all three tanks (kL)")
    st.line_chart({"Stored volume": run["stored_kl"]})
    ok = abs(run["water_balance_kl"]) < 1e-3 and abs(run["solids_balance_kg"]) < 1e-3
    st.caption("Model checks: %s (water and dry solids balance over the run)." % ("pass" if ok else "FAIL, results not valid"))
    st.caption("Limits: one hour steps; washes spread evenly over the day; lamella, thickener and centrifuge as capture shares "
               "and concentrations, not settling or machine models; solids in the return are not added back to the raw water; "
               "storage for outages and events must be tested by entering them. Lagoon drying is not modelled.")
