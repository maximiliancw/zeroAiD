"""Insights: what the rules see in the matches, most actionable first."""

import streamlit as st

from zeroaid.hub import insights
from zeroaid.hub.history import Match
from zeroaid.hub.views import _common

ICONS = {"act": "🔴", "watch": "🟡", "good": "🟢"}


def render(found: list[Match]) -> None:
    if not _common.has(found):
        return
    st.title("Insights")
    if len(found) < insights.MIN_MATCHES:
        st.info(f"Insights need {insights.MIN_MATCHES} matches; {len(found)} recorded so far.")
        return
    cards = insights.insights(found)
    if not cards:
        st.info("Nothing to report yet: the matches so far have too little data for the rules.")
    for card in cards:
        with st.container(border=True):
            st.subheader(f"{ICONS[card.kind]} {card.title}")
            st.write(card.evidence)
            st.markdown(f"**Next:** {card.advice}")
