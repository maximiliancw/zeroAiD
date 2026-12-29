"""One match: population over time, the review, the command stats and the advisor's timeline."""

import altair as alt
import pandas as pd
import streamlit as st

from zeroaid.digest import mmss
from zeroaid.hub.history import Match
from zeroaid.hub.views import _common

SERIES = {"pop": "population", "popCap": "population cap", "workers": "workers"}
KINDS = {"brief": "Civ brief", "tip": "Tip", "answer": "Answer"}


def _label(m: Match) -> str:
    return f"{m.started:{_common.DATE_FMT}} · {m.civ_name} · {mmss(m.duration)}"


def _chart(m: Match) -> alt.LayerChart | alt.FacetChart:
    """The three series over game minutes, with a vertical rule where each phase starts."""
    df = pd.DataFrame(
        [{"minute": s["time"] / 60} | {v: s.get(k) for k, v in SERIES.items()} for s in m.samples]
    )
    lines = (
        alt.Chart(df, mark=alt.MarkDef("line", strokeWidth=2))
        .transform_fold(list(SERIES.values()), as_=["series", "units"])
        .encode(
            alt.X("minute:Q", title="game minutes", axis=_common.WHOLE),
            alt.Y("units:Q", axis=_common.WHOLE),
            _common.series(SERIES),
            tooltip=[
                alt.Tooltip("minute:Q", title="minute", format=".1f"),
                alt.Tooltip("series:N", title="series"),
                alt.Tooltip("units:Q", title="units"),
            ],
        )
    )
    marks = pd.DataFrame(
        [{"minute": t / 60, "phase": name} for t, name in m.phase_changes],
        columns=["minute", "phase"],
    )
    rules = alt.Chart(
        marks, mark=alt.MarkDef("rule", strokeDash=[4, 4], color=_common.MUTED)
    ).encode(x="minute:Q", tooltip="phase:N")
    text = alt.MarkDef("text", align="left", dx=4, dy=-4, baseline="top", color=_common.MUTED)
    labels = alt.Chart(marks, mark=text).encode(x="minute:Q", text="phase:N", y=alt.value(0))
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
                "Kind": [KINDS.get(a.get("kind"), a.get("kind")) for a in m.advice],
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
        st.markdown("**Plan changes**")
        _common.show_plans(m)


def _chosen() -> int | None:
    """The match in the URL (`?match=<id>`): set by the Matches page and by this one, so a reload
    keeps it."""
    raw = st.query_params.get("match", "")
    return int(raw) if raw.isdecimal() else None


def render(found: list[Match]) -> None:
    if not _common.has(found, "Match"):
        return
    by_id = {m.id: m for m in found}
    chosen = _chosen()
    ids = list(by_id)
    picked = st.selectbox(
        "Match",
        ids,
        index=ids.index(chosen) if chosen in by_id else 0,
        format_func=lambda i: _label(by_id[i]),
    )
    st.query_params["match"] = str(picked)
    m = by_id[picked]
    st.altair_chart(_chart(m), width="stretch")
    st.subheader("Review")
    if m.review_body is None:
        st.markdown("_No review was written for this match._")
    else:
        st.markdown(m.review_body)
    _commands(m)
    _timeline(m)
