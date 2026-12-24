"""
apps/biosolids_app/pages/page_11_report.py
BioPoint V1 — Tier 1 Report Generator.
ph2o Consulting — v25B02
"""
import sys
from pathlib import Path
import streamlit as _st_real
from apps.ui.cost_wording import scrubbed as _scrubbed
from core.costing.cost_mode import costs_enabled
st = _scrubbed(_st_real)   # removes cost wording from displayed text when costs are off

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from engine.tier1_data import (
    check_data_gate, assemble_report_data, REGULATORY_CONTEXTS,
)
from engine.tier1_report import generate_tier1_report
try:
    from engine.biopoint_v2_bridge import (
        v1_data_to_v2_plant, generate_v2_report_bytes, V2_MODES, V2_MODE_LABELS,
    )
    _V2_AVAILABLE = True
except Exception as _v2_imp_err:   # V2 is optional; never take down the V1 page
    _V2_AVAILABLE = False
    _V2_IMPORT_ERROR = _v2_imp_err


REGULATORY_OPTIONS = {
    "epa_vic":      "EPA Victoria",
    "sydney_water": "Sydney Water / NSW EPA",
    "qld_des":      "Queensland DES / bulk water authority / Council",
    "sa_water":     "SA Water / EPA South Australia",
    "wa_water":     "Water Corporation WA / DWER",
    "nz":           "Watercare / NZ EPA",
    "custom":       "Custom / Specify",
}

SECTION_ICONS = {
    "mad":               ("🔬", "MAD Analyser",         "Digester physics results"),
    "comparison":        ("⚖️",  "Config Comparison",    "Four-way configuration comparison"),
    "pathway_rankings":  ("📊", "Pathway Rankings",     "Full pathway scoring"),
    "drying":            ("🔥", "Drying & Coupling",    "Thermal drying options"),
    "its_pfas":          ("🛡️",  "ITS & PFAS",          "Regulatory pathway analysis"),
    "pyrolysis":         ("📈", "Pyrolysis",            "Pyrolysis envelope"),
    "carbon_ghg":        ("🌍", "Carbon & GHG",        "Unified GHG picture"),
}


def render():
    st.header("📋 Tier 1 Report")
    st.caption(
        "Generates a full Tier 1 MAD & THP screening assessment. "
        "Requires the MAD Analyser and Config Comparison to be run first."
    )

    ss = st.session_state

    # ── Data gate ──────────────────────────────────────────────────────────
    gate = check_data_gate(ss)

    # Always show data availability
    st.subheader("Data availability")
    cols = st.columns(4)
    for idx, (key, (icon, label, desc)) in enumerate(SECTION_ICONS.items()):
        available = gate.available.get(key, False)
        required  = key in ("mad", "comparison")
        with cols[idx % 4]:
            st.markdown(
                f"{'✅' if available else '🔴' if required else '⬜'} "
                f"**{icon} {label}**"
                f"{' *(required)*' if required else ' *(optional)*'}"
            )
            st.caption(desc)

    # Hard gate
    if not gate.passed:
        st.error("**Report cannot be generated — complete these steps first:**")
        for m in gate.missing:
            st.markdown(f"❌  {m}")
        st.info(
            "**Workflow:** run 🔬 MAD Analyser → then ⚖️ Config Comparison "
            "(click **Run Comparison**) → then return here.",
            icon="👆",
        )
        return

    if gate.warnings:
        with st.expander("⚠️  Optional sections will be omitted", expanded=False):
            for w in gate.warnings:
                st.warning(w)

    st.divider()

    # ── Report settings ────────────────────────────────────────────────────
    st.subheader("Report settings")
    c1, c2 = st.columns(2)
    with c1:
        project_name = st.text_input("Project name",
            value=ss.get("cmp_project", ss.get("mad_project_name", "BioPoint Analysis")),
            key="t1_project_name")
        prepared_by = st.text_input("Prepared by",
            value=ss.get("cmp_prepby", ss.get("mad_prepared_by", "ph2o Consulting")),
            key="t1_prepared_by")
        prepared_for = st.text_input("Prepared for (client)",
            value=ss.get("t1_prepared_for", ""), key="t1_prepared_for")
    with c2:
        project_number = st.text_input("Project / document number",
            value=ss.get("t1_project_number", ""), key="t1_project_number")
        revision = st.selectbox("Revision",
            ["A", "B", "C", "0", "1", "2"], key="t1_revision")
        reg_key = st.selectbox("Regulatory context",
            list(REGULATORY_OPTIONS.keys()),
            format_func=lambda k: REGULATORY_OPTIONS[k],
            key="t1_regulatory")

    with st.expander("Advanced GHG assumptions", expanded=False):
        n2o_options = {
            0.010: "IPCC default (0.010 kg N2O-N/kg N) — recommended for screening",
            0.003: "Conservative (0.003) — well-managed application sites",
            0.025: "High (0.025) — wet soils, high N loading",
            0.000: "Zero — incineration / thermal treatment pathway (no land application)",
        }
        n2o_ef = st.selectbox("N₂O emission factor basis",
            options=list(n2o_options.keys()),
            format_func=lambda k: n2o_options[k],
            index=0, key="t1_n2o_ef")
        st.caption(
            "The N2O emission factor is the single most influential assumption in the "
            "GHG analysis for land-applied biosolids. Select Zero if the long-term "
            "pathway is thermal treatment (incineration/pyrolysis) rather than land application.")

    with st.expander("PFAS site characterisation", expanded=False):
        st.caption("Site PFAS inputs inform the technology fate recommendation. "
                   "Leave as Unknown if not yet characterised — the engine will "
                   "flag characterisation as the first required action.")
        pfas_catchment_risk = st.selectbox("Catchment PFAS risk",
            ["unknown", "low", "medium", "high"],
            format_func=lambda x: {
                "unknown": "Unknown — not assessed",
                "low":     "Low — no known industrial/AFFF sources",
                "medium":  "Medium — some industrial sources in catchment",
                "high":    "High — confirmed AFFF, industrial or military sources",
            }[x], key="t1_pfas_catchment")
        pfas_risk_level = st.selectbox("Overall PFAS risk level",
            ["unknown", "low", "medium", "high", "critical"],
            format_func=lambda x: {
                "unknown":  "Unknown — characterisation not complete",
                "low":      "Low — tested, below all thresholds",
                "medium":   "Medium — tested, approaching thresholds",
                "high":     "High — tested, above guidance thresholds",
                "critical": "Critical — land application prohibited",
            }[x], key="t1_pfas_risk")
        pfas_ng_per_g = st.number_input("Total PFAS concentration (ng/g DS)",
            min_value=0.0, value=0.0, step=0.1,
            help="Enter 0 if not yet tested. Typical threshold: 0.1 mg/kg = 100 ng/g DS",
            key="t1_pfas_conc")
        pfas_land_viable = st.checkbox("Land application currently viable",
            value=True, key="t1_pfas_land_viable",
            help="Uncheck if land application is restricted or prohibited by the regulator")

    with st.expander("Project background (optional)", expanded=False):
        client_context = st.text_area("Brief project description",
            value=ss.get("t1_client_context", ""), height=90,
            placeholder="e.g. a utility evaluating THP options at its main plant ahead of a Class A deadline...",
            key="t1_client_context")

    # ── BioPoint V2 strategic report ─────────────────────────
    v2_mode = None
    gas_util_pct = 95
    if _V2_AVAILABLE:
        st.subheader("BioPoint V2 strategic report")
        v2_mode = st.selectbox(
            "V2 report view",
            list(V2_MODES),
            format_func=lambda m: V2_MODE_LABELS[m],
            key="t1_v2_mode",
        )
        st.caption(
            "V2 runs the conserved-quantity (C/N/P/energy) engine on the same plant "
            "inputs as V1. Note: the V2 reports are authored on a reference plant basis (Plant A) — "
            "the computed numbers reflect your inputs, but some narrative labels still refer to Plant A."
        )
        gas_util_pct = st.slider(
            "CHP gas utilisation (%)", min_value=50, max_value=100, value=95,
            help="Share of biogas sent to the CHP engines; the remainder is flared. "
                 "95% assumes the CHP is sized for the gas. Lower it to model an existing "
                 "plant whose engines are undersized (Mangere ran ~80%).",
            key="t1_v2_gas_util",
        )

    st.divider()

    # ── Generate + download ────────────────────────────────────────────────
    col_gen, col_dl = st.columns([2, 3])

    with col_gen:
        if st.button("📋 Generate Tier 1 Report", type="primary", use_container_width=True):
            cfg = {
                "project_name":   project_name,
                "prepared_by":    prepared_by,
                "prepared_for":   prepared_for,
                "project_number": project_number,
                "revision":       revision,
                "regulatory_key": reg_key,
                "client_context": client_context,
            }
            with st.spinner("Building report…"):
                try:
                    data = assemble_report_data(ss, cfg)
                    pdf  = generate_tier1_report(data)
                    ss["t1_report_pdf"]  = pdf
                    ss["t1_report_name"] = project_name.replace(" ", "_")
                    st.success(f"Report ready — {len(pdf)//1024} kB", icon="✅")
                    if _V2_AVAILABLE and v2_mode:
                        try:
                            v2_plant = v1_data_to_v2_plant(data)
                            v2_plant["gas_utilisation_frac"] = gas_util_pct / 100.0
                            ss["t1_v2_pdf"]  = generate_v2_report_bytes(v2_mode, v2_plant)
                            ss["t1_v2_mode_done"] = v2_mode
                            st.success(
                                f"V2 {V2_MODE_LABELS[v2_mode]} ready — "
                                f"{len(ss['t1_v2_pdf'])//1024} kB", icon="✅")
                        except Exception as ex_v2:
                            ss.pop("t1_v2_pdf", None)
                            st.warning(f"V2 report could not be generated: {ex_v2}")
                except Exception as ex:
                    st.error(f"Generation failed: {ex}")
                    st.exception(ex)

    with col_dl:
        if "t1_report_pdf" in ss:
            st.download_button(
                "⬇  Download V1 Tier 1 PDF",
                data=ss["t1_report_pdf"],
                file_name=f"BioPoint_Tier1_{ss.get('t1_report_name','Report')}.pdf",
                mime="application/pdf",
                type="primary",
                use_container_width=True,
            )
        else:
            st.caption("Generate the report first, then download here.")

        if "t1_v2_pdf" in ss:
            _vm = ss.get("t1_v2_mode_done", "project")
            st.download_button(
                f"⬇  Download V2 — {V2_MODE_LABELS.get(_vm, _vm)}",
                data=ss["t1_v2_pdf"],
                file_name=f"BioPoint_V2_{_vm}_{ss.get('t1_report_name','Report')}.pdf",
                mime="application/pdf",
                use_container_width=True,
                key="t1_v2_dl",
            )
