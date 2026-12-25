"""The advisor: every question asked, how often a tip was worth giving, and what it cost."""

import altair as alt
import pandas as pd
import streamlit as st

from zeroaid.digest import mmss
from zeroaid.hub import history
from zeroaid.hub.history import Match
from zeroaid.hub.views import _common


def _histogram(df: pd.DataFrame, column: str, title: str) -> None:
    st.subheader(title)
    if column not in df or df[column].dropna().empty:
        st.caption("No data.")
        return
    st.altair_chart(
        alt.Chart(df.dropna(subset=[column]), mark="bar").encode(
            alt.X(f"{column}:Q", bin=True, title=title), alt.Y("count()", title="records")
        ),
        width="stretch",
    )


def _questions(df: pd.DataFrame) -> None:
    st.header("Questions and answers")
    if "question" not in df:
        st.caption("No question has been asked yet.")
        return
    qa = df[df["kind"] == "answer"].assign(game_time=lambda d: d["game_time"].map(mmss))
    asked = len(qa)
    query = st.text_input("Search questions and answers").lower()
    if query:
        text = (qa["question"].fillna("") + " " + qa["text"].fillna("")).str.lower()
        qa = qa[text.str.contains(query, regex=False)]
    st.caption(f"{len(qa)} of {asked} questions")
    st.dataframe(
        qa[["when", "game_time", "question", "text"]],
        column_config={
            "when": st.column_config.DatetimeColumn("When", format=_common.DATE_COLUMN),
            "game_time": "Time",
            "question": st.column_config.TextColumn("Question", width="medium"),
            "text": st.column_config.TextColumn("Answer", width="large"),
        },
        hide_index=True,
        width="stretch",
    )


def render(found: list[Match], records: list[dict]) -> None:
    """`records` is the whole advisor log, which holds more than the records joined to matches."""
    if not _common.has(found):
        return
    st.title("Advisor")
    df = pd.DataFrame(records)
    if df.empty:
        st.info("The advisor has not logged anything yet.")
        return
    df["when"] = pd.to_datetime(df["when"])
    rate = history.tip_hit_rate(records)
    cols = st.columns(3)
    cols[0].metric(
        "Tip hit rate",
        "–" if rate is None else f"{rate:.0%}",
        help="Tip calls that had a tip to give",
    )
    cols[1].metric("Records", len(df))
    cols[2].metric("Questions", int((df["kind"] == "answer").sum()))
    if orphans := history.unmatched(found, records):
        st.caption(f"{orphans} records predate the first recorded match and belong to none.")

    _questions(df)

    st.header("Latency and tokens")
    left, right = st.columns(2)
    with left:
        _histogram(df, "latency_s", "Latency (s)")
    with right:
        _histogram(df, "tokens_out", "Tokens out")

    st.header("Plans")
    for m in found:
        if m.plans:
            with st.expander(f"{m.started:{_common.DATE_FMT}}  {m.civ}"):
                st.markdown(_common.plan_lines(m))

    st.header("Modes")
    modes = history.modes(records)
    if modes:
        _common.hbar(
            pd.DataFrame({"mode": list(modes), "records": list(modes.values())}), "records", "mode"
        )
    else:
        st.caption("No mode was logged yet.")
    if old := history.untagged(records):
        st.caption(f"{old} records were logged before the advisor recorded its mode.")


def page() -> st.Page:
    """Its own page, as it also needs the whole advisor log."""

    def show() -> None:
        render(_common.matches(), _common.records())

    return st.Page(show, title="Advisor", icon=":material/psychology:", url_path="advisor")
