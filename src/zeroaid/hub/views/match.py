"""One match: population over time, the review, the command stats and the advisor's timeline."""

import altair as alt
import pandas as pd
import streamlit as st

from zeroaid.digest import mmss
from zeroaid.hub.history import Match
from zeroaid.hub.views import _common

SERIES = ("pop", "popCap", "workers")
PAGE = ("Match", ":material/sports_esports:", "match")  # title, icon, url path


def _label(m: Match) -> str:
    return f"{m.started:{_common.DATE_FMT}} · {m.civ} · {mmss(m.duration)}"


def _chart(m: Match) -> alt.LayerChart | alt.FacetChart:
    """The three series over game minutes, with a vertical rule where each phase starts."""
    df = pd.DataFrame([{"minute": s["time"] / 60} | {k: s[k] for k in SERIES} for s in m.samples])
    lines = (
        alt.Chart(df, mark="line")
        .transform_fold(list(SERIES), as_=["series", "units"])
        .encode(x=alt.X("minute:Q", title="game minutes"), y="units:Q", color="series:N")
    )
    marks = pd.DataFrame(
        [{"minute": t / 60, "phase": name} for t, name in m.phase_changes],
        columns=["minute", "phase"],
    )
    rules = alt.Chart(marks, mark=alt.MarkDef("rule", strokeDash=[4, 4])).encode(
        x="minute:Q", tooltip="phase:N"
    )
    labels = alt.Chart(
        marks, mark=alt.MarkDef("text", align="left", dx=4, dy=-4, baseline="top")
    ).encode(x="minute:Q", text="phase:N", y=alt.value(0))
    return lines + rules + labels


def _commands(m: Match) -> None:
    st.subheader("Commands")
    if m.stats is None:
        st.caption("No command stats: no replay matched this match.")
        return
    types = pd.DataFrame(
        {"type": list(m.stats.by_type), "commands": list(m.stats.by_type.values())}
    )
    _common.hbar(types, "commands", "type")


def _text(record: dict) -> str:
    """What the advisor said; a tip call with nothing to say reads "(no tip)"."""
    return record.get("text") or ("(no tip)" if record.get("kind") == "tip" else "")


def _timeline(m: Match) -> None:
    st.subheader("Advisor")
    if not m.advice:
        st.caption("The advisor logged nothing for this match.")
        return
    st.dataframe(
        pd.DataFrame(
            {
                "Time": [mmss(a.get("game_time", 0)) for a in m.advice],
                "Kind": [a.get("kind") for a in m.advice],
                "Question": [a.get("question") or "" for a in m.advice],
                "Text": [_text(a) for a in m.advice],
            }
        ),
        column_config={
            "Question": st.column_config.TextColumn(width="medium"),
            "Text": st.column_config.TextColumn(width="large"),
        },
        hide_index=True,
        width="stretch",
    )
    if m.plans:
        st.markdown("**Plan changes**\n" + _common.plan_lines(m))


def render(found: list[Match]) -> None:
    if not _common.has(found):
        return
    st.title("Match")
    by_id = {m.id: m for m in found}
    chosen = st.session_state.get("match")
    ids = list(by_id)
    picked = st.selectbox(
        "Match",
        ids,
        index=ids.index(chosen) if chosen in by_id else 0,
        format_func=lambda i: _label(by_id[i]),
    )
    st.session_state["match"] = picked
    m = by_id[picked]
    st.altair_chart(_chart(m), width="stretch")
    st.subheader("Review")
    if m.review_body is None:
        st.markdown("_No review was written for this match._")
    else:
        st.markdown(m.review_body)
    _commands(m)
    _timeline(m)
