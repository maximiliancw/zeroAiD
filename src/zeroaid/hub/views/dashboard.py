"""The dashboard: headline numbers, trends over the matches and the advisor's usage."""

from itertools import batched

import altair as alt
import pandas as pd
import streamlit as st

from zeroaid.digest import mmss
from zeroaid.hub import history
from zeroaid.hub.history import Match
from zeroaid.hub.views import _common

HELP = {"Tips / questions": "Only records written during recorded matches are counted."}


def _number(value: float | None, suffix: str = "") -> str:
    return "–" if pd.isna(value) else f"{value:.0f}{suffix}"


def _breakdown(df: pd.DataFrame, key: str, title: str) -> None:
    st.subheader(title)
    groups = df.groupby(key).agg(matches=("id", "size"), median_pop_10=("pop_10", "median"))
    groups = groups.reset_index()
    if len(groups) == 1:
        g = groups.iloc[0]
        st.write(
            f"All {g['matches']} matches: {g[key]}, "
            f"median population at 10:00 {_number(g['median_pop_10'])}."
        )
        return
    _common.hbar(groups, "matches", key)
    _common.hbar(groups, "median_pop_10", key, "median population at 10:00")


def _over_matches(df: pd.DataFrame, columns: dict[str, str], label: str, mark=None) -> alt.Chart:
    """`columns` (column to legend name) over the match number, 1 the oldest; a line with point
    markers unless `mark` says otherwise, with the match's date in the tooltip."""
    return (
        alt.Chart(df.rename(columns=columns), mark=mark or alt.MarkDef("line", point=True))
        .transform_fold(list(columns.values()), as_=["series", "value"])
        .encode(
            alt.X("number:O", sort="ascending", title="match (oldest first)"),
            alt.Y("value:Q", title=label),
            alt.Color("series:N", title=None),
            tooltip=[alt.Tooltip("started:T", title="started"), "number:O", "series:N", "value:Q"],
        )
    )


def render(found: list[Match]) -> None:
    if not _common.has(found):
        return
    t, df = history.totals(found), _common.frame(found)
    st.title("Dashboard")
    pairs = [
        ("Matches", t["matches"]),
        ("Hours played", f"{t['hours']:.1f}"),
        ("Median population at 5:00", _number(t["median_pop_5"])),
        ("Median population at 10:00", _number(t["median_pop_10"])),
        ("Median town phase", "–" if t["median_town_at"] is None else mmss(t["median_town_at"])),
        ("Tips / questions", f"{t['tips']} / {t['questions']}"),
        ("Median advisor latency", _number(t["median_latency"], " s")),
        ("Tokens", f"{t['tokens']:,.0f}"),
    ]
    for row in batched(pairs, 4):
        for col, (label, value) in zip(st.columns(4), row, strict=True):
            col.metric(label, value, help=HELP.get(label))

    st.header("Trends")
    left, right = st.columns(2)
    left.subheader("Population at 5:00 and 10:00")
    left.altair_chart(
        _over_matches(df, {"pop_5": "5:00", "pop_10": "10:00"}, "units"), width="stretch"
    )
    right.subheader("Town phase (minutes)")
    right.altair_chart(_over_matches(df, {"town_at": "town phase"}, "minutes"), width="stretch")
    left, right = st.columns(2)
    left.subheader("Commands per minute")
    left.altair_chart(_over_matches(df, {"apm": "commands/min"}, "commands/min"), width="stretch")
    right.subheader("Stacked commands")
    right.altair_chart(_over_matches(df, {"stacked": "stacked"}, "% of commands"), width="stretch")

    st.header("Breakdowns")
    left, right = st.columns(2)
    with left:
        _breakdown(df, "civ", "By civilisation")
    with right:
        _breakdown(df, "difficulty", "By difficulty")

    st.header("Advisor usage")
    st.altair_chart(
        _over_matches(df, {"tips": "tips", "questions": "questions"}, "count", mark="bar"),
        width="stretch",
    )
