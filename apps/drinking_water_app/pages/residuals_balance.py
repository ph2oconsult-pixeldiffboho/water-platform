"""AquaPoint page: residuals balance (wash water and sludge) with zero discharge sizing."""
import streamlit as st

from ..ui_helpers import info_box, warning_box, success_box
from ..engine.residuals_balance import (ResidualsBasis, ResidualsCase, simulate_residuals,
                                        size_for_zero_discharge, steady_requirement)


def _num(label, key, value, lo=0.0, hi=1e7, step=None, help=None):
    return st.number_input(label, min_value=lo, max_value=hi, value=value, step=step, key=key, help=help)


_CLARIFIERS = {"none": "No clarifier (direct filtration)", "sedimentation": "Sedimentation", "daf": "DAF, float scraped",
               "daff": "DAFF, float flooded off", "densadeg": "Densadeg", "actiflo": "Actiflo", "actiflo_carb": "Actiflo Carb"}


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


def render():
    st.markdown("""
        <div style="margin-bottom:1rem">
            <h2 style="color:#1a1a2e;font-size:1.4rem;font-weight:600;margin-bottom:0.3rem">Residuals balance</h2>
            <p style="color:#555;font-size:0.9rem;margin:0">
                Wash water and sludge, hour by hour: balancing storage, thickeners, supernatant return
                and thickened sludge. Sizes a system with no discharge, or checks an existing one.
            </p>
        </div>
    """, unsafe_allow_html=True)
    info_box("The flow, solids production, share reaching the filters, washes a day and wash volume can be taken "
             "from the last train analysis and its filter capacity check, then changed here. Thickener and sludge "
             "values are planning values: see the values register.")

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
        share = _num("Share of solids reaching the filters (%)", "rb_share", 100.0, 0.0, 100.0,
                     help="100 with no clarifier. With a clarifier, the carryover share.") / 100.0
        clar = st.selectbox("Clarifier", list(_CLARIFIERS), format_func=_CLARIFIERS.get, key="rb_clar",
                            help="Sets the sludge concentration as drawn off. Sludge as thick as thickened sludge "
                                 "goes straight to sludge handling, not to the thickeners.")
    with c2:
        washes = int(_num("Filter washes a day", "rb_washes", 20, 0, 500, 1))
        washv = _num("Volume of one wash (kL)", "rb_washv", 250.0, 0.0, 5000.0,
                     help="Include drain down and any filter to waste.")
        days = int(_num("Run length (days)", "rb_days", 28, 2, 120, 1))
        lam = st.checkbox("Wash water has its own lamella", value=False, key="rb_lam",
                          help="Lamella overflow is returned; only the lamella sludge goes to the thickeners.")
    with c3:
        use_lim = st.checkbox("Return flow is limited", value=True, key="rb_uselim")
        lim = _num("Return limit (L/s)", "rb_lim", 60.0, 0.0, 5000.0) if use_lim else None
        area = _num("Thickener area (m², 0 = not limiting)", "rb_area", 0.0, 0.0, 1e5)
        storage = None if sizing else _num("Balancing storage (kL)", "rb_store", 500.0, 0.0, 1e7)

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
            out_h = int(_num("Return out of service (hours, 0 = none)", "rb_outh", 0, 0, 5000, 1))
            out_start = int(_num("Outage starts at hour", "rb_outs", 240, 0, 5000, 1))
            lag_v = _num("Sludge lagoon volume (kL, 0 = not tracked)", "rb_lagv", 0.0, 0.0, 1e8)
            lag_d = _num("Lagoon feed lost as decant and evaporation (%)", "rb_lagd", 0.0, 0.0, 100.0) / 100.0

    with st.expander("Planning values"):
        p1, p2, p3 = st.columns(3)
        with p1:
            cap = _num("Thickener solids capture (%)", "rb_cap", b0.thickener_capture * 100, 1.0, 100.0) / 100.0
            thk = _num("Thickened sludge (% dry solids)", "rb_thk", b0.thickened_solids_pct, 0.05, 30.0)
        with p2:
            clr = _num("Clarifier sludge as drawn (% dry solids, 0 = by clarifier type)", "rb_clr", 0.0, 0.0, 15.0,
                       help="By type: " + "; ".join(f"{_CLARIFIERS.get(k, k)} {v:g}" for k, v in b0.clarifier_sludge_pct_by_type.items()))
            lam_s = _num("Lamella: share of wash water leaving as sludge (%)", "rb_lams", b0.lamella_sludge_share * 100, 0.5, 50.0) / 100.0
            lam_c = _num("Lamella: solids capture (%)", "rb_lamc", b0.lamella_capture * 100, 1.0, 100.0) / 100.0
        with p3:
            rise = _num("Thickener rise rate (m/h)", "rb_rise", b0.thickener_rise_m_h, 0.1, 10.0)
    basis = ResidualsBasis(thickener_capture=cap, thickened_solids_pct=thk, thickener_rise_m_h=rise,
                           lamella_sludge_share=lam_s, lamella_capture=lam_c)

    case = ResidualsCase(flow_ml_d=flow, solids_kg_ml=kgml, washes_per_day=washes, wash_volume_kl=washv,
                         share_to_filters=share, clarifier=None if clar == "none" else clar,
                         clarifier_sludge_pct=clr or None, wash_water_lamella=lam, return_limit_l_s=lim, thickener_area_m2=area or None,
                         storage_kl=storage, days=days, event_start_h=ev_start, event_hours=ev_h,
                         event_flow_ml_d=ev_flow, event_solids_kg_ml=ev_kgml, event_washes_per_day=ev_w,
                         outage_start_h=out_start, outage_hours=out_h, lagoon_volume_kl=lag_v, lagoon_decant_share=lag_d)
    try:
        need = steady_requirement(case, basis)
        if need["feed_solids_pct"] >= thk:
            warning_box("The feed to the thickeners is already as thick as the thickened sludge, so the thickeners do no work.")
        if sizing:
            z = size_for_zero_discharge(case, basis); run = z["run"]
        else:
            z = None; run = simulate_residuals(case, basis)
    except Exception as exc:                                              # noqa: BLE001
        warning_box("The balance could not be run: %s" % exc)
        return

    if need["clarifier_sludge_bypasses_thickener"]:
        info_box("Clarifier sludge is drawn off at %g%% solids, as thick as thickened sludge, so it goes straight to sludge "
                 "handling (%s kL/d) and the thickeners take the wash water only." % (need["clarifier_sludge_pct"], f"{need['sludge_direct_kl_d']:,.0f}"))
    elif need["clarifier_sludge_kl_d"] > 0:
        st.caption("Clarifier sludge at %g%% solids goes to the thickeners: %s kL/d." % (need["clarifier_sludge_pct"], f"{need['clarifier_sludge_kl_d']:,.0f}"))
    st.markdown("#### Result")
    if sizing:
        if z["contained"]:
            success_box("Zero liquid discharge: %s kL of balancing storage is needed for no overflow in this run."
                        % f"{z['storage_needed_kl']:,.0f}")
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
                help="Normal conditions, nothing held back. %.1f%% of raw water." % (100 * (need["return_share_of_flow"] or 0)))
    m[1].metric("Thickener area needed", f"{need['thickener_area_m2']:,.0f} m²", help="At %.1f m/h." % rise)
    m[2].metric("Sludge out", f"{run['sludge_out_kl_d']:,.0f} kL/d",
                help="%s kg dry solids a day." % f"{run['sludge_dry_solids_kg_d']:,.0f}")
    m[3].metric("Wash water and sludge in", f"{run['inflow_kl_d']:,.0f} kL/d")
    m2 = st.columns(4)
    m2[0].metric("Return achieved, average", f"{run['return_l_s_avg']:,.1f} L/s")
    m2[1].metric("Return achieved, peak", f"{run['return_l_s_peak']:,.1f} L/s")
    if run["thickener_rise_m_h_peak"] is not None:
        m2[2].metric("Thickener peak rise rate", f"{run['thickener_rise_m_h_peak']:.2f} m/h")
    if run.get("lagoon"):
        d = run["lagoon"]["days_to_fill"]
        m2[3].metric("Lagoons", "not filling" if d is None else f"{d:,.0f} days to fill")

    st.markdown("#### Stored volume (kL)")
    st.line_chart({"Stored volume": run["stored_kl"]})
    ok = abs(run["water_balance_kl"]) < 1e-3 and abs(run["solids_balance_kg"]) < 1e-3
    st.caption("Model checks: %s (water and dry solids balance over the run)." % ("pass" if ok else "FAIL, results not valid"))
    st.caption("Limits: one hour steps; washes spread evenly over the day; thickeners as a capture share and a "
               "thickened concentration, not a settling model; the wash water lamella as a sludge share and a capture; clarifier "
               "sludge concentrations are planning values to confirm with the supplier; storage for outages and events must be tested by "
               "entering them. Lagoon drying is not modelled.")
