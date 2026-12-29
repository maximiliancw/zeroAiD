"""The hub's data layer: what the advisor wrote to disk, joined into one record per match.

Nothing here writes or calls an endpoint. Any file may be torn, foreign or missing (the advisor
can be killed mid-write), so a bad line or file is skipped and the rest still loads.
"""

import json
import re
import statistics
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby, pairwise
from pathlib import Path

from zeroaid import commands, pace, review

_DEADLINE = re.compile(r"by \d+:\d\d")  # the "by MM:SS" a plan names for its first step
CIVS = {  # the game's civ codes, as the samples hold them, to the names the player knows
    "athen": "Athenians",
    "brit": "Britons",
    "cart": "Carthaginians",
    "gaul": "Gauls",
    "han": "Han",
    "iber": "Iberians",
    "kush": "Kushites",
    "mace": "Macedonians",
    "maur": "Mauryas",
    "pers": "Persians",
    "ptol": "Ptolemies",
    "rome": "Romans",
    "sele": "Seleucids",
    "spart": "Spartans",
}


def median(values: Iterable[float | None]) -> float | None:
    """The median of the values that are not None, or None when none are left: a blank cell,
    never a zero."""
    found = [v for v in values if v is not None]
    return statistics.median(found) if found else None


def given_tip(record: dict) -> bool:
    """Whether an advisor record is a tip call that had a tip to give."""
    return record.get("kind") == "tip" and not record.get("none")


@dataclass(frozen=True)
class Match:
    id: int  # ms timestamp of the match start
    samples: list[dict]  # sorted by time; never empty
    review: str | None  # the .md text
    stats: commands.Stats | None
    advice: list[dict]  # advisor records of this match, by `at`

    @property
    def started(self) -> datetime:
        return datetime.fromtimestamp(self.id / 1000)

    @property
    def civ(self) -> str:
        return self.samples[0].get("civ", "?")

    @property
    def civ_name(self) -> str:
        """The civilisation's name; a code from a mod the table does not know is shown as is."""
        return CIVS.get(self.civ, self.civ)

    @property
    def duration(self) -> float:
        return self.samples[-1]["time"]

    @property
    def at_cap(self) -> float:
        """Game seconds spent at the population cap, where nothing could be trained: the time
        from a capped sample to the next. A sample without a known cap (`popCap` null) is not
        capped."""
        return sum(
            b["time"] - a["time"]
            for a, b in pairwise(self.samples)
            if review.finite(a.get("popCap")) and a["pop"] >= a["popCap"]
        )

    @property
    def phase(self) -> str:
        return self.samples[-1]["phase"]

    @property
    def peak_pop(self) -> int:
        return max(s["pop"] for s in self.samples)

    @property
    def peak_workers(self) -> int:
        return max(s["workers"] for s in self.samples)

    @property
    def pop_5(self) -> int | None:
        return review.pop_at(self.samples, review.CHECKPOINTS[0])

    @property
    def pop_10(self) -> int | None:
        return review.pop_at(self.samples, review.CHECKPOINTS[1])

    def _reached(self, phase: str) -> float | None:
        """Game time the match entered `phase`. None when it began there (an advisor restart
        mid-match never saw the change) or never got there."""
        return next((t for t, p in self.phase_changes if p == phase), None)

    @property
    def town_at(self) -> float | None:
        return self._reached("town")

    @property
    def city_at(self) -> float | None:
        return self._reached("city")

    @property
    def loss(self) -> tuple[int, float, float] | None:
        """Units lost in the biggest population drop, and the game times it fell from and to."""
        if (found := review.biggest_loss(self.samples)) is None:
            return None
        a, b = found
        return a["pop"] - b["pop"], a["time"], b["time"]

    @property
    def petra(self) -> pace.Petra:
        """The match's Petra; a sample without `enemies` (older matches) gets a medium one."""
        return pace.Petra.from_snapshot(self.samples[0])

    @property
    def resigned(self) -> bool:
        return self.stats is not None and "resign" in self.stats.by_type

    @property
    def tips(self) -> int:
        return sum(map(given_tip, self.advice))

    @property
    def questions(self) -> int:
        return sum(1 for a in self.advice if a.get("kind") == "answer")

    @property
    def plans(self) -> list[str]:
        """The plan after each tip that changed it, in order."""
        found: list[str] = []
        for a in self.advice:
            if a.get("kind") == "tip" and (plan := a.get("plan")) and plan not in found[-1:]:
                found.append(plan)
        return found

    @property
    def plan_steps(self) -> list[tuple[str, int]]:
        """`plans` with consecutive ones that differ only in their deadline folded into the last
        of them and how many there were."""
        steps = []
        for _, group in groupby(self.plans, lambda p: _DEADLINE.sub("", p)):
            same = list(group)
            steps.append((same[-1], len(same)))
        return steps

    @property
    def review_body(self) -> str | None:
        """The review without its `# Match ...` heading line, which the page replaces."""
        if self.review is None:
            return None
        first, _, rest = self.review.partition("\n")
        return rest.strip() if first.startswith("# ") else self.review

    @property
    def phase_changes(self) -> list[tuple[float, str]]:
        """Game time and name of every phase the match entered after its first sample."""
        return [
            (s["time"], s["phase"])
            for before, s in zip(self.samples, self.samples[1:], strict=False)
            if s["phase"] != before["phase"]
        ]


def advice_log(path: Path | None) -> list[dict]:
    """Every advisor record by time, with `when` as local time; a missing log or a torn line is
    skipped. Records from before the first recorded match belong to no match but are still here."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines() if path else []
    except (OSError, ValueError):
        return []
    found = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or not review.finite(record.get("at")):
            continue
        try:
            when = datetime.fromtimestamp(record["at"]).strftime("%Y-%m-%d %H:%M:%S")
        except (OverflowError, OSError, ValueError):  # a number, but not a time
            continue
        game_time = record.get("game_time")  # the pages format it: null or NaN would crash them
        found.append(
            record | {"when": when, "game_time": game_time if review.finite(game_time) else 0.0}
        )
    return sorted(found, key=lambda r: r["at"])


def _text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None


def load(folder: Path, records: list[dict]) -> list[Match]:
    """Every match in the reviews folder, newest first, with its share of the advisor `records`
    (see advice_log). A match needs a readable sample; its review, command stats and advice are
    optional. The log has no match id, so a record belongs to the match that started last at or
    before it: even a tip a minute after the end."""
    ids = sorted(int(p.stem) for p in folder.glob("*.jsonl") if p.stem.isdecimal())
    samples = {i: review.read_samples(folder / f"{i}.jsonl") for i in ids}
    ids = [i for i in ids if samples[i]]
    advice: dict[int, list[dict]] = {i: [] for i in ids}
    starts = [i / 1000 for i in ids]
    for record in records:
        if (k := bisect_right(starts, record["at"]) - 1) >= 0:  # before the first match: none
            advice[ids[k]].append(record)
    return [
        Match(
            i,
            samples[i],
            _text(folder / f"{i}.md"),
            commands.load(folder / f"{i}.commands.json"),
            advice[i],
        )
        for i in reversed(ids)
    ]


def rows(matches: list[Match]) -> list[dict]:
    """One flat row per match; `started` is local time. Missing numbers are None, so a table
    shows blanks, and `loss` is the units lost."""
    out = []
    for m in matches:
        s = m.stats
        out.append(
            {
                "id": m.id,
                "started": m.started,
                "civ": m.civ_name,
                "duration": m.duration,
                "phase": m.phase,
                "peak_pop": m.peak_pop,
                "peak_workers": m.peak_workers,
                "pop_5": m.pop_5,
                "pop_10": m.pop_10,
                "town_at": m.town_at,
                "city_at": m.city_at,
                "at_cap": m.at_cap,
                "loss": m.loss[0] if m.loss else None,
                "difficulty": m.petra.name,
                "behavior": m.petra.behavior,
                "resigned": m.resigned,
                "tips": m.tips,
                "questions": m.questions,
                "apm": s.per_minute if s else None,
                "stacked": s.stacked if s else None,
                "single_trains": s.trains - s.batched if s else None,
                "longest_gather_gap": s.longest_gather_gap if s else None,
                "rearm": s.rearm if s else None,
            }
        )
    return out


def _numbers(records: list[dict], key: str) -> list[float]:
    return [v for r in records if isinstance(v := r.get(key), int | float)]


def totals(matches: list[Match]) -> dict:
    """The dashboard's headline numbers; empty without matches. Each median comes with the count
    of matches that had the value: a match that ended at 4:35 has no 5:00 population."""
    if not matches:
        return {}
    advice = [a for m in matches for a in m.advice]
    pop_5, pop_10 = [m.pop_5 for m in matches], [m.pop_10 for m in matches]
    town_at = [m.town_at for m in matches]
    return {
        "matches": len(matches),
        "hours": sum(m.duration for m in matches) / 3600,
        "median_pop_5": median(pop_5),
        "median_pop_10": median(pop_10),
        "median_town_at": median(town_at),
        "with_pop_5": sum(v is not None for v in pop_5),
        "with_pop_10": sum(v is not None for v in pop_10),
        "with_town_at": sum(v is not None for v in town_at),
        "tips": sum(m.tips for m in matches),
        "questions": sum(m.questions for m in matches),
        "median_latency": median(_numbers(advice, "latency_s")),
        "tokens": sum(_numbers(advice, "tokens_in") + _numbers(advice, "tokens_out")),
    }


def tip_hit_rate(records: list[dict]) -> float | None:
    """The share of the advisor's tip calls that had a tip to give; None without any."""
    calls = [a for a in records if a.get("kind") == "tip"]
    return sum(map(given_tip, calls)) / len(calls) if calls else None


def modes(records: list[dict]) -> dict[str, int]:
    """Advisor records per mode; records from before the mode was logged are left out."""
    found = [a["mode"] for a in records if a.get("mode")]
    return {mode: found.count(mode) for mode in sorted(set(found))}


def unmatched(matches: list[Match], records: list[dict]) -> int:
    """Records of the advisor log that belong to no match: they predate the first one."""
    return len(records) - sum(len(m.advice) for m in matches)
