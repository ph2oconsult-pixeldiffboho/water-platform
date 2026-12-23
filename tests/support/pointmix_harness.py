"""Streamlit AppTest harness: renders the AquaPoint PointMix page."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from apps.drinking_water_app.pages.pointmix import render
render()
