"""
AquaPoint Pages Package
"""
from .page_01_project_setup import render as render_project_setup
from .page_02_source_water import render as render_source_water
from .page_03_technology_selection import render as render_technology_selection
from .page_04_results import render as render_results
from .page_04b_pfd import render as render_pfd
from .page_05_report import render as render_report
from .page_06_treatment_philosophy import render as render_treatment_philosophy
from .page_07_scenario_comparison import render as render_scenario_comparison
from .page_08_manual import render as render_manual

try:
    from .page_10_design_envelope import render as render_design_envelope
except Exception:
    def render_design_envelope():
        import streamlit as st
        st.error("Design Envelope page could not be loaded. Check logs for details.")

__all__ = [
    "render_project_setup",
    "render_source_water",
    "render_technology_selection",
    "render_results",
    "render_pfd",
    "render_report",
    "render_treatment_philosophy",
    "render_scenario_comparison",
    "render_manual",
    "render_design_envelope",
]

from .filter_comparator import render as render_filter_comparator
from .pointmix import render as render_pointmix
from .residuals_balance import render as render_residuals_balance
