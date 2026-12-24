"""
AquaPoint — Page 1: Project Setup
"""
import streamlit as st
from core.costing.cost_mode import costs_enabled
from ..engine.constants import PLANT_TYPES, LIFECYCLE_DEFAULTS, APP_NAME
from ..ui_helpers import section_header, info_box


def render():
    st.markdown(f"""
        <div style="margin-bottom:1.5rem">
            <h2 style="color:#1a1a2e;font-size:1.4rem;font-weight:600;margin-bottom:0.3rem">
                Project Setup
            </h2>
            <p style="color:#555;font-size:0.9rem;margin:0">
                Define project parameters, plant type, and design flow for your drinking water treatment analysis.
            </p>
        </div>
    """, unsafe_allow_html=True)

    col1, col2 = st.columns([3, 2])

    with col1:
        # ── Project Details ──────────────────────────────────────────────────
        section_header("Project Details", "📋")

        project_name = st.text_input(
            "Project Name",
            value=st.session_state.get("project_name", ""),
            placeholder="e.g. Merri Creek Regional WTP Upgrade",
        )
        st.session_state["project_name"] = project_name

        col_a, col_b = st.columns(2)
        with col_a:
            client = st.text_input(
                "Client / Utility",
                value=st.session_state.get("client", ""),
                placeholder="e.g. the water utility",
            )
            st.session_state["client"] = client
        with col_b:
            location = st.text_input(
                "Location",
                value=st.session_state.get("location", ""),
                placeholder="e.g. Epping, VIC",
            )
            st.session_state["location"] = location

        author = st.text_input(
            "Prepared By",
            value=st.session_state.get("author", ""),
            placeholder="Engineer name",
        )
        st.session_state["author"] = author

        # ── Plant Type ───────────────────────────────────────────────────────
        section_header("Plant Type", "🏭")

        plant_options = list(PLANT_TYPES.keys())
        plant_labels = [f"{v['icon']} {v['label']}" for v in PLANT_TYPES.values()]
        current_plant = st.session_state.get("plant_type", plant_options[0])
        current_idx = plant_options.index(current_plant) if current_plant in plant_options else 0

        selected_idx = st.radio(
            "Select plant type",
            range(len(plant_options)),
            format_func=lambda i: plant_labels[i],
            index=current_idx,
            label_visibility="collapsed",
        )
        selected_plant_key = plant_options[selected_idx]
        selected_plant = PLANT_TYPES[selected_plant_key]
        st.session_state["plant_type"] = selected_plant_key

        info_box(selected_plant["description"])

        # ── Coagulant Selection ──────────────────────────────────────────────
        section_header("Primary Coagulant", "🧪")

        COAGULANT_OPTIONS = {
            "alum":          "Alum — Al₂(SO₄)₃  (low colour/TOC sources, pH 6.5–8)",
            "ferric_chloride": "Ferric Chloride — FeCl₃  (high turbidity, Fe/Mn, low pH tolerance)",
            "pacl":          "Polyaluminium Chloride — PACl  (low alkalinity, direct filtration, cold water)",
        }
        current_coag = st.session_state.get("coagulant", "alum")
        if current_coag not in COAGULANT_OPTIONS:
            current_coag = "alum"

        selected_coag = st.radio(
            "Primary coagulant",
            options=list(COAGULANT_OPTIONS.keys()),
            format_func=lambda k: COAGULANT_OPTIONS[k],
            index=list(COAGULANT_OPTIONS.keys()).index(current_coag),
            label_visibility="collapsed",
        )
        st.session_state["coagulant"] = selected_coag

        coag_notes = {
            "alum": "Typical dose 5–80 mg/L. Best performance at pH 6.5–8.0. "
                    "Generates aluminium hydroxide floc.",
            "pacl": "Typical dose 1–15 mg/L as Al₂O₃. Pre-neutralised, so it uses little alkalinity "
                    "and holds coagulation pH in soft, low-alkalinity water. Lighter floc than alum: "
                    "common in direct filtration.",
            "ferric_chloride": "Typical dose 10–80 mg/L. Effective across pH 4–9. "
                               "Superior Fe/Mn co-precipitation. "
                               "Preferred for high-turbidity surface water and iron-bearing groundwater.",
        }
        from ..ui_helpers import info_box as _ib
        _ib(coag_notes[selected_coag])

        # ── Health-based targets ──────────────────────────────────────────
        section_header("Health-Based Targets (ADWG)", "🛡️")
        from ..engine.reasoning.lrv import ADWG_SOURCE_CATEGORY_LRV, ADWG_SOURCE_CATEGORY_LABEL
        _cats = [0, 1, 2, 3, 4]
        _cur_cat = st.session_state.get("adwg_source_category", 0)
        st.session_state["adwg_source_category"] = st.selectbox(
            "ADWG source water category", _cats, index=_cats.index(_cur_cat if _cur_cat in _cats else 0),
            format_func=lambda k: "Not set" if k == 0 else
                f"{ADWG_SOURCE_CATEGORY_LABEL[k]} (protozoa {ADWG_SOURCE_CATEGORY_LRV[k]['protozoa']:g}, "
                f"virus {ADWG_SOURCE_CATEGORY_LRV[k]['virus']:g}, bacteria {ADWG_SOURCE_CATEGORY_LRV[k]['bacteria']:g} log)",
            help="From the water supplier's source water assessment. Sets the log reductions the train must "
                 "achieve, and credits filtration, chlorine and UV on the ADWG health-based targets basis.")
        _mon = ["individual_online", "combined_or_grab"]
        _cur_mon = st.session_state.get("filter_turbidity_monitoring", "individual_online")
        st.session_state["filter_turbidity_monitoring"] = st.selectbox(
            "Filtered water turbidity monitoring", _mon, index=_mon.index(_cur_mon if _cur_mon in _mon else _mon[0]),
            format_func=lambda k: {"individual_online": "Each filter, online, ≤0.2 NTU for 95% of the time over any rolling 30 days",
                                   "combined_or_grab": "Combined filtrate or grab samples"}[k],
            help="Filtration earns a higher protozoa credit where every filter is monitored continuously.")
        from ..engine.constants import MANGANESE_TARGET_LADDER_UG_L, MANGANESE_DEFAULT_TARGET_UG_L
        _mn_opts = [r[0] for r in MANGANESE_TARGET_LADDER_UG_L]
        _mn_cur = st.session_state.get("manganese_target_ug_l") or MANGANESE_DEFAULT_TARGET_UG_L
        st.session_state["manganese_target_ug_l"] = st.selectbox(
            "Treated water manganese target", _mn_opts,
            index=_mn_opts.index(_mn_cur if _mn_cur in _mn_opts else MANGANESE_DEFAULT_TARGET_UG_L),
            format_func=lambda v: f"{v:g} µg/L: " + next(r[2] for r in MANGANESE_TARGET_LADDER_UG_L if r[0] == v),
            help="The guideline values, then the lower targets utilities set at the plant to limit deposition "
                 "in the network and discoloured water complaints.")
        with st.expander("Manganese on coated filter media (optional: where chlorine is dosed ahead of the filters)"):
            from ..engine.constants import MANGANESE_COATED_MEDIA as _CM
            st.caption("Oxide-coated media holds a low manganese floor while these minimums are kept. Enter the "
                       "brief minimums, not daily averages. Leave 0 where not known: they are then assumed met.")
            _op = dict(st.session_state.get("manganese_operating") or {})
            _c1, _c2, _c3 = st.columns(3)
            _op["filtered_free_chlorine_min_mg_l"] = _c1.number_input(
                f"Filtered water free chlorine, minimum (mg/L; limit {_CM['min_free_chlorine_mg_l']:g})", 0.0, 5.0,
                float(_op.get("filtered_free_chlorine_min_mg_l") or 0.0), 0.05, key="mn_op_cl")
            _op["prefilter_ph_min"] = _c2.number_input(
                f"pH ahead of the filters, minimum (limit {_CM['min_prefilter_ph']:g})", 0.0, 14.0,
                float(_op.get("prefilter_ph_min") or 0.0), 0.1, key="mn_op_ph")
            _op["ebct_min"] = _c3.number_input(
                f"Contact time in the media (min; limit {_CM['min_ebct_min']:g})", 0.0, 60.0,
                float(_op.get("ebct_min") or 0.0), 0.5, key="mn_op_ebct")
            st.session_state["manganese_operating"] = _op

        # ── Existing filters (optional) ───────────────────────────────────
        with st.expander("Existing filters (optional: for the filter capacity check)"):
            st.caption("Leave off for a new plant: the filters sized in the bill of quantities are checked. "
                       "Describe the existing filters to check what an existing plant can deliver.")
            _ef = dict(st.session_state.get("existing_filters") or {})
            _on = st.checkbox("Check the existing filters described here", value=bool(_ef), key="_ef_on")
            c1, c2, c3 = st.columns(3)
            with c1:
                _n = st.number_input("Number of filters", 1, 200, int(_ef.get("number", 8)), key="_ef_n")
                _a = st.number_input("Area per filter (m²)", 1.0, 500.0, float(_ef.get("area_m2", 50.0)), key="_ef_a")
            _m = {m["media"]: m for m in _ef.get("media", [])}
            with c2:
                _ad = st.number_input("Anthracite depth (m)", 0.0, 3.0, float(_m.get("anthracite", {}).get("depth_m", 0.6)), step=0.05, key="_ef_ad")
                _as = st.number_input("Anthracite size (mm)", 0.3, 3.0, float(_m.get("anthracite", {}).get("d_mm", 1.1)), step=0.05, key="_ef_as")
                _sd = st.number_input("Sand depth (m)", 0.0, 3.0, float(_m.get("sand", {}).get("depth_m", 0.3)), step=0.05, key="_ef_sd")
                _ss = st.number_input("Sand size (mm)", 0.2, 2.0, float(_m.get("sand", {}).get("d_mm", 0.55)), step=0.05, key="_ef_ss")
            with c3:
                _bw = st.number_input("Backwashes possible per day", 1, 2000, int(_ef.get("backwashes_per_day", 48)), key="_ef_bw")
                _bv = st.number_input("Water used per backwash (m³)", 0.0, 5000.0, float(_ef.get("backwash_volume_m3", 250.0)), key="_ef_bv")
                _hd = st.number_input("Head available for clogging (m)", 0.1, 10.0, float(_ef.get("available_head_m", 2.0)), step=0.1, key="_ef_hd")
            if _on:
                _media = [m for m in ({"media": "anthracite", "depth_m": _ad, "d_mm": _as},
                                      {"media": "sand", "depth_m": _sd, "d_mm": _ss}) if m["depth_m"] > 0]
                st.session_state["existing_filters"] = {"number": _n, "area_m2": _a, "media": _media,
                                                        "backwashes_per_day": _bw, "backwash_volume_m3": _bv,
                                                        "available_head_m": _hd}
            else:
                st.session_state["existing_filters"] = None

        # ── Design Flow ──────────────────────────────────────────────────────
        section_header("Design Flow", "💧")

        flow_min, flow_max = selected_plant["typical_flow_range_ML_d"]
        flow_default = st.session_state.get("flow_ML_d", max(flow_min, min(10.0, flow_max)))

        col_f1, col_f2 = st.columns([3, 1])
        with col_f1:
            flow_ML_d = st.number_input(
                "Average Day Design Flow (ML/d)",
                min_value=0.1,
                max_value=1000.0,
                value=float(flow_default),
                step=0.5,
                format="%.1f",
            )
        with col_f2:
            st.markdown("<br>", unsafe_allow_html=True)
            st.metric("Annual (ML)", f"{flow_ML_d * 365:,.0f}")

        st.session_state["flow_ML_d"] = flow_ML_d

        if flow_ML_d < flow_min or flow_ML_d > flow_max:
            from ..ui_helpers import warning_box
            warning_box(
                f"Note: {flow_ML_d} ML/d is outside the typical range for this plant type "
                f"({flow_min}–{flow_max} ML/d). Analysis will proceed."
            )

        # Peak flow factor
        peak_factor = st.slider(
            "Peak Day Factor (× average day)",
            min_value=1.1,
            max_value=3.0,
            value=st.session_state.get("peak_factor", 1.5),
            step=0.1,
            help="Used to size treatment units. Typically 1.3–2.0 for surface water plants.",
        )
        st.session_state["peak_factor"] = peak_factor

        col_p1, col_p2 = st.columns(2)
        with col_p1:
            st.metric("Peak Day Flow (ML/d)", f"{flow_ML_d * peak_factor:.1f}")
        with col_p2:
            st.metric("Peak Day Flow (L/s)", f"{flow_ML_d * peak_factor * 1e6 / 86400:.1f}")

    with col2:
        analysis_period = st.session_state.get("analysis_period", LIFECYCLE_DEFAULTS["analysis_period_years"])
        discount_rate = st.session_state.get("discount_rate", LIFECYCLE_DEFAULTS["discount_rate_pct"])
        contingency = st.session_state.get("capex_contingency", int(LIFECYCLE_DEFAULTS["capex_contingency_pct"]))
        electricity_cost = st.session_state.get("electricity_cost", 0.12)
        if costs_enabled():
            # ── Lifecycle Parameters ─────────────────────────────────────────────
            section_header("Lifecycle Parameters", "📊")

            analysis_period = st.number_input(
                "Analysis Period (years)",
                min_value=10,
                max_value=50,
                value=st.session_state.get("analysis_period", LIFECYCLE_DEFAULTS["analysis_period_years"]),
                step=5,
            )
            st.session_state["analysis_period"] = analysis_period

            discount_rate = st.number_input(
                "Discount Rate (%)",
                min_value=1.0,
                max_value=15.0,
                value=st.session_state.get("discount_rate", LIFECYCLE_DEFAULTS["discount_rate_pct"]),
                step=0.5,
                format="%.1f",
            )
            st.session_state["discount_rate"] = discount_rate

            opex_escalation = st.number_input(
                "OPEX Escalation Rate (%/yr)",
                min_value=0.0,
                max_value=8.0,
                value=st.session_state.get("opex_escalation", LIFECYCLE_DEFAULTS["opex_escalation_pct"]),
                step=0.5,
                format="%.1f",
            )
            st.session_state["opex_escalation"] = opex_escalation

            contingency = st.slider(
                "CAPEX Contingency (%)",
                min_value=5,
                max_value=40,
                value=st.session_state.get("capex_contingency", int(LIFECYCLE_DEFAULTS["capex_contingency_pct"])),
                step=5,
            )
            st.session_state["capex_contingency"] = contingency

            # ── Electricity Cost ─────────────────────────────────────────────────
            section_header("Energy Cost", "⚡")

            electricity_cost = st.number_input(
                "Electricity Cost (AUD/kWh)",
                min_value=0.05,
                max_value=0.50,
                value=st.session_state.get("electricity_cost", 0.12),
                step=0.01,
                format="%.3f",
            )
            st.session_state["electricity_cost"] = electricity_cost

        # ── Summary Card ─────────────────────────────────────────────────────
        st.markdown("<br>", unsafe_allow_html=True)
        section_header("Setup Summary", "✓")

        summary_items = [
            ("Plant Type", selected_plant["label"]),
            ("Avg Day Flow", f"{flow_ML_d:.1f} ML/d"),
            ("Peak Day Flow", f"{flow_ML_d * peak_factor:.1f} ML/d"),
        ] + ([
            ("Analysis Period", f"{analysis_period} years"),
            ("Discount Rate", f"{discount_rate:.1f}%"),
            ("Contingency", f"{contingency}%"),
            ("Electricity", f"${electricity_cost:.3f}/kWh"),
        ] if costs_enabled() else [
            ("Annual Production", f"{flow_ML_d * 365:,.0f} ML/yr"),
            ("Outputs", "Quantities, not currency"),
        ])

        for label, val in summary_items:
            st.markdown(f"""
                <div style="display:flex;justify-content:space-between;align-items:center;
                            padding:0.3rem 0;border-bottom:1px solid #e2e8f0">
                    <span style="color:#8899aa;font-size:0.82rem">{label}</span>
                    <span style="color:#e8f4fd;font-size:0.85rem;font-weight:600">{val}</span>
                </div>
            """, unsafe_allow_html=True)

    # ── Navigation ────────────────────────────────────────────────────────────────
    st.markdown("<br>", unsafe_allow_html=True)
    _, right = st.columns([4, 1])
    with right:
        if st.button("Next → Source Water", type="primary", use_container_width=True):
            st.session_state["current_page"] = "source_water"
            st.rerun()
