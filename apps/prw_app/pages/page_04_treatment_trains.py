"""page_04_treatment_trains.py"""
import streamlit as st
from ..ui_helpers import section_header, info_box, warning_box, class_header_bar
from ..engine import CLASS_COLOURS, CCP_FRAMEWORK


def _qty(q):
    return "" if q is None else f"{q:,.0f}" if abs(q) >= 100 else f"{q:,.1f}" if abs(q) >= 10 else f"{q:,.2f}"


def _render_boq(cls, cr):
    """Unpriced bill of quantities for one class's train."""
    import pandas as pd
    from core.boq import boq_to_csv, SECTION_TITLES
    boq = getattr(cr, "boq", None)
    with st.expander(f"Bill of quantities — Class {cls}", expanded=False):
        if boq is None:
            st.error(f"Bill of quantities could not be built: {getattr(cr, 'boq_error', '') or 'no result'}")
            return
        st.caption("PurePoint does not estimate cost. The train is sized for the product water flow on the Project Setup "
                   "page from stated design rates, and listed as unpriced quantities for an estimator with local market "
                   "and project knowledge. The rates are generic concept-stage values. Not for construction.")
        st.download_button(f"⬇ Download BoQ, Class {cls} (CSV)", boq_to_csv(boq).encode("utf-8-sig"),
                           file_name=f"PurePoint BoQ Class {cls.replace('+', ' plus')}.csv", mime="text/csv",
                           key=f"pp_boq_csv_{cls}")
        for w in boq.warnings:
            st.warning(w)
        for letter, heading in SECTION_TITLES.items():
            rows = boq.section(letter)
            if not rows:
                continue
            st.markdown(f"**{letter}. {heading}** ({len(rows)} lines)")
            st.dataframe(pd.DataFrame([{"Ref": i.ref, "Description": i.description, "Quantity": _qty(i.quantity),
                                        "Unit": i.unit, "Basis": i.basis} for i in rows]),
                         use_container_width=True, hide_index=True)
        st.markdown("**Sizing basis**")
        for n in boq.process_assumptions + boq.me_basis_notes + boq.civil_basis_notes:
            st.markdown(f"- {n}")


def _render_boq_workbook(result):
    """One workbook with a sheet per class."""
    import os, tempfile
    from core.boq import boqs_to_xlsx
    boqs = [cr.boq for cr in result.classes.values() if getattr(cr, "boq", None) is not None]
    if not boqs:
        return
    st.markdown("---")
    with tempfile.TemporaryDirectory() as d:
        path = boqs_to_xlsx(boqs, os.path.join(d, "boq.xlsx"))
        with open(path, "rb") as fh:
            data = fh.read()
    st.download_button("⬇ Download BoQ, all classes (Excel)", data, file_name="PurePoint BoQ all classes.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="pp_boq_xlsx")


def render_treatment_trains():
    result = st.session_state.get("purepoint_result")
    if result is None:
        st.warning("Run the assessment first.")
        return

    st.markdown("## Treatment Trains")
    st.markdown(
        "Minimum-sufficient treatment trains for each assessed class. "
        "Key barriers are those that carry primary LRV or chemical treatment credit."
    )

    # Treatment trains
    for cls, cr in result.classes.items():
        st.markdown("---")
        class_header_bar(cls)
        train = cr.train
        colour = CLASS_COLOURS.get(cls, "#8fa3b8")

        # Flow display
        steps = train.get("steps", [])
        key_barriers = train.get("key_barriers", [])

        flow_html = ""
        for i, step in enumerate(steps):
            is_key = step in key_barriers
            bg = f"{colour}22" if is_key else "#1a2636"
            border = colour if is_key else "#1e2d3d"
            text_col = colour if is_key else "#e2eaf2"
            flow_html += (
                f'<span style="background:{bg};border:1px solid {border};'
                f'border-radius:3px;padding:4px 10px;font-family:monospace;'
                f'font-size:0.8rem;color:{text_col};white-space:nowrap;">{step}</span>'
            )
            if i < len(steps) - 1:
                flow_html += '<span style="color:#4a6070;margin:0 4px;">→</span>'

        st.markdown(
            f'<div style="display:flex;flex-wrap:wrap;align-items:center;gap:4px;'
            f'padding:12px;background:#111820;border:1px solid #1e2d3d;border-radius:4px;">'
            f"{flow_html}</div>",
            unsafe_allow_html=True,
        )

        # Design note
        st.markdown(
            f'<div style="font-size:0.85rem;color:#8fa3b8;margin:8px 0 4px;">'
            f"{train.get('note', '')}</div>",
            unsafe_allow_html=True,
        )

        # Annotations
        for ann in train.get("annotations", []):
            warning_box(ann)

        _render_boq(cls, cr)

    _render_boq_workbook(result)

    # CCP framework
    st.markdown("---")
    section_header("CCP and surrogate monitoring framework", "📡")
    info_box(
        "CCPs are the critical control points where barrier performance is verified in real time. "
        "Each CCP parameter must be continuously monitored with defined alarm thresholds."
    )

    ccp_rows = result.ccp_table
    if not ccp_rows:
        ccp_rows = CCP_FRAMEWORK

    header = st.columns([2, 2.5, 2, 2, 2.5])
    header[0].markdown("**Barrier**")
    header[1].markdown("**Mechanism**")
    header[2].markdown("**CCP parameter**")
    header[3].markdown("**Operating envelope**")
    header[4].markdown("**Failure indicator / response**")

    for row in ccp_rows:
        st.markdown("---")
        cols = st.columns([2, 2.5, 2, 2, 2.5])
        cols[0].markdown(f"**{row['barrier']}**")
        cols[1].markdown(f"<span style='font-size:0.85rem'>{row['mechanism']}</span>", unsafe_allow_html=True)
        cols[2].markdown(
            f"<span style='font-size:0.85rem;color:#00b4d8;font-family:monospace'>{row['ccp']}</span>",
            unsafe_allow_html=True,
        )
        cols[3].markdown(f"<span style='font-size:0.85rem'>{row['envelope']}</span>", unsafe_allow_html=True)
        cols[4].markdown(
            f"<span style='font-size:0.85rem;color:#f05252'>{row['failure']}</span>",
            unsafe_allow_html=True,
        )
