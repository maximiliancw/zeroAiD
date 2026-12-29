"""The hub's Streamlit entry: sidebar with the data folder, then the five pages."""

import streamlit as st

from zeroaid import review
from zeroaid.hub.views import _common

st.set_page_config(layout="wide")  # the browser tab is titled by the page

found = _common.loaded()[0]
with st.sidebar:
    st.caption("Data folder")
    st.code(str(review.folder(_common.config())), language=None, wrap_lines=False)
    st.metric("Matches", len(found))
    if found:
        st.caption(f"Last match: {found[0].started:{_common.DATE_FMT}}")
    if st.button("Refresh"):
        _common.loaded.clear()
        st.toast("Reloaded.")
        st.rerun()

st.navigation([_common.page(name) for name in _common.PAGES]).run()
