"""zeroaid command line."""

import argparse
import json
import logging
import shutil
import time
from importlib.resources import as_file, files
from pathlib import Path

from pydantic import ValidationError

from zeroaid.bridge import Bridge
from zeroaid.config import config_path, exchange_dir, game_dir, load

log = logging.getLogger("zeroaid")
ENABLE_HINT = "In 0 A.D.: Settings → Mod Selection → zeroaid → Enable → Save and Restart."


def install_mod(game: Path) -> Path:
    """Copy the packaged mod into the 0 A.D. mods folder."""
    target = game / "mods" / "zeroaid"
    with as_file(files("zeroaid") / "mod" / "zeroaid") as source:
        shutil.copytree(source, target, dirs_exist_ok=True)
    return target


def record(bridge: Bridge, out: Path) -> None:
    """Append every new snapshot to a JSONL file until interrupted."""
    out.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with out.open("a", encoding="utf-8") as f:
        while True:
            if snap := bridge.poll():
                count += 1
                f.write(json.dumps(snap) + "\n")
                f.flush()
                print(f"[{count}] seq={snap.get('seq')} time={snap.get('time')}", flush=True)
            time.sleep(0.5)


def _game_folder(path: Path) -> Path:
    return (load(path).game_dir if path.exists() else None) or game_dir()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="zeroaid", description="LLM advisor for 0 A.D.")
    parser.add_argument("--config", type=Path, help=f"config file (default: {config_path()})")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install-mod", help="copy the zeroaid mod into the 0 A.D. mods folder")
    rec = sub.add_parser("record", help="append every snapshot to a JSONL file")
    rec.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    path = args.config or config_path()
    try:
        if args.command == "install-mod":
            print(f"Installed to {install_mod(_game_folder(path))}. {ENABLE_HINT}")
            return 0
        if args.command == "record":
            record(Bridge(exchange_dir(_game_folder(path))), args.out)
        return 0
    except KeyboardInterrupt:
        return 0
    except ValidationError as e:
        print(f"Invalid config {path}:\n{e}")
        return 2
