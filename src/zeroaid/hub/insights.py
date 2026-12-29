"""What the hub tells the player: a few rules over the matches, most actionable first.

Each rule reads the matches (newest first) and answers with one Insight or None. A rule needs
MIN_MATCHES matches with the data it reads: below that a number is an anecdote, not a habit.
"""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from zeroaid import pace, review
from zeroaid.digest import mmss
from zeroaid.hub.history import Match, given_tip, median

MIN_MATCHES = 3
RECENT = 5  # matches that count as "lately" against the earlier ones
# Share by which "lately" may fall short of the player's own earlier median before a rule acts.
# The player's earlier matches are the only yardstick on disk: nothing here knows what a good
# town phase time or stacking share is in general.
SLIP = 0.15
LATE = review.CHECKPOINTS[1]  # game seconds: a match that ended earlier did not fail to reach town
MIN_REPEATS = 3  # matches with a tip on one topic before the advisor "keeps repeating" it
SINGLE_TRAINS = 0.5  # more than half of the trains were one unit: most of them
REARM = 30.0  # game seconds from an army move back to work
THEMES = {
    "housing": ("house", "pop cap", "population cap"),
    "barracks": ("barracks",),
    "wood": ("wood",),
    "food": ("food", "farm"),
    "idle": ("idle",),
    "phase": ("phase",),
    "army": ("army", "soldier", "attack", "defen"),
    "market/trade": ("market", "trade"),
}


@dataclass(frozen=True)
class Insight:
    title: str
    kind: Literal["good", "watch", "act"]
    evidence: str  # the numbers, in one or two sentences
    advice: str  # what to do next match


def _usual(matches: list[Match]) -> pace.Petra:
    """The Petra the player usually faces: the most common difficulty, from its newest match."""
    petras = [m.petra for m in matches]
    top = Counter(p.difficulty for p in petras).most_common(1)[0][0]
    return next(p for p in petras if p.difficulty == top)


def _values(matches: list[Match], attr: str) -> list[Any]:
    """The matches' `attr` where they have one, newest first."""
    return [v for m in matches if (v := getattr(m, attr)) is not None]


def _trend(values: list[float]) -> tuple[float | None, float | None]:
    """The medians of the last RECENT values (newest first) and of the earlier ones."""
    return median(values[:RECENT]), median(values[RECENT:])


def _checkpoint(label: str, values: list[float]) -> str:
    """The last RECENT matches' median against the earlier ones."""
    now, before = _trend(values)
    text = f"{label} {now:.0f}"
    return text + (f" (earlier {before:.0f})" if before is not None else "")


def opening_pace(matches: list[Match]) -> Insight | None:
    """The opening's population lately against the player's own earlier matches."""
    p10 = _values(matches, "pop_10")
    if len(p10) < MIN_MATCHES:
        return None
    p5 = _values(matches, "pop_5")
    now, before = _trend(p10)
    assert now is not None
    parts = [_checkpoint("10:00", p10)]
    if len(p5) >= MIN_MATCHES:
        parts.insert(0, _checkpoint("5:00", p5))
    if before is None:  # nothing of the player's own to set the recent matches against yet
        kind, target = "watch", f"Beat your best so far, {max(p10)}, by 10:00"
    else:
        kind = "act" if now < before * (1 - SLIP) else "watch" if now < before else "good"
        target = f"Get back to {before:.0f} by 10:00"
    return Insight(
        "Opening pace",
        kind,
        f"Median population over your last {len(p10[:RECENT])} matches, {', '.join(parts)}.",
        f"Keep it up: your best 10:00 so far is {max(p10)}."
        if kind == "good"
        else f"{target}: train women without a break and build houses before the cap, not at it.",
    )


def town_phase(matches: list[Match]) -> Insight | None:
    """When the town phase starts, and how often it never does."""
    eligible = [
        m for m in matches if m.town_at is not None or (m.phase == "village" and m.duration >= LATE)
    ]
    if len(eligible) < MIN_MATCHES:
        return None
    times = _values(eligible, "town_at")
    never = len(eligible) - len(times)
    now, before = _trend(times)
    evidence = (
        f"{never} of {len(eligible)} matches never reached the town phase (counting those that"
        " reached it or ran past 10:00)."
        if never
        else "Every match that ran past 10:00 reached the town phase."
    )
    if now is not None:
        earlier = f", earlier {mmss(before)}" if before is not None else ""
        evidence = f"The town phase starts at {mmss(now)} (median{earlier}). " + evidence
    # Half the matches never getting there is the problem; a later town phase than the player's
    # own earlier matches, or the odd match without one, is worth a look.
    slower = now is not None and before is not None and now > before * (1 + SLIP)
    kind = "act" if never * 2 >= len(eligible) else "watch" if never or slower else "good"
    return Insight(
        "Town phase",
        kind,
        evidence,
        "Keep it up."
        if kind == "good"
        else "Research the town phase at the civic centre as soon as you can afford it"
        + (f": your fastest was {mmss(min(times))}." if times else "."),
    )


def drops(matches: list[Match]) -> Insight | None:
    """When the biggest population drops fall and how big they are. The samples hold only the
    population, so a drop may be a raid, the player's own lost attack or the final collapse."""
    lost = [found for m in matches if (found := m.loss)]
    if len(lost) < MIN_MATCHES:
        return None
    size, when = median(x[0] for x in lost), median(x[1] for x in lost)
    assert size is not None and when is not None
    petra = _usual(matches)
    return Insight(
        "Population drops",
        "act" if len(lost) * 2 >= len(matches) else "watch",
        f"{len(lost)} of {len(matches)} matches had a population drop of {review.LOSS_MIN} or"
        f" more within {mmss(review.LOSS_WINDOW)}: {size:.0f} at the median, from about"
        f" {mmss(when)}. A drop is a raid, a lost attack of your own or the end of the match.",
        f"Have an army by {mmss(max(when - 60, 0))}."
        f" {petra.label} attacks: {petra.attack_summary()}.",
    )


def command_discipline(matches: list[Match]) -> Insight | None:
    """Training and stacking habits: most trains single, stacking lately below the player's own
    earlier share, the army slow to get back to work. Stretches without a gather order are not
    read: workers keep gathering without orders, so a gap is not idleness."""
    stats = [m.stats for m in matches if m.stats]
    if len(stats) < MIN_MATCHES:
        return None
    single = median((s.trains - s.batched) / s.trains for s in stats if s.trains)
    stacked = median(s.stacked for s in stats)
    stacked_now, stacked_before = _trend([s.stacked for s in stats])
    rearm = median(s.rearm for s in stats)
    assert stacked is not None and stacked_now is not None
    facts, fixes = [], []
    if single is not None:
        facts.append(f"{single:.0%} of trains were one unit")
        if single > SINGLE_TRAINS:
            fixes.append("train in batches (hold Shift)")
    facts.append(f"{stacked:.0%} of commands stacked (latest {stats[0].stacked:.0%})")
    if stacked_before is not None and stacked_now < stacked_before * (1 - SLIP):
        fixes.append(
            f"queue orders with Shift again: lately {stacked_now:.0%} of commands stacked,"
            f" earlier {stacked_before:.0%}"
        )
    if rearm is not None:
        facts.append(f"back to work {mmss(rearm)} after an army move")
        if rearm > REARM:
            fixes.append("send the army's units back to work right after a move")
    return Insight(
        "Command discipline",
        "act" if len(fixes) > 1 else "watch" if fixes else "good",
        f"Median over {len(stats)} matches: {', '.join(facts)}.",
        f"{'; '.join(fixes).capitalize()}." if fixes else "Keep it up.",
    )


def advisor_themes(matches: list[Match]) -> Insight | None:
    """The topics the advisor's tips keep coming back to."""
    tipped = [m for m in matches if m.tips]
    if len(tipped) < MIN_MATCHES:
        return None
    count: Counter[str] = Counter()  # matches with a tip on the theme, not tips: a habit recurs
    for m in tipped:
        texts = [
            a["text"].lower() for a in filter(given_tip, m.advice) if isinstance(a.get("text"), str)
        ]
        count.update(
            t
            for t, words in THEMES.items()
            if any(re.search(rf"\b{w}", text) for text in texts for w in words)
        )
    top = [(t, n) for t, n in count.most_common(3) if n >= MIN_REPEATS]
    if not top:
        return None
    return Insight(
        "What the advisor keeps repeating",
        "watch",
        f"Over {len(tipped)} matches, tips on "
        + ", ".join(f"{t} (in {n} matches)" for t, n in top)
        + ".",
        f"Sort out {top[0][0]} before the advisor has to bring it up again.",
    )


def civilisations(matches: list[Match]) -> Insight | None:
    """The civilisation with the best population at 10:00: MIN_MATCHES matches each, at the
    difficulty the player usually faces, at least two civilisations."""
    if len(_values(matches, "pop_10")) < MIN_MATCHES:
        return None
    usual = _usual(matches)
    by: dict[str, list[int]] = {}
    for m in matches:
        if m.pop_10 is not None and m.petra.difficulty == usual.difficulty:
            by.setdefault(m.civ_name, []).append(m.pop_10)
    ranked = sorted(
        ((median(v), c, len(v)) for c, v in by.items() if len(v) >= MIN_MATCHES), reverse=True
    )
    if len(ranked) < 2:
        return None
    return Insight(
        "Best civilisation",
        "good",
        f"Median population at 10:00 at {usual.name}: "
        + ", ".join(f"{c} {p:.0f} ({n} matches)" for p, c, n in ranked if p is not None)
        + ".",
        f"{ranked[0][1]} opens fastest for you; learn what it does well and bring it to"
        f" {ranked[-1][1]}.",
    )


def difficulty(matches: list[Match]) -> Insight | None:
    """The next difficulty, once the last matches at the usual one were kept up without a
    resignation and the opening holds against the earlier ones there."""
    if not matches:
        return None
    petra = _usual(matches)
    same = [m for m in matches if m.petra.difficulty == petra.difficulty]
    p10 = _values(same, "pop_10")
    now, before = _trend(p10)
    if petra.difficulty >= pace.VERY_HARD or now is None or before is None or now < before:
        return None
    recent = same[:RECENT]
    if any(m.resigned for m in recent):
        return None
    nxt = pace.Petra(petra.difficulty + 1, petra.behavior, petra.pop_max)
    return Insight(
        "Next difficulty",
        "good",
        f"Your last {len(recent)} matches at {petra.name}: none resigned, median population at"
        f" 10:00 {now:.0f} (earlier {before:.0f}).",
        f"Try {nxt.name}: its Petra gathers at {pace.RATE[nxt.difficulty]:.2f}x.",
    )


def rhythm(matches: list[Match], now: datetime | None = None) -> Insight | None:
    """How often the player plays, and the longest break."""
    if len(matches) < MIN_MATCHES:
        return None
    now = now or datetime.now()
    starts = sorted(m.started for m in matches)
    week = sum(1 for s in starts if now - s <= timedelta(days=7))
    month = sum(1 for s in starts if now - s <= timedelta(days=30))
    # Between matches only: the time since the last one is still running, not a break.
    longest = max(b - a for a, b in zip(starts, starts[1:], strict=False)) / timedelta(days=1)
    return Insight(
        "Rhythm",
        "good" if week else "watch",
        f"{week} matches in the last 7 days, {month} in the last 30; the longest break between"
        f" matches was {longest:.0f} days.",
        "Keep the rhythm." if week else "Play one match this week: the opening is a habit.",
    )


RULES: tuple[Callable[[list[Match]], Insight | None], ...] = (
    opening_pace,
    town_phase,
    drops,
    command_discipline,
    advisor_themes,
    civilisations,
    difficulty,
    rhythm,
)
RANK = {"act": 0, "watch": 1, "good": 2}


def insights(matches: list[Match]) -> list[Insight]:
    """Every rule that has something to say, the most actionable first."""
    found = [i for rule in RULES if (i := rule(matches))]
    return sorted(found, key=lambda i: RANK[i.kind])
