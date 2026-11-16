"""Local acceptance check: play an autostart skirmish with the zeroaid mod and verify the bridge.

Needs a real 0 A.D. install and cannot run in CI. Close other 0 A.D. instances first: they write
the same log file this script inspects.

    uv run python scripts/acceptance.py [--seconds 90] [--record tests/fixtures/skirmish.jsonl]
"""

import argparse
import json
import re
import statistics
import subprocess
import time
from itertools import pairwise
from pathlib import Path

from zeroaid.bridge import Bridge
from zeroaid.cli import install_mod
from zeroaid.config import exchange_dir, game_dir

MAC_BINARY = "/Applications/0 A.D..app/Contents/MacOS/pyrogenesis"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", default=MAC_BINARY)
    parser.add_argument("--seconds", type=float, default=90)
    parser.add_argument("--log", type=Path, default=game_dir() / "logs/interestinglog.html")
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()

    folder = exchange_dir(game_dir())
    install_mod(game_dir())
    for name in ("state.json", "advice.json"):
        (folder / name).unlink(missing_ok=True)
    if args.record:
        args.record.parent.mkdir(parents=True, exist_ok=True)
    out = args.record.open("w", encoding="utf-8") if args.record else None
    game = subprocess.Popen(
        [
            args.binary,
            "-mod=public",
            "-mod=zeroaid",
            "-conf=pauseonfocusloss:false",
            "-conf=zeroaid.debug:true",
            "-autostart=skirmishes/acropolis_bay_2p",
            "-autostart-ai=2:petra",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    bridge = Bridge(folder)
    start = time.monotonic()
    try:
        while (elapsed := time.monotonic() - start) < args.seconds and game.poll() is None:
            if snap := bridge.poll():
                if len(bridge.history) == 1:
                    bridge.post("alert", "Acceptance check [1].")  # brackets exercise escapeText
                if out:
                    out.write(json.dumps(snap) + "\n")
                hidden = snap.get("dropped", {}).get("hidden")
                print(
                    f"[{elapsed:5.1f}/{args.seconds:.0f}s] seq={snap['seq']}"
                    f" time={snap['time']:.0f} buildMs={snap['buildMs']}"
                    f" threats={len(snap['threats'])} adviceSeq={snap['adviceSeq']}"
                    f" hidden={hidden}",
                    flush=True,
                )
            time.sleep(0.5)
    finally:
        game.terminate()
        game.wait(timeout=30)
        if out:
            out.close()

    snaps = list(bridge.history)
    if not snaps:
        print("FAIL  no snapshots received")
        return 1
    log_text = re.sub(r"<[^>]+>", "", args.log.read_text(errors="replace"))
    checks = {
        "snapshots keep coming": len(snaps) >= args.seconds / 4
        and all(b["seq"] > a["seq"] for a, b in pairwise(snaps)),
        "only visible enemies exported": all(
            v == "visible" for s in snaps for t in s["threats"] for v in t.get("visibility", [])
        )
        and any(s.get("dropped", {}).get("hidden", 0) > 0 for s in snaps),
        "advice line shown": any(s["adviceSeq"] >= 1 for s in snaps),
        "no errors or zeroAiD warnings in game log": "ERROR" not in log_text
        and "zeroAiD" not in log_text,
        "option names are untranslated": any("House" in s["options"]["build"] for s in snaps),
        "median buildMs < 20": statistics.median(s["buildMs"] for s in snaps) < 20,
    }
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
