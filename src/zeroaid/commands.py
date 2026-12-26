"""Command-chain analysis from a replay's commands.txt.

The mod cannot see order queues: the GUI exposes `hasWorkOrders` and `isIdle`, never the queue
itself, and there is no `GetOrderData` call. Every replay does save the full command stream as
plain text, with the `queued` flag that marks a stacked order, so the post-match review reads
that instead.

The file is one `cmd <player> {json}` per command, between `turn N 200` markers: turn × 200 ms
is the game time. Only the human's commands are recorded; the AI issues its own in-simulation.
"""

import json
import logging
import statistics
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from zeroaid.digest import mmss

log = logging.getLogger(__name__)

TURN_MS = 200.0  # commands.txt: "turn N 200"
TOLERANCE = 120.0  # seconds between the mod's match id and the replay's own timestamp
ARMY = (
    "walk",
    "walk-custom",
    "attack",
    "attack-walk",
    "attack-walk-custom",
    "patrol",
    "guard",
    "formation",
)
# Orders that put villagers back on the economy: the gather button, a click near a resource,
# the idle-worker "back to work" button, and dropping a load off (they carry on gathering).
WORK = ("gather", "gather-near-position", "back-to-work", "returnresource")
HISTORY = 10  # matches the trend compares against


@dataclass(frozen=True)
class Command:
    turn: int
    type: str
    entities: frozenset[int]
    queued: bool
    count: int

    @property
    def time(self) -> float:
        return self.turn * TURN_MS / 1000


@dataclass(frozen=True)
class Stats:
    """One match's command discipline. Flat, so it round-trips through JSON."""

    minutes: float
    commands: int
    queued: int
    chains: tuple[int, ...]
    by_type: dict[str, int]
    trains: int
    batched: int
    army: int
    attacks: int
    rallypoints: int
    longest_gather_gap: float
    rearm: float | None  # median seconds from an army command to the next gather order

    @property
    def per_minute(self) -> float:
        return self.commands / self.minutes if self.minutes else 0.0

    @property
    def stacked(self) -> float:
        return self.queued / self.commands if self.commands else 0.0


def _start(path: Path) -> dict:
    """The `start {...}` header: the match settings, including the replay's own timestamp."""
    try:
        with path.open(encoding="utf-8") as f:
            line = f.readline()
    except OSError:
        return {}
    if not line.startswith("start "):
        return {}
    try:
        start = json.loads(line[len("start ") :])
    except ValueError:
        return {}
    return start if isinstance(start, dict) else {}


def human(start: dict) -> int:
    """The player index that is not an AI. commands.txt records only human commands."""
    try:
        for index, player in enumerate(start["settings"]["PlayerData"], start=1):
            if not player.get("AI"):
                return index
    except (AttributeError, TypeError, KeyError):  # a replay header of another shape
        pass
    return 1


def replay(game: Path, match: int) -> Path | None:
    """The replay whose start timestamp is closest to the mod's match id (milliseconds)."""
    root = game / "replays"
    if not root.is_dir():
        return None
    want, best, closest = match / 1000, None, TOLERANCE
    for path in root.glob("*/*/commands.txt"):
        stamp = _start(path).get("timestamp")
        if not isinstance(stamp, (int, float)):
            continue
        if abs(stamp - want) < closest:
            best, closest = path, abs(stamp - want)
    return best


def parse(path: Path) -> tuple[list[Command], float]:
    """The human's commands and the match length in game seconds."""
    start = _start(path)
    who = human(start)
    turn, out = 0, []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            if line.startswith("turn "):
                turn = int(line.split()[1])
            elif line.startswith("cmd "):
                _, player, payload = line.split(" ", 2)
                if int(player) != who:
                    continue
                data = json.loads(payload)
                out.append(
                    Command(
                        turn=turn,
                        type=str(data.get("type", "?")),
                        entities=frozenset(data.get("entities") or ()),
                        queued=bool(data.get("queued")),
                        count=int(data.get("count") or 1),
                    )
                )
        except (ValueError, TypeError, AttributeError, IndexError):
            continue  # one malformed line must not cost the whole review
    return out, turn * TURN_MS / 1000


def _chains(commands: Sequence[Command]) -> tuple[int, ...]:
    """A chain is an order plus the queued orders stacked behind it on the same units."""
    found, current = [], []
    for command in commands:
        if current and command.queued and (command.entities & current[-1].entities):
            current.append(command)
            continue
        if len(current) > 1:
            found.append(len(current))
        current = [command]
    if len(current) > 1:
        found.append(len(current))
    return tuple(found)


def _longest_gap(gathers: Sequence[float], seconds: float) -> float:
    """The longest stretch with no gather order, counting before the first and after the last:
    a player who stopped gathering produced exactly that tail."""
    if not gathers:
        return seconds
    gaps = [b - a for a, b in zip(gathers, gathers[1:], strict=False)]
    return max(gathers[0], *gaps, seconds - gathers[-1])


def analyse(commands: Sequence[Command], seconds: float) -> Stats:
    """The stats for a match that lasted `seconds` of game time."""
    gathers = [c.time for c in commands if c.type in WORK]
    army = [c for c in commands if c.type in ARMY]
    rearm: list[float] = []
    for moved in army:
        back = next((g for g in gathers if g > moved.time), None)
        if back is not None:
            rearm.append(back - moved.time)
    trains = [c for c in commands if c.type == "train"]
    by_type: dict[str, int] = {}
    for command in commands:
        by_type[command.type] = by_type.get(command.type, 0) + 1
    return Stats(
        minutes=seconds / 60,
        commands=len(commands),
        queued=sum(1 for c in commands if c.queued),
        chains=_chains(commands),
        by_type=by_type,
        trains=len(trains),
        batched=sum(1 for c in trains if c.count > 1),
        army=len(army),
        attacks=sum(1 for c in army if c.type.startswith("attack")),
        rallypoints=sum(1 for c in commands if c.type == "set-rallypoint"),
        longest_gather_gap=_longest_gap(gathers, seconds),
        rearm=statistics.median(rearm) if rearm else None,
    )


def save(folder: Path, match: int, stats: Stats) -> None:
    """Keep the numbers beside the review, so the next match can compare against them."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{match}.commands.json").write_text(json.dumps(asdict(stats)), encoding="utf-8")
    except OSError as e:  # a full disk must not cost the review
        log.warning("could not save the command stats: %s", e)


def previous(folder: Path, suffix: str, match: int | None) -> Iterator[Path]:
    """The earlier matches' `<match>.<suffix>` files, newest first, at most HISTORY of them."""
    if not folder.is_dir():
        return
    found = 0
    for path in sorted(folder.glob(f"*.{suffix}"), reverse=True):
        stem = path.name.removesuffix(f".{suffix}")
        if not stem.isdigit() or (match is not None and int(stem) >= match):
            continue  # neither the match being reviewed nor a later one is its history
        yield path
        found += 1
        if found >= HISTORY:
            break


def load(path: Path) -> Stats | None:
    """One saved `<match>.commands.json`; None when it is missing, torn or from an older shape."""
    try:
        return Stats(**json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None  # not worth failing the review over


def history(folder: Path, match: int) -> list[Stats]:
    """The previous matches' stats, newest first, for the trend line."""
    return [s for path in previous(folder, "commands.json", match) if (s := load(path))]


def stats_for(game: Path | None, folder: Path, match: int) -> Stats | None:
    """Find this match's replay, analyse it and remember the numbers. None without a replay."""
    if game is None:
        return None
    path = replay(game, match)
    if path is None:
        log.info("no replay found for match %s: no command analysis", match)
        return None
    try:
        commands, seconds = parse(path)
    except Exception as e:  # a replay is untrusted input: whatever it holds, the review goes on
        log.warning("could not read %s: %s", path, e)
        return None
    if not commands:
        return None
    stats = analyse(commands, seconds)
    save(folder, match, stats)
    return stats


def render(stats: Stats, previous: Sequence[Stats] = ()) -> list[str]:
    """The review's Command discipline section."""
    longest = max(stats.chains, default=0)
    lines = [
        "## Command discipline",
        f"- {stats.commands} commands in {stats.minutes:.1f} min"
        f" ({stats.per_minute:.1f}/min), {stats.stacked:.0%} stacked,"
        f" {len(stats.chains)} chains (longest {longest}).",
    ]
    if stats.trains:
        single = stats.trains - stats.batched
        lines.append(
            f"- Trains: {single} of {stats.trains} were one unit ({stats.batched} batched)."
        )
    lines.append(
        f"- Army commands: {stats.army}, of which {stats.attacks} attack."
        f" Rally points set: {stats.rallypoints}."
    )
    line = f"- Longest stretch without a gather order: {mmss(stats.longest_gather_gap)}."
    if stats.rearm is not None:
        line += f" After an army move, back to work in {mmss(stats.rearm)} (median)."
    lines.append(line)
    if len(previous) >= 2:
        per_minute = statistics.median(p.per_minute for p in previous)
        stacked = statistics.median(p.stacked for p in previous)
        lines.append(
            f"- Against your last {len(previous)} matches: {stats.per_minute:.1f}/min vs"
            f" {per_minute:.1f} median, {stats.stacked:.0%} stacked vs {stacked:.0%}."
        )
    return lines
