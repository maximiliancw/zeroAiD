"""Insights: what the rules see in the matches, most actionable first."""

import streamlit as st

from zeroaid.hub import insights
from zeroaid.hub.history import Match
from zeroaid.hub.views import _common

BADGES = {"act": ":red-badge[Act]", "watch": ":orange-badge[Watch]", "good": ":green-badge[Good]"}


def render(found: list[Match]) -> None:
    if not _common.has(found, "Insights"):
        return
    if len(found) < insights.MIN_MATCHES:
        st.info(f"Insights need {insights.MIN_MATCHES} matches; {len(found)} recorded so far.")
        return
    cards = insights.insights(found)
    if not cards:
        st.info("Nothing to report yet: the matches so far have too little data for the rules.")
    for card in cards:
        with st.container(border=True):
            st.subheader(f"{card.title} {BADGES[card.kind]}")
            st.write(card.evidence)
            st.markdown(f"**Next:** {card.advice}")
