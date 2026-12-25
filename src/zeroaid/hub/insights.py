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
LATE = review.CHECKPOINTS[1]  # game seconds: a match that ended earlier did not fail to reach town
SLOW_TOWN = 600.0  # game seconds: a town phase later than this is a slow one
MIN_REPEATS = 3  # tips on one topic before the advisor "keeps repeating" it
SINGLE_TRAINS = 0.5  # share of trains that were one unit
STACKED = 0.05  # share of commands queued behind another
GATHER_GAP = 120.0  # game seconds without a gather order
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


def _checkpoint(label: str, values: list[float]) -> str:
    """The last RECENT matches' median against the earlier ones."""
    now, before = values[:RECENT], values[RECENT:]
    text = f"{label} {median(now):.0f}"
    return text + (f" (earlier {median(before):.0f})" if before else "")


def opening_pace(matches: list[Match]) -> Insight | None:
    """The opening's population against Petra's town mark at the usual difficulty."""
    p10 = _values(matches, "pop_10")
    if len(p10) < MIN_MATCHES:
        return None
    petra, p5 = _usual(matches), _values(matches, "pop_5")
    town, now = petra.town_pop, median(p10[:RECENT])
    assert now is not None
    parts = [_checkpoint("10:00", p10)]
    if len(p5) >= MIN_MATCHES:
        parts.insert(0, _checkpoint("5:00", p5))
    gap = town - now
    where = f"{gap:.0f} short of it" if gap > 0 else f"{-gap:.0f} past it"
    kind = "act" if now < town / 2 else "watch" if now < town else "good"
    return Insight(
        "Opening pace",
        kind,
        f"Median population over your last {len(p10[:RECENT])} matches, {', '.join(parts)}."
        f" {petra.label} researches the town phase at {town} units: you are {where} at 10:00.",
        "Keep it up."
        if kind == "good"
        else f"Aim for {town} units by 10:00: train women without a break and build houses"
        " before the cap, not at it.",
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
    when = median(times)
    evidence = (
        f"{never} of {len(eligible)} matches never reached the town phase (counting those that"
        " reached it or ran past 10:00)."
        if never
        else "Every match that ran past 10:00 reached the town phase."
    )
    if when is not None:
        evidence = f"The town phase starts at {mmss(when)} (median). " + evidence
    kind = "act" if never * 3 >= len(eligible) else "watch" if (when or 0) > SLOW_TOWN else "good"
    town = _usual(matches).town_pop
    return Insight(
        "Town phase",
        kind,
        evidence,
        "Keep it up."
        if kind == "good"
        else f"Research the town phase the moment you reach {town} units, as Petra does.",
    )


def raids(matches: list[Match]) -> Insight | None:
    """When the biggest losses fall and how big they are."""
    lost = [found for m in matches if (found := m.loss)]
    if len(lost) < MIN_MATCHES:
        return None
    size, when = median(x[0] for x in lost), median(x[1] for x in lost)
    assert size is not None and when is not None
    petra = _usual(matches)
    return Insight(
        "Raids",
        "act" if len(lost) * 2 >= len(matches) else "watch",
        f"{len(lost)} of {len(matches)} matches lost a raid's worth of units: {size:.0f} at the"
        f" median, from about {mmss(when)}.",
        f"Have an army by {mmss(max(when - 60, 0))}."
        f" {petra.label} attacks: {petra.attack_summary()}.",
    )


def command_discipline(matches: list[Match]) -> Insight | None:
    """Training, stacking and gathering habits against fixed thresholds."""
    stats = [m.stats for m in matches if m.stats]
    if len(stats) < MIN_MATCHES:
        return None
    single = median((s.trains - s.batched) / s.trains for s in stats if s.trains)
    stacked, gap = median(s.stacked for s in stats), median(s.longest_gather_gap for s in stats)
    rearm = median(s.rearm for s in stats)
    assert stacked is not None and gap is not None
    facts, fixes = [], []
    if single is not None:
        facts.append(f"{single:.0%} of trains were one unit")
        if single > SINGLE_TRAINS:
            fixes.append("train in batches (hold Shift)")
    facts.append(f"{stacked:.0%} of commands stacked (latest {stats[0].stacked:.0%})")
    if stacked < STACKED:
        fixes.append("queue orders with Shift so workers build, then gather")
    facts.append(f"longest gather gap {mmss(gap)} (latest {mmss(stats[0].longest_gather_gap)})")
    if gap > GATHER_GAP:
        fixes.append(f"keep every stretch without a gather order under {mmss(GATHER_GAP)}")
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
    count: Counter[str] = Counter()
    for m in tipped:
        for a in filter(given_tip, m.advice):
            if isinstance(text := a.get("text"), str):
                count.update(
                    t
                    for t, words in THEMES.items()
                    if any(re.search(rf"\b{w}", text.lower()) for w in words)
                )
    top = [(t, n) for t, n in count.most_common(3) if n >= MIN_REPEATS]
    if not top:
        return None
    return Insight(
        "What the advisor keeps repeating",
        "watch",
        f"Over {len(tipped)} matches, tips on {', '.join(f'{t} ({n})' for t, n in top)}.",
        f"Sort out {top[0][0]} before the advisor has to bring it up again.",
    )


def civilisations(matches: list[Match]) -> Insight | None:
    """The civilisation with the best population at 10:00 (two matches each, two civilisations)."""
    if len(_values(matches, "pop_10")) < MIN_MATCHES:
        return None
    by: dict[str, list[int]] = {}
    for m in matches:
        if m.pop_10 is not None:
            by.setdefault(m.civ, []).append(m.pop_10)
    ranked = sorted(((median(v), c, len(v)) for c, v in by.items() if len(v) >= 2), reverse=True)
    if len(ranked) < 2:
        return None
    return Insight(
        "Best civilisation",
        "good",
        "Median population at 10:00: "
        + ", ".join(f"{c} {p:.0f} ({n} matches)" for p, c, n in ranked if p is not None)
        + ".",
        f"{ranked[0][1]} opens fastest for you; learn what it does well and bring it to"
        f" {ranked[-1][1]}.",
    )


def difficulty(matches: list[Match]) -> Insight | None:
    """The next difficulty, once the opening is past Petra's town mark at the usual one."""
    p10 = _values(matches, "pop_10")
    if len(p10) < MIN_MATCHES:
        return None
    petra, now = _usual(matches), median(p10[:RECENT])
    assert now is not None
    if petra.difficulty >= pace.VERY_HARD or now < petra.town_pop:
        return None
    nxt = pace.Petra(petra.difficulty + 1, petra.behavior, petra.pop_max)
    return Insight(
        "Next difficulty",
        "good",
        f"Median population at 10:00 over your last {len(p10[:RECENT])} matches is {now:.0f}, past"
        f" Petra's town mark of {petra.town_pop} at {petra.name}.",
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
    breaks = [b - a for a, b in zip(starts, starts[1:], strict=False)] + [now - starts[-1]]
    longest = max(breaks) / timedelta(days=1)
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
    raids,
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
