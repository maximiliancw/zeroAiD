"""Login service, enabling the mod in the game's user.cfg, and the single-instance lock."""

import contextlib
import http.client
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import IO

from zeroaid.config import config_path, config_root, where

LABEL = "io.github.maximiliancw.zeroaid"
HUB_LABEL = f"{LABEL}.hub"
HUB_PORT = 8521  # the analytics hub's default localhost port
PORT_TIMEOUT = 0.3  # seconds one connection attempt to a localhost port may take
HUB_KILL = ["taskkill", "/F", "/T", "/FI", "WINDOWTITLE eq zeroaid hub*"]  # stop the hub only
# The .cmd files are UTF-8; cmd.exe reads them in the OEM code page unless told otherwise, and a
# non-ASCII user name in the path would then not be found.
CMD_HEAD = "@echo off\r\nchcp 65001 >nul\r\n"
IDLE_EXIT = 60.0  # seconds without a snapshot after which an on-demand run exits
ENABLED = re.compile(r'^(mod\.enabledmods\s*=\s*")([^"]*)(")', re.MULTILINE)
LEAKED_TALK_KEY = re.compile(r'^hotkey\.zeroaid\.talk\s*=\s*"Quote"\n?', re.MULTILINE)


def enabled_mods(cfg_text: str) -> list[str]:
    """The mods the game's user.cfg enables; empty when the line is missing."""
    match = ENABLED.search(cfg_text)
    return match.group(2).split() if match else []


def enable_mod(cfg_text: str, on: bool = True) -> str:
    """Return user.cfg text with zeroaid added to (on) or removed from mod.enabledmods.

    Also drops the talk key that mod version 0.1.0 set in the game's user namespace: the
    game writes that namespace to user.cfg whenever options are saved, so the old default
    leaked into players' files and would override the current default from config/zeroaid.cfg.
    """
    cfg_text = LEAKED_TALK_KEY.sub("", cfg_text)
    match = ENABLED.search(cfg_text)
    if not match:
        if not on:
            return cfg_text
        sep = "" if not cfg_text or cfg_text.endswith("\n") else "\n"
        return f'{cfg_text}{sep}mod.enabledmods = "mod public zeroaid"\n'
    mods = [m for m in match.group(2).split() if m != "zeroaid"] + (["zeroaid"] if on else [])
    return cfg_text[: match.start(2)] + " ".join(mods) + cfg_text[match.end(2) :]


def update_user_cfg(path: Path, on: bool) -> None:
    """Rewrite the game's user.cfg; the first change keeps a backup next to it."""
    path = path.resolve()  # a symlinked user.cfg stays one: the replace below hits its target
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    backup = path.with_name("user.cfg.zeroaid-backup")
    if path.exists() and not backup.exists():
        shutil.copy2(path, backup)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("user.cfg.zeroaid-tmp")
    tmp.write_text(enable_mod(text, on), encoding="utf-8")
    os.replace(tmp, path)  # never leaves a truncated user.cfg behind


def game_running() -> bool:
    if sys.platform == "win32":
        tasks = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq pyrogenesis.exe"], capture_output=True, text=True
        )
        return "pyrogenesis" in tasks.stdout.lower()
    return subprocess.run(["pgrep", "-x", "pyrogenesis"], capture_output=True).returncode == 0


def kill_advisor() -> list[str]:
    """Windows: stop the advisor, but not this process or its parent: `zeroaid uninstall` itself
    runs as zeroaid.exe (the tool shim parents Python), and /T would take it down mid-removal."""
    skip = [x for pid in (os.getpid(), os.getppid()) for x in ("/FI", f"PID ne {pid}")]
    return ["taskkill", "/F", "/T", "/IM", "zeroaid.exe", *skip]


def acquire_lock() -> IO[str] | None:
    """Hold a per-user lock file as the single-instance lock; None if another zeroaid holds it.
    The OS drops the lock when the process dies or the returned file is closed."""
    path = config_path().parent / "zeroaid.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    f = path.open("a+")
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def uv_cache_dir() -> Path | None:
    """uv's cache folder, where uvx keeps its throwaway environments; None without uv."""
    uv = shutil.which("uv")
    try:
        out = subprocess.run([uv, "cache", "dir"], capture_output=True, text=True) if uv else None
    except OSError:
        return None
    return Path(out.stdout.strip()) if out and out.returncode == 0 else None


def persistent_exe() -> Path | None:
    """The installed zeroaid command, or None if missing or inside an ephemeral uvx cache."""
    found = shutil.which("zeroaid")
    if found is None or "archive-v" in found:
        return None
    cache = uv_cache_dir()
    if cache and Path(found).resolve().is_relative_to(cache.resolve()):
        return None
    return Path(found)


LOG_CAP = 10_000_000  # bytes a log may reach before it moves aside


def rotate(path: Path) -> None:
    """Move a log past `LOG_CAP` to `<name>.1` (one backup); a missing or busy one is left alone."""
    with contextlib.suppress(OSError):  # no log yet, or two writers rotated at the same moment
        if path.stat().st_size > LOG_CAP:
            path.replace(path.with_name(path.name + ".1"))


def log_file(
    platform: str | None = None, home: Path | None = None, name: str = "zeroaid"
) -> Path | None:
    """The service log on macOS; Linux uses journald, Windows the minimised console window."""
    platform, _, home = where(platform, None, home)
    return home / f"Library/Logs/{name}.log" if platform == "darwin" else None


def _launcher(exe: Path, home: Path) -> tuple[Path, str]:
    """The macOS launcher both agents run. macOS shows background items under the program's file
    name ("job.sh" in the feasibility test), so it is named zeroAiD."""
    script = f'#!/bin/sh\nexec {shlex.quote(str(exe))} "$@"\n'
    return home / "Library/Application Support/zeroaid/zeroAiD", script


def _unit_word(path: Path) -> str:
    """One quoted ExecStart word: systemd expands % specifiers and $ variables even in quotes."""
    text = str(path).replace("\\", "\\\\").replace('"', '\\"')
    return '"' + text.replace("%", "%%").replace("$", "$$") + '"'


def _startup(platform: str, env: Mapping[str, str], home: Path) -> Path:
    """The Windows startup folder: what is in it runs at login."""
    return config_root(platform, env, home) / "Microsoft/Windows/Start Menu/Programs/Startup"


def service_files(
    exe: Path,
    watch: Path,
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> list[tuple[Path, str]]:
    """The service definition files and their content; the first one is the main file.

    macOS and Linux start `zeroaid run --exit-when-idle` when `watch` (state.json) is written,
    i.e. when a match begins. Windows has no such trigger, so it starts at login and idles.
    """
    platform, env, home = where(platform, env, home)
    if platform == "darwin":
        launcher, script = _launcher(exe, home)
        log = str(log_file(platform, home))
        plist = {
            "Label": LABEL,
            "ProgramArguments": [str(launcher), "run", "--exit-when-idle"],
            "WatchPaths": [str(watch)],
            "StandardOutPath": log,
            "StandardErrorPath": log,
        }
        return [
            (home / f"Library/LaunchAgents/{LABEL}.plist", plistlib.dumps(plist).decode()),
            (launcher, script),
        ]
    if platform == "win32":
        startup = _startup(platform, env, home)
        return [(startup / "zeroAiD.cmd", f'{CMD_HEAD}start "zeroaid" /min "{exe}" run\r\n')]
    units = config_root(platform, env, home) / "systemd/user"
    path_unit = (
        "[Unit]\nDescription=Start zeroAiD when a 0 A.D. match begins\n\n"
        f"[Path]\nPathModified={str(watch).replace('%', '%%')}\n\n"
        "[Install]\nWantedBy=default.target\n"
    )
    service_unit = (
        "[Unit]\nDescription=zeroAiD advisor for 0 A.D.\n\n"
        f"[Service]\nExecStart={_unit_word(exe)} run --exit-when-idle\n"
    )
    return [(units / "zeroaid.path", path_unit), (units / "zeroaid.service", service_unit)]


def hub_service_files(
    exe: Path,
    port: int,
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> list[tuple[Path, str]]:
    """The hub's service files; the first is the main file. It starts at login and stays up."""
    platform, env, home = where(platform, env, home)
    args = ["hub", "--headless", "--port", str(port)]
    if platform == "darwin":
        launcher, script = _launcher(exe, home)
        log = str(log_file(platform, home, "zeroaid-hub"))
        plist = {
            "Label": HUB_LABEL,
            "ProgramArguments": [str(launcher), *args],
            "RunAtLoad": True,
            # Relaunch a crash, not a clean exit: a hub started by hand holds the port, and the
            # service then exits 0 instead of being relaunched every ten seconds.
            "KeepAlive": {"SuccessfulExit": False},
            "StandardOutPath": log,
            "StandardErrorPath": log,
        }
        return [
            (home / f"Library/LaunchAgents/{HUB_LABEL}.plist", plistlib.dumps(plist).decode()),
            (launcher, script),
        ]
    if platform == "win32":
        startup = _startup(platform, env, home)
        cmd = f'{CMD_HEAD}start "zeroaid hub" /min "{exe}" {" ".join(args)}\r\n'
        return [(startup / "zeroAiD Hub.cmd", cmd)]
    unit = (
        "[Unit]\nDescription=zeroAiD analytics hub\n\n"
        f"[Service]\nExecStart={_unit_word(exe)} {' '.join(args)}\nRestart=on-failure\n\n"
        "[Install]\nWantedBy=default.target\n"
    )
    return [(config_root(platform, env, home) / "systemd/user/zeroaid-hub.service", unit)]


def _commands(path: Path, start: bool, enable: str, kill: list[str]) -> list[list[str]]:
    """Commands to (re)load or remove the service whose main file is `path`.

    `enable` is the systemd unit that is switched on: the path unit of the advisor, the hub's
    own service. Its name is the service's. `kill` stops the running process on Windows.
    """
    if sys.platform == "darwin":
        domain = f"gui/{os.getuid()}"
        stop = ["launchctl", "bootout", domain, str(path)]
        return [stop, ["launchctl", "bootstrap", domain, str(path)]] if start else [stop]
    if sys.platform == "win32":
        # Unverified: assumes the uv tool shim zeroaid.exe parents the Python process, and
        # that the hub is found by its console window title (it must not kill the advisor).
        return [["cmd", "/c", str(path)]] if start else [kill]
    stop = ["systemctl", "--user", "stop", f"{Path(enable).stem}.service"]
    if start:
        return [
            ["systemctl", "--user", "daemon-reload"],
            stop,
            ["systemctl", "--user", "enable", "--now", enable],
        ]
    return [["systemctl", "--user", "disable", "--now", enable], stop]


def _write_and_load(
    files: list[tuple[Path, str]], enable: str, kill: list[str]
) -> tuple[Path, bool]:
    """Write the service files and (re)load them. Returns the main file and whether it loaded."""
    for path, content in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="")
        if content.startswith("#!"):
            path.chmod(0o755)  # the macOS launcher must be executable
    main_file = files[0][0]
    *prepare, start = _commands(main_file, True, enable, kill)
    for cmd in prepare:
        subprocess.run(cmd, capture_output=True)  # e.g. bootout of a not-loaded agent: harmless
    for _ in range(3):  # launchd may still be tearing down the old definition
        if subprocess.run(start, capture_output=True).returncode == 0:
            return main_file, True
        time.sleep(1)
    return main_file, False


def install_service(exe: Path, watch: Path) -> tuple[Path, bool]:
    """Install the advisor service. Returns the main file and whether it loaded."""
    return _write_and_load(service_files(exe, watch), "zeroaid.path", kill_advisor())


def install_hub_service(exe: Path, port: int) -> tuple[Path, bool]:
    """Install the hub service. Returns the main file and whether it loaded."""
    return _write_and_load(hub_service_files(exe, port), "zeroaid-hub.service", HUB_KILL)


def _remove(files: list[Path], enable: str, kill: list[str]) -> list[Path]:
    for cmd in _commands(files[0], False, enable, kill):
        subprocess.run(cmd, capture_output=True)
    for path in files:
        path.unlink(missing_ok=True)
    if sys.platform.startswith("linux"):
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
    return files


def uninstall_service() -> list[Path]:
    files = [path for path, _ in service_files(Path("zeroaid"), Path("state.json"))]
    return _remove(files, "zeroaid.path", kill_advisor())


def service_file() -> Path:
    """The advisor's main service file."""
    return service_files(Path("zeroaid"), Path("state.json"))[0][0]


def hub_service_file() -> Path:
    """The hub's main service file."""
    return hub_service_files(Path("zeroaid"), HUB_PORT)[0][0]


def uninstall_hub_service() -> list[Path]:
    # Only the main file: the macOS launcher is shared with the advisor.
    return _remove([hub_service_file()], "zeroaid-hub.service", HUB_KILL)


def hub_alive(port: int, timeout: float = PORT_TIMEOUT) -> bool:
    """Whether a Streamlit hub answers on this localhost port: its health probe, not just a
    listener, so another program on the port is not taken for a running hub. Connects directly:
    urllib would send a loopback request through an HTTP_PROXY that does not exempt it."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", "/_stcore/health")
        reply = conn.getresponse()
        return reply.status == 200 and reply.read(16).strip() == b"ok"
    except (OSError, ValueError, OverflowError, http.client.HTTPException):
        return False  # refused, timed out, not HTTP at all, or no valid port
    finally:
        conn.close()
