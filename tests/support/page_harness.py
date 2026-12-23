"""Streamlit AppTest harness: loads a four-option project into session state and renders one page."""
import sys, os
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import streamlit as st
from tests.support.sample_project import make_project
from apps.ui.session_state import set_current_project, KEY_PROJECT
if KEY_PROJECT not in st.session_state:
    p = make_project()
    p.active_scenario_id = list(p.scenarios.keys())[int(os.environ.get("WP_ACTIVE", "0"))]
    for s in p.scenarios.values():
        s.is_stale = False
    set_current_project(p)
import importlib
importlib.import_module("apps.wastewater_app.pages." + os.environ["WP_PAGE"]).render()
