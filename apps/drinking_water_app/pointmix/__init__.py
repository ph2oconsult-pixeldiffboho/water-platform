"""PointMix: hydraulic and mixing evaluation toolkit, carried in AquaPoint as a self-contained page.

The toolkit is one HTML file (pointmix.html) with its own calculations in the browser.
It was developed as the PointOS Hydraulic Evaluation Tool and is included here unchanged
apart from the name. AquaPoint does not re-implement its modules in Python: the file is
the single source of the calculations, so the two cannot drift apart.
"""
from pathlib import Path

HTML_PATH = Path(__file__).with_name("pointmix.html")

MODULES = [
    ("flow", "Flow characterisation"), ("cov", "Mixture quality (CoV)"), ("length", "Mixing length"),
    ("head", "Headloss & friction"), ("rheo", "Sludge rheology"), ("losses", "Pumping system losses"),
    ("anoxic", "Anoxic mixer sizing"), ("tank", "Sludge tank mixing"), ("cavern", "Jet & cavern mixing"),
    ("pdose", "Rapid coagulant mixing"), ("rtd", "Hydrodynamic reconciliation"),
    ("mix", "Mixing energy & contact"), ("ve", "VE opportunity register"),
    ("cep", "Contact efficiency & effective TN"), ("sweep", "Recycle momentum & floor sweep"),
    ("cei", "Contact efficiency profile (CEI)"), ("chan", "Channel static mixer"),
    ("jet", "Jet / pump-diffusion mixer"), ("weir", "Weir / drop mixer"),
]


def load_html() -> str:
    return HTML_PATH.read_text(encoding="utf-8")
