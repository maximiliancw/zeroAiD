"""The hub's Streamlit entry: sidebar with the data folder, then the five pages."""

import streamlit as st

from zeroaid import review
from zeroaid.hub.views import _common

st.set_page_config(page_title="zeroAiD hub", layout="wide")

found = _common.loaded()[0]
with st.sidebar:
    st.caption(f"Data: {review.folder(_common.config())}")
    st.metric("Matches", len(found))
    if found:
        st.caption(f"Last match: {found[0].started:{_common.DATE_FMT}}")
    if st.button("Refresh"):
        _common.loaded.clear()
        st.toast("Reloaded.")
        st.rerun()

st.navigation([_common.page(name) for name in _common.PAGES]).run()
