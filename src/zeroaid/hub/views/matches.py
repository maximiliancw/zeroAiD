"""Every match as a sortable, filterable table; selecting a row opens it on the Match page."""

import streamlit as st

from zeroaid.hub.history import Match
from zeroaid.hub.views import _common, match


def num(label: str, fmt: str = "%d"):
    return st.column_config.NumberColumn(label, format=fmt)


COLUMNS = {
    "started": st.column_config.DatetimeColumn("Started", format=_common.DATE_COLUMN),
    "civ": "Civ",
    "difficulty": "Difficulty",
    "behavior": "Behavior",
    "duration": num("Duration (min)", "%.1f"),
    "phase": "Phase",
    "pop_5": num("Pop 5:00"),
    "pop_10": num("Pop 10:00"),
    "town_at": num("Town (min)", "%.1f"),
    "city_at": num("City (min)", "%.1f"),
    "peak_pop": num("Peak pop"),
    "peak_workers": num("Peak workers"),
    "loss": num("Biggest raid loss"),
    "tips": num("Tips"),
    "questions": num("Questions"),
    "apm": num("Commands/min", "%.1f"),
    "stacked": num("Stacked", "%.0f %%"),
    "single_trains": num("Single-unit trains"),
    "longest_gather_gap": num("Longest gather gap (min)", "%.1f"),
    "rearm": num("Back to work (s)", "%.0f"),
    "resigned": "Resigned",
}


def _text(m: Match) -> str:
    """What the search looks through."""
    return " ".join([m.civ, m.phase, m.petra.name, m.petra.behavior, m.review or ""]).lower()


def render(found: list[Match]) -> None:
    if not _common.has(found):
        return
    st.title("Matches")
    df = _common.frame(found)
    top, bottom = st.columns(2)
    civs = top.multiselect("Civilisation", sorted(df["civ"].unique()))
    levels = bottom.multiselect("Difficulty", sorted(df["difficulty"].unique()))
    days = top.date_input("Dates", (df["started"].min().date(), df["started"].max().date()))
    longer = bottom.slider("Minimum duration (min)", 0, 120, 0)
    query = st.text_input("Search civilisation, phase, difficulty, behavior and review").lower()

    keep = df["duration"] >= longer
    if civs:
        keep &= df["civ"].isin(civs)
    if levels:
        keep &= df["difficulty"].isin(levels)
    if isinstance(days, tuple) and len(days) == 2:
        keep &= df["started"].dt.date.between(*days)
    if query:
        keep &= df["id"].isin([m.id for m in found if query in _text(m)])
    view = df[keep].reset_index(drop=True)

    st.caption(f"{len(view)} of {len(df)} matches")
    event = st.dataframe(
        view,
        column_order=list(COLUMNS),
        column_config=COLUMNS,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        height=600,
    )
    if event.selection.rows:
        st.session_state["match"] = int(view.loc[event.selection.rows[0], "id"])
        st.page_link(
            _common.page(match.render, *match.PAGE),
            label="Open this match",
            icon=":material/arrow_forward:",
        )
