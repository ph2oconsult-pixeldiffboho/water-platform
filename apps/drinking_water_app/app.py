"""
AquaPoint — Drinking Water Treatment Decision-Support App
Main application entry point.
ph2o Consulting | Water Utility Planning Platform

Routing via: apps/main_app.py → apps/drinking_water_app/app.py
"""
import streamlit as st
from .engine.constants import APP_NAME, APP_VERSION, PLANT_TYPES
from .pages import (
    render_project_setup,
    render_source_water,
    render_technology_selection,
    render_treatment_philosophy,
    render_results,
    render_pfd,
    render_report,
    render_scenario_comparison,
    render_manual,
)

try:
    from .pages import render_design_envelope
except Exception:
    def render_design_envelope():
        import streamlit as st
        st.error('Design Envelope page could not be loaded.')


# ─── Page Definitions ─────────────────────────────────────────────────────────────
try:
    from .pages import render_filter_comparator
except Exception:
    def render_filter_comparator():
        import streamlit as st
        st.error('Filter Comparator page could not be loaded.')


try:
    from .pages import render_pointmix
except Exception:
    def render_pointmix():
        import streamlit as st
        st.error('PointMix page could not be loaded.')


try:
    from .pages import render_residuals_balance
except Exception:
    def render_residuals_balance():
        import streamlit as st
        st.error('Residuals balance page could not be loaded.')


PAGES = {
    "project_setup": {
        "label": "Project Setup",
        "icon": "📋",
        "render": render_project_setup,
        "number": 1,
    },
    "source_water": {
        "label": "Source Water Quality",
        "icon": "💧",
        "render": render_source_water,
        "number": 2,
    },
    "technology_selection": {
        "label": "Technology Selection",
        "icon": "🔧",
        "render": render_technology_selection,
        "number": 3,
    },
    "treatment_philosophy": {
        "label": "Treatment Philosophy",
        "icon": "🏗️",
        "render": render_treatment_philosophy,
        "number": 4,
    },
    "pfd": {
        "label": "Process Flow Diagram",
        "icon": "🔀",
        "render": render_pfd,
        "number": 5,
    },
    "results": {
        "label": "Analysis Results",
        "icon": "📊",
        "render": render_results,
        "number": 6,
    },
    "report": {
        "label": "Export Report",
        "icon": "📄",
        "render": render_report,
        "number": 7,
    },
    "scenario_comparison": {
        "label": "Scenario Comparison",
        "icon": "⚖️",
        "render": render_scenario_comparison,
        "number": 8,
    },
    "manual": {
        "label": "User Manual",
        "icon": "📖",
        "render": render_manual,
        "number": 9,
    },
    "design_envelope": {
        "label": "Design Envelope",
        "icon": "📐",
        "render": render_design_envelope,
        "number": 10,
    },
    "filter_comparator": {
        "label": "Filter Comparator",
        "icon": "🪣",
        "render": render_filter_comparator,
        "number": 11,
    },
    "pointmix": {
        "label": "PointMix",
        "icon": "🌀",
        "render": render_pointmix,
        "number": 12,
    },
    "residuals_balance": {
        "label": "Residuals Balance",
        "icon": "💧",
        "render": render_residuals_balance,
        "number": 13,
    },
}


def render_sidebar():
    """Render the AquaPoint sidebar with navigation — light theme matching WaterPoint."""
    with st.sidebar:
        # Platform Home button — returns to main platform launcher.
        # Clears the same session-state keys as the other three apps' buttons
        # so all four behave identically.
        if st.button("⬅  Platform Home", key="aq_home", use_container_width=True):
            for _k in ("active_app", "page", "_app_context", "active_module", "current_page"):
                st.session_state.pop(_k, None)
            st.rerun()
            st.stop()

        st.divider()

        # App header
        st.markdown(f"""
            <div style="text-align:center;padding:0.5rem 0 1rem 0">
                <div style="font-size:1.6rem;font-weight:800;color:#1a56a0;letter-spacing:-0.03em">
                    💧 {APP_NAME}
                </div>
                <div style="font-size:0.72rem;color:#666;margin-top:0.2rem;letter-spacing:0.05em">
                    DRINKING WATER TREATMENT
                </div>
                <div style="font-size:0.65rem;color:#999;margin-top:0.1rem">
                    {APP_VERSION} | ph2o Consulting
                </div>
            </div>
        """, unsafe_allow_html=True)

        st.divider()

        # Navigation label
        st.markdown("<div style='font-size:0.72rem;color:#666;text-transform:uppercase;letter-spacing:0.05em;margin-bottom:0.3rem'>Navigate</div>", unsafe_allow_html=True)

        # Navigation
        current_page = st.session_state.get("current_page", "project_setup")

        for page_key, page_data in PAGES.items():
            is_active = page_key == current_page
            button_style = "primary" if is_active else "secondary"

            label = f"{page_data['icon']} {page_data['number']}. {page_data['label']}"
            if st.button(label, key=f"nav_{page_key}", type=button_style, use_container_width=True):
                st.session_state["current_page"] = page_key
                st.rerun()

        st.divider()

        # Project summary in sidebar
        project_name = st.session_state.get("project_name", "")
        plant_type = st.session_state.get("plant_type", "conventional")
        flow = st.session_state.get("flow_ML_d", None)
        selected_techs = st.session_state.get("selected_technologies", [])

        if project_name or flow:
            st.markdown("""
                <div style="font-size:0.72rem;color:#666;text-transform:uppercase;
                            letter-spacing:0.05em;margin-bottom:0.4rem">Current Project</div>
            """, unsafe_allow_html=True)

            if project_name:
                st.markdown(f"<span style='font-size:0.82rem;color:#1a1a2e;font-weight:600'>{project_name}</span>", unsafe_allow_html=True)

            plant_label = PLANT_TYPES.get(plant_type, {}).get("label", plant_type)
            st.markdown(f"<span style='font-size:0.78rem;color:#555'>{plant_label}</span>", unsafe_allow_html=True)

            if flow:
                st.markdown(f"<span style='font-size:0.78rem;color:#555'>{flow:.1f} ML/d design flow</span>", unsafe_allow_html=True)

            if selected_techs:
                st.markdown(f"<span style='font-size:0.78rem;color:#1a56a0;font-weight:600'>{len(selected_techs)} technologies selected</span>", unsafe_allow_html=True)

            # MCA score if available
            last_results = st.session_state.get("last_results")
            if last_results:
                mca_score = last_results.get("mca", {}).get("total_score", 0)
                colour = "#2ecc71" if mca_score >= 75 else "#f39c12" if mca_score >= 50 else "#e74c3c"
                st.markdown(f"""
                    <div style="margin-top:0.5rem;background:#f0f4f8;border-radius:6px;
                                padding:0.5rem;text-align:center;border:1px solid #dde">
                        <div style="font-size:0.7rem;color:#666">MCA Score</div>
                        <div style="font-size:1.4rem;font-weight:700;color:{colour}">{mca_score:.0f}</div>
                        <div style="font-size:0.65rem;color:#666">/ 100</div>
                    </div>
                """, unsafe_allow_html=True)

        st.divider()
        st.markdown("""
            <div style="font-size:0.68rem;color:#999;text-align:center">
                Water Utility Planning Platform<br>
                Stage 2 of 3 — Drinking Water<br>
                ph2o Consulting
            </div>
        """, unsafe_allow_html=True)


def run():
    """Main AquaPoint application entry point."""
    # ── Page config (set at top level in main_app.py, not here) ────────────────

    # Initialise session state defaults
    if "current_page" not in st.session_state:
        st.session_state["current_page"] = "project_setup"
    if "plant_type" not in st.session_state:
        st.session_state["plant_type"] = "conventional"
    if "flow_ML_d" not in st.session_state:
        st.session_state["flow_ML_d"] = 10.0
    if "source_water" not in st.session_state:
        st.session_state["source_water"] = {
            "turbidity_ntu": 5.0, "toc_mg_l": 5.0, "tds_mg_l": 300.0,
            "hardness_mg_l": 150.0, "iron_mg_l": 0.1, "manganese_mg_l": 0.02,
            "colour_hu": 10.0, "algal_cells_ml": 500.0,
        }
    if "selected_technologies" not in st.session_state:
        st.session_state["selected_technologies"] = []

    # Minimal CSS — Streamlit default light theme handles everything else
    st.markdown("""
        <style>
            .main .block-container { padding-top: 1.5rem; max-width: 1100px; }
            .stButton > button { border-radius: 6px; font-weight: 500; }
        </style>
    """, unsafe_allow_html=True)

    # Render sidebar
    render_sidebar()

    # Render current page
    current_page = st.session_state.get("current_page", "project_setup")
    page_data = PAGES.get(current_page, PAGES["project_setup"])
    page_data["render"]()
