"""Streamlit AppTest harness: runs the PurePoint engine on defaults and renders one page ('pp_page')."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import streamlit as st
from apps.prw_app.app import PAGES
from apps.prw_app.engine.reasoning import EffluentInputs, run_reasoning_engine

if "purepoint_result" not in st.session_state:
    st.session_state["purepoint_result"] = run_reasoning_engine(
        EffluentInputs(project_name="Test scheme", product_flow_mld=10.0, peak_factor=1.2))
PAGES[st.session_state.get("pp_page", "treatment_trains")]["render"]()
