"""Realistic hub data on disk: the files the advisor writes, for the hub's tests.

Match i (0 is the oldest) starts FIRST_ID + i days after the first one and lasts 20 minutes on
the 30 s grid. Its population is 20 + 10 i + t / 10, so it has 50 + 10 i at 5:00 and 80 + 10 i at
10:00; the town phase starts at 480 + 60 i s; a raid costs 19 units between 15:00 and 16:00.
"""

import json
from dataclasses import asdict
from pathlib import Path

from zeroaid.commands import Stats

FIRST_ID = 1_700_000_000_000  # ms
DAY_MS = 86_400_000
END = 1200  # game seconds
ENEMIES = [{"player": 2, "ai": "petra", "difficulty": 3, "behavior": "balanced"}]


def pop(i: int, t: int) -> int:
    """The match's population: steady growth, then a raid at 15:30 and 16:00, then recovery."""
    return 20 + 10 * i + t // 10 - {930: 10, 960: 25}.get(t, 0)


def samples(i: int, enemies: bool = True) -> list[dict]:
    return [
        {
            "time": float(t),
            "pop": pop(i, t),
            "popCap": pop(i, t) + 20,
            "workers": pop(i, t) // 2,
            "phase": "town" if t >= 480 + 60 * i else "village",
            "civ": ("athen", "mace")[i % 2],
            "popMax": 300,
            "enemies": ENEMIES if enemies else None,
        }
        for t in range(0, END + 1, 30)
    ]


def stats(i: int) -> Stats:
    return Stats(
        minutes=20.0,
        commands=200 + 20 * i,
        queued=40,
        chains=(2, 3),
        by_type={"gather": 100, "train": 10} | ({"resign": 1} if i == 1 else {}),
        trains=10,
        batched=4,
        army=5,
        attacks=2,
        rallypoints=1,
        longest_gather_gap=90.0 + 10 * i,
        rearm=20.0,
    )


def advice(match: int) -> list[dict]:
    """Six records: a brief, three tips (one without a tip), an answer and a tip a minute after
    the end, as the advisor runs on after the match."""

    def record(game_time: float, kind: str, **fields) -> dict:
        return {"at": match / 1000 + game_time, "game_time": game_time, "kind": kind} | fields

    plan = "boom | by 10:00 | houses; barracks"
    return [
        record(5, "brief", latency_s=1.5, text="Athens: hoplites.", tokens_in=500, tokens_out=50),
        record(120, "tip", latency_s=2.0, text="Build houses.", none=False, plan=plan)
        | {"tokens_in": 1000, "tokens_out": 100},
        record(300, "tip", latency_s=2.0, text=None, none=True, plan=plan),
        record(400, "answer", latency_s=1.0, question="What now?", text="Train women."),
        record(600, "tip", latency_s=3.0, text="More wood.", none=False, plan="town | by 12:00"),
        record(END + 60, "tip", latency_s=2.0, text=None, none=True, plan="town | by 12:00"),
    ]


def write_history(
    folder: Path, *, matches: int = 3, advisor_log: bool = True, enemies: bool = True
) -> list[int]:
    """Write the matches into `folder` (the reviews folder) and the advisor log beside it, one
    record dated before the first match included. Returns the match ids, oldest first."""
    folder.mkdir(parents=True, exist_ok=True)
    ids = [FIRST_ID + i * DAY_MS for i in range(matches)]
    records = [{"at": FIRST_ID / 1000 - 3600, "game_time": 0.0, "kind": "tip", "text": "old"}]
    for i, match in enumerate(ids):
        rows = samples(i, enemies)
        (folder / f"{match}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        (folder / f"{match}.md").write_text(
            f"# Match {match} — 20:00, athen, town phase\n\nSlow wood.\n"
        )
        (folder / f"{match}.commands.json").write_text(json.dumps(asdict(stats(i))))
        records += advice(match)
    if advisor_log:
        (folder.parent / "advisor.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    return ids
