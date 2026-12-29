"""Every match as a sortable, filterable table; selecting a row opens it on the Match page."""

import streamlit as st

from zeroaid.hub.history import Match
from zeroaid.hub.views import _common


def num(label: str, fmt: str = "%d", help: str | None = None):
    return st.column_config.NumberColumn(label, format=fmt, help=help)


COLUMNS = {
    "started": st.column_config.DatetimeColumn("Started", format=_common.DATE_COLUMN, pinned=True),
    "civ": st.column_config.TextColumn("Civilisation", pinned=True),
    "difficulty": "Difficulty",
    "behavior": "Behavior",
    "duration": num("Duration (min)", "%.1f"),
    "phase": "Phase",
    "pop_5": num("Population at 5:00"),
    "pop_10": num("Population at 10:00"),
    "town_at": num("Town phase (min)", "%.1f"),
    "city_at": num("City phase (min)", "%.1f"),
    "at_cap": num("At population cap (min)", "%.1f", "Time at the cap, with nothing trainable"),
    "peak_pop": num("Peak population"),
    "peak_workers": num("Peak workers", help="Units that gather or build, citizen soldiers too"),
    "loss": num("Biggest population drop", help="Units lost within three minutes"),
    "tips": num("Tips"),
    "questions": num("Questions"),
    "apm": num("Commands per minute", "%.1f"),
    "stacked": num("Stacked commands", "%.0f%%", "Share of commands queued with Shift"),
    "single_trains": num("Single-unit trains"),
    "longest_gather_gap": num("Longest gather gap (min)", "%.1f"),
    "rearm": num("Back to work (s)", "%.0f", "Seconds from an army move back to work"),
    "resigned": "Resigned",
}


def _text(m: Match) -> str:
    """What the search looks through."""
    parts = [m.civ, m.civ_name, m.phase, m.petra.name, m.petra.behavior, m.review or ""]
    return " ".join(parts).lower()


def _reset() -> None:
    # New widget keys: fresh widgets with their defaults. Deleting the old keys would leave the
    # browser's copy of the values in place.
    st.session_state["filters"] = st.session_state.get("filters", 0) + 1


def render(found: list[Match]) -> None:
    if not _common.has(found, "Matches"):
        return
    if "match" in st.query_params:  # left over from the Match page in the browser's history
        del st.query_params["match"]
    df = _common.frame(found)
    k = f"-{st.session_state.get('filters', 0)}"
    top, bottom = st.columns(2)
    civs = top.multiselect("Civilisation", sorted(df["civ"].unique()), key="civs" + k)
    levels = bottom.multiselect("Difficulty", sorted(df["difficulty"].unique()), key="levels" + k)
    first, last = df["started"].min().date(), df["started"].max().date()
    days = top.date_input("Dates", (first, last), key="days" + k)
    longer = bottom.slider("Minimum duration (min)", 0, 120, 0, key="longer" + k)
    query = st.text_input(
        "Search civilisation, phase, difficulty, behavior and review", key="query" + k
    ).lower()
    st.button("Reset filters", on_click=_reset)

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
    if view.empty:
        st.info("No match fits the filters.")
        return
    st.caption("Select a row to open the match.")
    event = st.dataframe(
        view,
        column_order=list(COLUMNS),
        column_config=COLUMNS,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )
    if event.selection.rows:
        chosen = int(view.loc[event.selection.rows[0], "id"])
        st.switch_page(_common.page("match"), query_params={"match": str(chosen)})
