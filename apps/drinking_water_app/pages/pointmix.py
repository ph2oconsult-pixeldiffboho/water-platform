"""AquaPoint page: PointMix hydraulic and mixing evaluation toolkit."""
import streamlit as st
import streamlit.components.v1 as components

from ..ui_helpers import info_box, warning_box

try:
    from ..pointmix import load_html, MODULES
    _IMPORT_ERROR = None
except Exception as exc:                                   # pragma: no cover
    _IMPORT_ERROR = exc


def render():
    st.markdown("""
        <div style="margin-bottom:1rem">
            <h2 style="color:#1a1a2e;font-size:1.4rem;font-weight:600;margin-bottom:0.3rem">
                PointMix
            </h2>
            <p style="color:#555;font-size:0.9rem;margin:0">
                Hydraulic and mixing evaluation: mixture quality, mixing length, headloss,
                rapid coagulant mixing, static, channel, jet and weir mixers, and tank mixing.
            </p>
        </div>
    """, unsafe_allow_html=True)

    if _IMPORT_ERROR:
        warning_box("PointMix could not be loaded: %s" % _IMPORT_ERROR)
        return
    try:
        html = load_html()
    except Exception as exc:
        warning_box("The PointMix file could not be read: %s" % exc)
        return

    info_box(
        "PointMix runs in this panel with its own inputs: it does not read from or write to "
        "the AquaPoint project, and AquaPoint's coagulation and flocculation step does not yet "
        "use its results. It is a screening tool. Each module states the range its correlation "
        "was fitted over and flags results outside it; confirm governing cases by tracer test, "
        "vendor data or CFD. %d modules." % len(MODULES))

    height = st.slider("Panel height (px)", min_value=600, max_value=2400, value=1100, step=100,
                       key="pointmix_height")
    components.html(html, height=height, scrolling=True)

    st.download_button("⬇ Download PointMix (offline HTML)", data=html.encode("utf-8"),
                       file_name="PointMix.html", mime="text/html", key="pointmix_dl")

    left, _ = st.columns([1, 3])
    with left:
        if st.button("← Back to Analysis Results", use_container_width=True, key="pointmix_back"):
            st.session_state["current_page"] = "results"
            st.rerun()
