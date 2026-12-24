"""Wall and slab thickness inputs shared by the suite's bill of quantities pages."""
from core.boq.sections import set_user_sections

CAPTION = ("Left at zero, walls and slabs are sized from the wall height of each structure and circular floors from the "
           "diameter. These are concept allowances, not a structural design. Enter the engineer's thicknesses to use "
           "them for every structure. Piling, ground improvement and anti-flotation measures are not included.")


def structural_sections_input(st, key_prefix: str = "civil") -> None:
    """Draw the two inputs and apply them to every bill of quantities built after this call."""
    wk, sk = f"{key_prefix}_wall_thickness_m", f"{key_prefix}_slab_thickness_m"
    with st.expander("Structural sections: wall and slab thickness"):
        st.caption(CAPTION)
        c1, c2 = st.columns(2)
        c1.number_input("Wall thickness (m, 0 = by wall height)", min_value=0.0, max_value=3.0, step=0.05,
                        value=float(st.session_state.get(wk) or 0.0), key=wk)
        c2.number_input("Slab and floor thickness (m, 0 = by wall height or diameter)", min_value=0.0, max_value=4.0,
                        step=0.05, value=float(st.session_state.get(sk) or 0.0), key=sk)
    set_user_sections(st.session_state.get(wk) or None, st.session_state.get(sk) or None)
