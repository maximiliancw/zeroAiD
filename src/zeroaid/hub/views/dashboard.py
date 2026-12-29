"""The dashboard: headline numbers, trends over the matches and the advisor's usage."""

import altair as alt
import pandas as pd
import streamlit as st

from zeroaid import pace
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
    # The same two charts whatever the group count, so the two columns line up.
    _common.hbar(groups, "matches", key, "matches", height=170)
    _common.hbar(groups, "median_pop_10", key, "median population at 10:00", height=170)


def _over_matches(df: pd.DataFrame, columns: dict[str, str], label: str, mark=None) -> alt.Chart:
    """`columns` (column to legend name) over the matches' start dates; a line with point
    markers unless `mark` says otherwise."""
    return (
        alt.Chart(df.rename(columns=columns), mark=mark or alt.MarkDef("line", point=_common.POINT))
        .transform_fold(list(columns.values()), as_=["series", "value"])
        .encode(
            alt.X("started:T", title=None),
            alt.Y("value:Q", title=label, axis=_common.WHOLE),
            _common.series(columns),
            tooltip=[
                alt.Tooltip("started:T", title="started", format=_common.DATE_FMT),
                alt.Tooltip("number:O", title="match"),
                alt.Tooltip("series:N", title="series"),
                alt.Tooltip("value:Q", title=label, format=".1f"),
            ],
        )
    )


def render(found: list[Match]) -> None:
    if not _common.has(found, "Dashboard"):
        return
    levels = sorted({m.petra.name for m in found}, key=pace.NAMES.index)
    picked = st.multiselect("Difficulty", levels, placeholder="All difficulties")
    if picked:
        found = [m for m in found if m.petra.name in picked]
    t, df = history.totals(found), _common.frame(found)

    def of(key: str) -> str:  # how many matches got as far as the mark the median is over
        return f"{t[f'with_{key}']} of {t['matches']}"

    pairs = [
        ("Matches", t["matches"]),
        ("Hours played", f"{t['hours']:.1f}"),
        ("Median pop. at 5:00", _number(t["median_pop_5"])),
        ("Median pop. at 10:00", _number(t["median_pop_10"])),
        ("Median town phase", "–" if t["median_town_at"] is None else mmss(t["median_town_at"])),
        ("Tips / questions", f"{t['tips']} / {t['questions']}"),
        ("Median advisor latency", _number(t["median_latency"], " s")),
        ("Tokens", f"{t['tokens']:,.0f}"),
    ]
    with st.container(horizontal=True):  # the tiles wrap to the width: two a row on a phone
        for label, value in pairs:
            st.metric(label, value, help=HELP.get(label), border=True, width=180)
    st.caption(
        f"The medians count the matches that got there: 5:00 in {of('pop_5')}, 10:00 in"
        f" {of('pop_10')}, the town phase in {of('town_at')}."
    )

    st.header("Trends")
    left, right = st.columns(2)
    left.subheader("Population at 5:00 and 10:00")
    left.altair_chart(
        _over_matches(df, {"pop_5": "at 5:00", "pop_10": "at 10:00"}, "units"), width="stretch"
    )
    right.subheader("Town phase")
    right.altair_chart(_over_matches(df, {"town_at": "town phase"}, "minutes"), width="stretch")
    left, right = st.columns(2)
    left.subheader("Commands per minute")
    left.altair_chart(
        _over_matches(df, {"apm": "commands per minute"}, "commands per minute"), width="stretch"
    )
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
        _over_matches(
            df,
            {"tips": "tips", "questions": "questions"},
            "count",
            mark=alt.MarkDef("bar", size=10),
        ),
        width="stretch",
    )
