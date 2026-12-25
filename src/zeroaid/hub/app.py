"""The hub's Streamlit entry: sidebar with the data folder, then the five pages."""

import streamlit as st

from zeroaid import review
from zeroaid.hub.views import _common, advisor, dashboard, insights, match, matches

st.set_page_config(page_title="zeroAiD hub", layout="wide")

found = _common.matches()
with st.sidebar:
    st.caption(f"Data: {review.folder(_common.config())}")
    st.metric("Matches", len(found))
    if found:
        st.caption(f"Last match: {found[0].started:{_common.DATE_FMT}}")
    if st.button("Refresh"):
        _common.matches.clear()
        _common.records.clear()
        st.toast("Reloaded.")
        st.rerun()

st.navigation(
    [
        _common.page(dashboard.render, "Dashboard", ":material/dashboard:", "dashboard"),
        _common.page(insights.render, "Insights", ":material/lightbulb:", "insights"),
        _common.page(matches.render, "Matches", ":material/table:", "matches"),
        _common.page(match.render, *match.PAGE),
        advisor.page(),
    ]
).run()
