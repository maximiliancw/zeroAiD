"""What every page shares: the cached load, the empty state, the matches as a table and charts."""

import os
from collections.abc import Callable
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from zeroaid import review
from zeroaid.config import config_path
from zeroaid.hub import history
from zeroaid.hub.history import Match

EMPTY = (
    "No matches recorded yet. Play a single-player match with the zeroaid mod enabled; "
    "the advisor writes the data this hub reads."
)
DATE_FMT = "%Y-%m-%d %H:%M"
DATE_COLUMN = "YYYY-MM-DD HH:mm"  # the same, for a table column
MINUTES = ("duration", "town_at", "city_at", "longest_gather_gap")  # shown in minutes; rows hold s
NUMBERS = (  # every numeric column that may hold None
    *("pop_5", "pop_10", "town_at", "city_at", "loss", "apm", "stacked"),
    *("single_trains", "longest_gather_gap", "rearm"),
)


def config() -> Path:
    """The config file the hub reads beside: `ZEROAID_CONFIG`, else the default location."""
    return Path(os.environ.get("ZEROAID_CONFIG") or config_path())


def advisor_log() -> Path:
    return config().parent / "advisor.jsonl"


# Match is frozen and no page changes what it gets, so the pages can share one object.
@st.cache_resource(ttl=30)
def matches() -> list[Match]:
    """Every match, newest first; cached for 30 s, the sidebar's Refresh clears it."""
    return history.load(review.folder(config()), advisor_log())


@st.cache_resource(ttl=30)
def records() -> list[dict]:
    """The whole advisor log, parsed once per cache period; cleared with `matches`."""
    return history.advice_log(advisor_log())


def page(render: Callable[[list[Match]], None], title: str, icon: str, url_path: str) -> st.Page:
    """A navigation page that shows `render` over the matches."""
    return st.Page(lambda: render(matches()), title=title, icon=icon, url_path=url_path)


def has(found: list[Match]) -> bool:
    """False, after saying why, when a page has nothing to show."""
    if not found:
        st.info(EMPTY)
    return bool(found)


def frame(found: list[Match]) -> pd.DataFrame:
    """The matches table: durations and phase times in minutes, `stacked` in percent and `number`
    counting the matches from 1, the oldest. A missing number is <NA>: a blank cell, not "None"."""
    df = pd.DataFrame(history.rows(found))
    df[list(NUMBERS)] = df[list(NUMBERS)].astype("Float64")
    df["number"] = range(len(df), 0, -1)
    df["stacked"] = df["stacked"] * 100
    for column in MINUTES:
        df[column] = df[column] / 60
    return df


def hbar(df: pd.DataFrame, x: str, y: str, label: str | None = None) -> None:
    """A horizontal bar chart of column `x` per `y`, the longest bar on top."""
    st.altair_chart(
        alt.Chart(df, mark="bar", height=80 + 30 * len(df)).encode(
            alt.X(f"{x}:Q", title=label or x), alt.Y(f"{y}:N", sort="-x", title=None)
        ),
        width="stretch",
    )


def plan_lines(m: Match) -> str:
    """The match's plan changes as a numbered markdown list, with how often one repeated."""
    return "\n".join(f"1. {plan}{f' (×{n})' if n > 1 else ''}" for plan, n in m.plan_steps)
