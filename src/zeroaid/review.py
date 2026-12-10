"""Post-match review: one match's pace, written where the chat cannot reach it.

The mod's chat is gone once the match ends, so the review lands in a file and
`zeroaid review` prints the newest one. The samples go to a JSONL beside it, because the
service exits after 60 s without a snapshot: a pause longer than that restarts the advisor
mid-match, and the review must still cover the whole match.
"""

import json
import logging
from collections.abc import Sequence
from pathlib import Path

from zeroaid import commands, pace
from zeroaid.digest import mmss

log = logging.getLogger(__name__)

SAMPLE_EVERY = 30.0  # game seconds between samples
SAMPLE_KEYS = frozenset({"time", "pop", "popCap", "workers", "phase"})
# The classes the mod emits for units that gather: the game's own g_WorkerTypes, plus the
# citizen soldiers. Two approximations: "Cavalry" comes before "Champion" and "Hero" in the
# mod's class list, so champion cavalry counts as workers; and every ship is keyed "Ship", so
# fishing boats cannot be told from warships and stay out of the count.
WORKER_CLASSES = ("FemaleCitizen", "Civilian", "Worker", "Trader", "Infantry", "Cavalry")


def workers(snap: dict) -> int:
    units = snap.get("own", {}).get("units", {})
    return sum(n for cls, n in units.items() if cls in WORKER_CLASSES)


def render(
    match,
    samples: Sequence[dict],
    stats: commands.Stats | None = None,
    previous: Sequence[commands.Stats] = (),
) -> str:
    first, last = samples[0], samples[-1]
    pop_max = pace.pop_max(first)
    town = pace.town_phase_pop(pop_max)
    peak = max(samples, key=lambda s: s["pop"])
    cap = f" of a cap of {peak['popCap']}" if peak["popCap"] is not None else ""
    lines = [
        f"# Match {match} — {mmss(last['time'])}, {first.get('civ', '?')}, {last['phase']} phase",
        f"- Peak population {peak['pop']}{cap} (max {pop_max});"
        f" {last['workers']} workers at the end, {max(s['workers'] for s in samples)} at best.",
        f"- Petra's pace: {pace.summary(pop_max)}.",
    ]
    reached = next((s for s in samples if s["pop"] >= town), None)
    if samples[0]["pop"] >= town:  # a mid-match restart never saw the crossing
        lines.append(
            f"- The population was already above Petra's {town}-unit mark at"
            f" {mmss(samples[0]['time'])}."
        )
    elif reached:
        lines.append(
            f"- The population reached Petra's {town}-unit mark at {mmss(reached['time'])}."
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
    return sample if isinstance(sample, dict) and SAMPLE_KEYS <= sample.keys() else None


class Review:
    """Sample a match every 30 game s and render its review from the samples on disk."""

    def __init__(self, folder: Path, game: Path | None = None) -> None:
        self.folder = folder
        self.game = game  # where the replays live; None skips the command analysis
        self.match = None
        self._next = 0.0

    def add(self, snap: dict) -> None:
        if snap.get("match") != self.match:
            self.finish()  # the previous match ended
            self._recover()  # and a match whose advisor was killed before its review
            self.match = snap.get("match")
            # A restart mid-match keeps the 30 s grid: no sample repeats or goes backwards.
            self._next = (self._last_time() or -SAMPLE_EVERY) + SAMPLE_EVERY
        if snap["time"] >= self._next:
            self._next = snap["time"] + SAMPLE_EVERY
            self._append(
                {
                    "time": snap["time"],
                    "pop": snap.get("pop", 0),
                    "popCap": snap.get("popCap"),
                    "workers": workers(snap),
                    "phase": snap.get("phase") or "village",
                    "civ": snap.get("civ", "?"),
                    "popMax": pace.pop_max(snap),
                }
            )

    def _path(self, suffix: str) -> Path:
        return self.folder / f"{self.match}.{suffix}"

    def _lines(self) -> list[str]:
        try:
            return self._path("jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            return []

    def _last_time(self) -> float | None:
        times = [s["time"] for line in self._lines() if (s := _load(line)) is not None]
        return max(times) if times else None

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

    def _recover(self) -> None:
        """Render a match whose advisor was killed before it could write its review."""
        if not self.folder.is_dir():
            return
        for path in sorted(self.folder.glob("*.jsonl")):
            if path.stem.isdigit() and not path.with_suffix(".md").exists():
                self.match = int(path.stem)
                self.finish()
        self.match = None

    def finish(self) -> Path | None:
        """Render the current match's review; None while it has no samples."""
        if self.match is None:
            return None
        samples = sorted(
            (s for line in self._lines() if (s := _load(line)) is not None),
            key=lambda s: s["time"],
        )
        if not samples:
            return None
        path = self._path("md")
        stats = commands.stats_for(self.game, self.folder, self.match)
        previous = commands.history(self.folder, self.match) if stats else ()
        try:
            path.write_text(render(self.match, samples, stats, previous), encoding="utf-8")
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
