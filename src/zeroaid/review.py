"""Post-match review: one match's pace, written where the chat cannot reach it.

The mod's chat is gone once the match ends, so the review lands in a file and
`zeroaid review` prints the newest one. The samples go to a JSONL beside it, because the
service exits after 60 s without a snapshot: a pause longer than that restarts the advisor
mid-match, and the review must still cover the whole match.
"""

import json
import logging
import math
import statistics
from collections.abc import Sequence
from pathlib import Path

from zeroaid import commands, pace
from zeroaid.digest import mmss

log = logging.getLogger(__name__)

SAMPLE_EVERY = 30.0  # game seconds between samples
CHECKPOINTS = (300.0, 600.0)  # game seconds: the opening, compared against the player's own matches
LOSS_WINDOW = 180.0  # game seconds: a raid's worth of population loss
LOSS_MIN = 10  # units; a smaller fall is attrition, not a raid
SAMPLE_KEYS = frozenset({"time", "pop", "popCap", "workers", "phase"})


def _grid_after(t: float) -> float:
    """The first grid point after t."""
    return (t // SAMPLE_EVERY + 1) * SAMPLE_EVERY


def pop_at(samples: Sequence[dict], t: float) -> int | None:
    """Population at game time t: the sample on that grid point, None when the match missed it."""
    s = min(samples, key=lambda s: abs(s["time"] - t))
    reached = samples[-1]["time"] >= t  # a match that ended at 4:35 has no 5:00
    return s["pop"] if reached and abs(s["time"] - t) <= SAMPLE_EVERY else None


def _checkpoints(samples: Sequence[dict], earlier: Sequence[Sequence[dict]]) -> str | None:
    """The opening's population against the median of the player's own earlier matches: the
    only growth yardstick on disk, since the replay records none of Petra's commands."""
    parts = []
    for t in CHECKPOINTS:
        if (pop := pop_at(samples, t)) is None:
            continue
        part = f"at {mmss(t)}: {pop}"
        others = [p for e in earlier if (p := pop_at(e, t)) is not None]
        if len(others) >= 2:
            part += f" (your last {len(others)} matches: {statistics.median(others):.0f})"
        parts.append(part)
    return f"- Population {', '.join(parts)}." if parts else None


def biggest_loss(samples: Sequence[dict]) -> tuple[dict, dict] | None:
    """The biggest fall in population within LOSS_WINDOW: the raid the player should read about."""
    best, most = None, LOSS_MIN - 1
    for i, a in enumerate(samples):
        for b in samples[i + 1 :]:
            if b["time"] - a["time"] > LOSS_WINDOW:
                break
            if a["pop"] - b["pop"] > most:
                best, most = (a, b), a["pop"] - b["pop"]
    return best


def render(
    match,
    samples: Sequence[dict],
    stats: commands.Stats | None = None,
    previous: Sequence[commands.Stats] = (),
    earlier: Sequence[Sequence[dict]] = (),
) -> str:
    first, last = samples[0], samples[-1]
    petra = pace.Petra.from_snapshot(first)
    pop_max = petra.pop_max
    town = petra.town_pop
    peak = max(samples, key=lambda s: s["pop"])
    cap = f" of a cap of {peak['popCap']}" if peak["popCap"] is not None else ""
    lines = [
        f"# Match {match} — {mmss(last['time'])}, {first.get('civ', '?')}, {last['phase']} phase",
        f"- Peak population {peak['pop']}{cap} (max {pop_max});"
        f" {last['workers']} workers at the end, {max(s['workers'] for s in samples)} at best.",
        f"- {petra.label}: {petra.summary()}; attacks: {petra.attack_summary()}.",
    ]
    if checkpoints := _checkpoints(samples, earlier):
        lines.append(checkpoints)
    if loss := biggest_loss(samples):
        a, b = loss
        lines.append(
            f"- Biggest loss: {a['pop'] - b['pop']} units between {mmss(a['time'])} and"
            f" {mmss(b['time'])} ({a['pop']} to {b['pop']})."
        )
    reached = next((s for s in samples if s["pop"] >= town), None)
    if samples[0]["pop"] >= town:  # a mid-match restart never saw the crossing
        lines.append(
            f"- The population was already above Petra's {town}-unit mark at"
            f" {mmss(samples[0]['time'])}."
        )
    elif reached:
        # Samples are 30 s apart: the crossing happened somewhere since the one before.
        before = samples[samples.index(reached) - 1]
        lines.append(
            f"- The population reached Petra's {town}-unit mark between"
            f" {mmss(before['time'])} and {mmss(reached['time'])}."
        )
    else:
        lines.append(
            f"- The population never reached Petra's {town}-unit mark ({peak['pop']} at best):"
            " Petra fields an army at that mark, we could not."
        )
    phases = [
        f"{s['phase']} at {mmss(s['time'])}"
        for i, s in enumerate(samples)
        if i == 0 or s["phase"] != samples[i - 1]["phase"]
    ]
    lines.append(f"- Phases: {', '.join(phases)}.")
    if stats is not None:
        lines.append("")
        lines += commands.render(stats, previous)
    return "\n".join(lines) + "\n"


def _load(line: str) -> dict | None:
    """One sample, or None for a torn or foreign line: the rest of the file is still good."""
    try:
        sample = json.loads(line)
    except ValueError:
        return None
    if not (isinstance(sample, dict) and SAMPLE_KEYS <= sample.keys()):
        return None
    # The numbers every reader does arithmetic on; popCap may be null (no cap known).
    numbers = (sample["time"], sample["pop"], sample["workers"])
    return sample if all(finite(v) for v in numbers) else None


def finite(value: object) -> bool:
    """A real number that arithmetic and formatting can take: not None, a string, NaN or inf."""
    return isinstance(value, int | float) and math.isfinite(value)


def read_samples(path: Path) -> list[dict]:
    """The readable samples of one match, by time; a missing file is an empty match."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):  # ValueError: an older match's file that is not UTF-8
        return []
    return sorted((s for line in lines if (s := _load(line)) is not None), key=lambda s: s["time"])


class Review:
    """Sample a match every 30 game s and render its review from the samples on disk."""

    def __init__(self, folder: Path, game: Path | None = None) -> None:
        self.folder = folder
        self.game = game  # where the replays live; None skips the command analysis
        self.match = None
        self._next = 0.0
        self._last: dict | None = None  # the last sample of the running match

    def add(self, snap: dict) -> None:
        match = int(snap["match"])  # it names files: only a number may
        if match != self.match:
            self.finish()  # the previous match ended
            self._recover(match)  # and a match whose advisor was killed before its review
            self.match = match
            # A restart mid-match keeps the 30 s grid: no sample repeats or goes backwards.
            self._last = next(reversed(read_samples(self._path("jsonl"))), None)
            self._next = _grid_after(self._last["time"]) if self._last else 0.0
        phase = snap.get("phase") or "village"
        last = self._last
        if snap["time"] >= self._next:
            # The fixed grid: a late snapshot does not push every later sample back.
            self._next = _grid_after(snap["time"])
        elif last and (phase == last["phase"] or snap["time"] <= last["time"]):
            # Only a phase change is sampled off the grid, so the review dates it to the snapshot,
            # not to the grid point after it. Never behind the last sample: a loaded save went
            # back in time.
            return
        self._last = {
            "time": snap["time"],
            "pop": snap.get("pop", 0),
            "popCap": snap.get("popCap"),
            "workers": pace.workers(snap),
            "phase": phase,
            "civ": snap.get("civ", "?"),
            "popMax": pace.pop_max(snap),
            "enemies": snap.get("enemies"),  # the bots: Petra's pace depends on them
        }
        self._append(self._last)

    def _path(self, suffix: str) -> Path:
        return self.folder / f"{self.match}.{suffix}"

    def _earlier(self, match: int) -> list[list[dict]]:
        """The previous matches' samples, newest first, for the opening checkpoints."""
        paths = commands.previous(self.folder, "jsonl", match)
        return [rows for path in paths if (rows := read_samples(path))]

    def _append(self, sample: dict) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self._path("jsonl")
            # A crash can leave a torn last line: start a new one so it does not eat this sample.
            torn = path.exists() and path.stat().st_size and not path.read_bytes().endswith(b"\n")
            with path.open("a", encoding="utf-8") as f:
                f.write(("\n" if torn else "") + json.dumps(sample) + "\n")
        except OSError as e:  # a full disk must not end the match loop
            log.warning("could not sample the match: %s", e)

    def _recover(self, running: int) -> None:
        """Render a match whose advisor was killed before it could write its review, or after a
        provisional one (a pause writes it): any whose samples are newer than the review.
        The match that is running now is not an orphan: its own finish will write it."""
        if not self.folder.is_dir():
            return
        for path in sorted(self.folder.glob("*.jsonl")):
            md = path.with_suffix(".md")
            stale = not md.exists() or path.stat().st_mtime_ns > md.stat().st_mtime_ns
            if path.stem.isdigit() and int(path.stem) != running and stale:
                self.match = int(path.stem)
                self.finish()
        self.match = None

    def finish(self) -> Path | None:
        """Render the current match's review; None while it has no samples.

        Reads `self.match` once: a pause renders on a worker while `add` may move on to the
        next match, and that render must still describe the match it started with."""
        match = self.match
        if match is None:
            return None
        samples = read_samples(self.folder / f"{match}.jsonl")
        if not samples:
            return None
        path = self.folder / f"{match}.md"
        stats = commands.stats_for(self.game, self.folder, match)
        previous = commands.history(self.folder, match) if stats else ()
        try:
            text = render(match, samples, stats, previous, self._earlier(match))
            path.write_text(text, encoding="utf-8")
        except OSError as e:  # the samples stay on disk, so the next finish retries
            log.warning("could not write the review %s: %s", path, e)
            return None
        log.info("review written: %s", path)
        return path


def folder(config_file: Path) -> Path:
    """Where reviews live: beside the config file, like advisor.jsonl."""
    return config_file.parent / "reviews"


def last(path: Path) -> Path | None:
    """The newest review, or None before the first match ends. Match ids are ms timestamps."""
    files = sorted(p for p in path.glob("*.md") if p.stem.isdigit()) if path.is_dir() else []
    return files[-1] if files else None
