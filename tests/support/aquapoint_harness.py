"""Streamlit AppTest harness: renders one AquaPoint page (session key 'ap_page')."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import streamlit as st
from apps.drinking_water_app.app import PAGES

st.session_state.setdefault("plant_type", "conventional")
st.session_state.setdefault("flow_ML_d", 10.0)
st.session_state.setdefault("selected_technologies", [
    "screening", "coagulation_flocculation", "sedimentation",
    "rapid_gravity_filtration", "uv_disinfection", "chlorination", "sludge_thickening",
])
PAGES[st.session_state.get("ap_page", "results")]["render"]()
