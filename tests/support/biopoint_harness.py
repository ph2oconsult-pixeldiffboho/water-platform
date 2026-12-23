"""Streamlit AppTest harness: renders one BioPoint page (session key 'bp_page_mod')."""
import importlib
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import streamlit as st

mod = st.session_state.get("bp_page_mod", "page_01_inputs")
importlib.import_module(f"apps.biosolids_app.pages.{mod}").render()
