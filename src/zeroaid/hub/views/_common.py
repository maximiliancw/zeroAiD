"""What every page shares: the cached load, the empty state, the matches as a table and charts.

Game time: a single clock reading (a metric, a timeline, prose) is shown as `mm:ss`; the
columns and axes that are sorted or plotted hold minutes with one decimal, labelled "(min)".
"""

import os
from importlib import import_module
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from zeroaid import review
from zeroaid.config import config_path
from zeroaid.hub import history
from zeroaid.hub.history import Match

DOCS = "https://maximiliancw.github.io/zeroAiD"
EMPTY = (
    "No matches recorded yet. Play a single-player match with the zeroaid mod enabled; "
    "the advisor writes the data this hub reads. If you have played one, see "
    f"[Install]({DOCS}/install/) and [Troubleshooting]({DOCS}/troubleshooting/)."
)
DATE_FMT = "%Y-%m-%d %H:%M"
DATE_COLUMN = "YYYY-MM-DD HH:mm"  # the same, for a table column
MINUTES = ("duration", "town_at", "city_at", "at_cap", "longest_gather_gap")  # shown in min; rows s
NUMBERS = (  # every numeric column that may hold None
    *("pop_5", "pop_10", "town_at", "city_at", "loss", "apm", "stacked"),
    *("single_trains", "longest_gather_gap", "rearm"),
)
# Categorical hues in a fixed order (blue, orange, aqua, yellow, magenta, green), the dark ones
# stepped for Streamlit's dark surface: each series keeps its hue whatever the chart shows, and
# adjacent pairs stay apart for colour-blind readers (validated with the dataviz palette checks).
LIGHT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
DARK = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300"]
MUTED = "#898781"  # annotation ink that reads on both surfaces
POINT = alt.OverlayMarkDef(size=60)  # about 8 px across: a hover target, not a speck
WHOLE = alt.Axis(tickMinStep=1)  # counts and units: no half a match, no half a unit


def config() -> Path:
    """The config file the hub reads beside: `ZEROAID_CONFIG`, else the default location."""
    return Path(os.environ.get("ZEROAID_CONFIG") or config_path())


def advisor_log() -> Path:
    return config().parent / "advisor.jsonl"


# Match is frozen and no page changes what it gets, so the pages can share one object.
@st.cache_resource(ttl=30)
def loaded() -> tuple[list[Match], list[dict]]:
    """Every match, newest first, and the whole advisor log; cached for 30 s, the sidebar's
    Refresh clears it."""
    records = history.advice_log(advisor_log())
    return history.load(review.folder(config()), records), records


PAGES = {  # url path (= the view module) -> title; in navigation order
    "dashboard": "Dashboard",
    "insights": "Insights",
    "matches": "Matches",
    "match": "Match",
    "advisor": "Advisor",
}


def page(name: str) -> st.Page:
    """One of PAGES, built per script run as `st.Page` must be. The view is imported here
    because the views import this module."""
    render = import_module(f"zeroaid.hub.views.{name}").render
    return st.Page(lambda: render(loaded()[0]), title=PAGES[name], url_path=name)


def has(found: list[Match], title: str) -> bool:
    """The page's title, then False after saying why when it has nothing to show."""
    st.title(title)
    if not found:
        st.info(EMPTY)
    return bool(found)


def palette() -> list[str]:
    return DARK if st.context.theme.type == "dark" else LIGHT


def frame(found: list[Match]) -> pd.DataFrame:
    """The matches table: civilisations by name, durations and phase times in minutes, `stacked`
    in percent and `number` counting the matches from 1, the oldest. A missing number is <NA>:
    a blank cell, not "None"."""
    df = pd.DataFrame(history.rows(found))
    df[list(NUMBERS)] = df[list(NUMBERS)].astype("Float64")
    df["number"] = range(len(df), 0, -1)
    df["stacked"] = df["stacked"] * 100
    for column in MINUTES:
        df[column] = df[column] / 60
    return df


def hbar(df: pd.DataFrame, x: str, y: str, label: str | None = None, height: int = 0) -> None:
    """A horizontal bar chart of column `x` per `y`, the longest bar on top."""
    st.altair_chart(
        alt.Chart(df, mark="bar", height=height or 80 + 30 * len(df)).encode(
            alt.X(f"{x}:Q", title=label or x, axis=WHOLE),
            alt.Y(f"{y}:N", sort="-x", title=None),
            color=alt.value(palette()[0]),
            tooltip=[alt.Tooltip(f"{y}:N", title=y), alt.Tooltip(f"{x}:Q", title=label or x)],
        ),
        width="stretch",
    )


def series(columns: dict[str, str]) -> alt.Color:
    """The colour of a `series` field folded from `columns` (column -> legend name): the names in
    the given order, one hue each, and no legend when there is one series, as the title names it."""
    names = list(columns.values())
    legend = alt.Legend(orient="top", title=None) if len(names) > 1 else None
    return alt.Color(
        "series:N", scale=alt.Scale(domain=names, range=palette()[: len(names)]), legend=legend
    )


def show_plans(m: Match) -> None:
    """The match's plan changes as numbered plain text, with how often one repeated.

    The plans are model output: they go through st.text here, never st.markdown.
    """
    steps = enumerate(m.plan_steps, 1)
    st.text("\n".join(f"{i}. {plan}{f' (×{n})' if n > 1 else ''}" for i, (plan, n) in steps))
