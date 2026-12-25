"""zeroaid command line."""

import argparse
import json
import logging
import math
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from importlib.resources import as_file, files
from importlib.util import find_spec
from pathlib import Path

from openai import APIConnectionError, APITimeoutError
from pydantic import ValidationError

from zeroaid import digest, review, service
from zeroaid.advisor import SENTENCE_END, Advisor
from zeroaid.alerts import Alerts
from zeroaid.bridge import Bridge
from zeroaid.config import (
    Config,
    config_path,
    exchange_dir,
    game_config_file,
    game_dir,
    load,
)
from zeroaid.voice import RATE, SpeechQueue, Voice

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


UNAVAILABLE = "The advisor is unavailable, Your Highness. Alerts continue."
CANNOT_ANSWER = "I cannot answer right now, Your Highness."
MAX_TALK = 15.0  # seconds; ends a recording whose key release was lost
STATUS = {
    "waiting": "Waiting for a 0 A.D. match with the zeroaid mod enabled.",
    "ok": "Connected to the match.",
    "stale": "No game updates for 10 s: the game is paused, in a menu, or closed.",
}


BRIEF_MAX_AGE = 60.0  # seconds of game time
TIP_AFTER_ALERT = 30.0  # game seconds of quiet after an alert before a tip is worth asking for
HUB_START_TIMEOUT = 30.0  # seconds the hub gets to accept connections
HUB_MISSING = 'The hub needs Streamlit, which is an optional extra: uv tool install "zeroaid[hub]"'


class Runner:
    """Glue: snapshots in, alerts and LLM advice out to chat and speech."""

    def __init__(
        self,
        cfg: Config,
        advisor=None,
        bridge: Bridge | None = None,
        reviews_dir: Path | None = None,
    ) -> None:
        self.cfg = cfg
        self.bridge = bridge or Bridge(cfg.exchange_dir())
        reviews_dir = reviews_dir or review.folder(config_path())
        log_path = reviews_dir.parent / "advisor.jsonl"  # beside the config, as the hub reads
        self.review = review.Review(reviews_dir, cfg.game_dir or game_dir())
        self.advisor = advisor or Advisor(
            cfg.llm, cfg.llm_timeout, log_path, tip_timeout=cfg.tip_timeout, mode=cfg.mode
        )
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.speech: SpeechQueue | None = None
        self.voice: Voice | None = None
        self.talk_started: float | None = None
        self.match = None
        self.alerts = Alerts(cfg.alerts)
        self.recent: deque[str] = deque(maxlen=12)  # what the tip prompt must not repeat
        self.next_tip = 0.0
        self.last_alert_time = -math.inf
        self.tip_sig: tuple | None = None
        self._failing = False
        self._last_error = -math.inf

    def say(self, kind: str, text: str, chat: bool = True, speak: bool = True) -> None:
        # One sentence per chat line: three sentences in one block go unread mid-fight.
        show = (
            (lambda: self.bridge.post(kind, "\n".join(SENTENCE_END.split(text)))) if chat else None
        )
        if speak and self.speech:
            self.speech.put(kind, text, show)  # chat follows the speech, not the request
        elif show:
            show()
        log.info("%s: %s", kind, text)

    def on_snapshot(self, snap: dict) -> None:
        try:
            self.review.add(snap)
        except Exception as e:  # a review that cannot sample must not silence alerts and tips
            self._warn("review sampling failed: %s", e)
        if snap.get("match") != self.match:
            self.match = snap.get("match")
            self.alerts = Alerts(self.cfg.alerts)
            self.recent.clear()
            self.advisor.reset()
            self.next_tip = snap["time"] + self.cfg.tip_seconds
            self.last_alert_time = -math.inf
            self.tip_sig = None
            if self.speech:
                self.speech.clear()
            log.info("new match: player %s, %s", snap.get("player"), snap.get("civ"))
            # A match already under way means an advisor restart: don't replay the brief.
            if self.cfg.civ_brief and snap.get("civBonuses") and snap["time"] < BRIEF_MAX_AGE:
                self.pool.submit(
                    self.brief,
                    snap["civ"],
                    snap["civBonuses"],
                    snap.get("civTechs") or [],
                    snap["time"],
                )
        for alert in self.alerts.evaluate(self.bridge.history):
            self.recent.append(alert.text)
            self.last_alert_time = snap["time"]
            self.say("alert", alert.text)
        if snap["time"] >= self.next_tip:
            if snap["time"] - self.last_alert_time < TIP_AFTER_ALERT:
                return  # an alert just spoke: a tip now would only repeat it
            self.next_tip = snap["time"] + self.cfg.tip_seconds
            if (sig := digest.signature(snap)) != self.tip_sig:
                self.tip_sig = sig
                report = digest.render(
                    self.bridge.history, list(self.recent), self.bridge.history[-1].get("hotkeys")
                )
                self.pool.submit(self.tip, report, snap["time"])

    def tip(self, report: str, game_time: float) -> None:
        if text := self._guard(self.advisor.tip, report, game_time):
            self.say("tip", text)

    def brief(self, civ: str, bonuses: list[dict], techs: list[dict], game_time: float) -> None:
        if text := self._guard(self.advisor.brief, civ, bonuses, techs, game_time):
            self.say("answer", text)  # answer priority: an alert must not cut the brief off

    def ask(self, question: str) -> None:
        # Runs in a worker: copy the history once, the main thread keeps appending to it.
        history = list(self.bridge.history)
        if not history:
            self.say("answer", "I cannot see the game yet, Your Highness.", chat=False)
            return
        was_failing = self._failing
        spoken = False

        def answer() -> bool:
            nonlocal spoken
            if spoken:  # a retry after a mid-stream drop would say the opening twice
                return True
            report = digest.render(history, list(self.recent), history[-1].get("hotkeys"))
            for sentence in self.advisor.answer(question, report, history[-1]["time"]):
                self.say("answer", sentence)
                spoken = True
            return spoken

        # False: the model said nothing visible. None: the call failed (announced once).
        done = self._guard(answer, announce_failure=True, retries=1)
        if done is False or (done is None and was_failing):
            self.say("answer", CANNOT_ANSWER, chat=False)

    def _warn(self, msg: str, *args) -> None:
        """Log a recurring failure at most once a minute: the loop runs every half second."""
        if time.monotonic() - self._last_error >= 60:
            log.warning(msg, *args)
            self._last_error = time.monotonic()

    def _guard(self, fn, *args, announce_failure: bool = False, retries: int = 0):
        """Run an LLM call; on failure warn at most once a minute.

        Only a question the player asked is answered with UNAVAILABLE: a tip that fails is
        dropped silently, since nobody asked for it and the next one comes in a few minutes.
        A timeout or connection error is retried while `retries` allows: the endpoint is fine,
        the network hiccuped. Only `ask` spends a retry, so a tip never waits twice.
        """
        try:
            result = fn(*args)
        except Exception as e:  # an endpoint failure must leave alerts running
            if retries > 0 and isinstance(e, (APITimeoutError, APIConnectionError)):
                return self._guard(
                    fn, *args, announce_failure=announce_failure, retries=retries - 1
                )
            self._warn("advisor call failed: %s", e)
            if announce_failure and not self._failing:
                self._failing = True
                self.say("answer", UNAVAILABLE)
            return None
        self._failing = False
        return result

    def on_talk(self, down: bool | None, now: float) -> None:
        """Follow the in-game talk key: record while it is held, at most MAX_TALK seconds."""
        if not self.voice:
            return
        if down and self.talk_started is None:
            self.talk_started = now
            self.voice.start_recording()
        elif self.talk_started is not None and (
            down is False or now - self.talk_started > MAX_TALK
        ):
            self.talk_started = None
            self.voice.stop_recording()

    def loop(self, idle_exit: float | None = None) -> None:
        """Poll until interrupted, or until idle_exit seconds pass without a state.json write."""
        status, next_poll = None, 0.0
        started = time.monotonic()
        while True:
            now = time.monotonic()
            if now >= next_poll:
                next_poll = now + 0.5
                if snap := self.bridge.poll():
                    try:
                        self.on_snapshot(snap)
                    except Exception as e:  # one bad snapshot must not end the match
                        self._warn("snapshot %s failed: %s", snap.get("seq"), e)
                if (state := self.bridge.status()) != status:
                    status = state
                    if state == "stale":
                        self.review.finish()  # the match ended: the chat is gone, the file stays
                    print(STATUS[state], flush=True)
                alive = max(started, self.bridge.last_write)
                if idle_exit is not None and now - alive > idle_exit:
                    print("No match running: exiting until the next one starts.", flush=True)
                    return
            if self.voice:  # skip polling talk.json 20x a second when voice is off
                self.on_talk(self.bridge.talk(), now)
            time.sleep(0.05)


def run(cfg: Config, exit_when_idle: bool = False, reviews_dir: Path | None = None) -> int:
    lock = service.acquire_lock()
    if lock is None:
        print("zeroaid is already running (see: zeroaid status).", flush=True)
        return 1
    runner = Runner(cfg, reviews_dir=reviews_dir)
    if cfg.voice:
        assert cfg.stt and cfg.tts  # guaranteed by Config validation
        runner.speech = SpeechQueue()
        ask = lambda question: runner.pool.submit(runner.ask, question)  # noqa: E731
        runner.voice = Voice(cfg.stt, cfg.tts, cfg.audio_timeout, runner.speech, ask)
        runner.voice.start()
        print("In a match, hold the talk key (right of L; Ä on German keyboards).", flush=True)
    try:
        runner.loop(service.IDLE_EXIT if exit_when_idle else None)
    finally:
        runner.review.finish()  # a match still running when the advisor exits keeps its review
    runner.pool.shutdown(wait=True)  # lets a running answer finish
    return 0


def _probe(fn) -> tuple[bool, str]:
    try:
        return True, str(fn())[:80]
    except Exception as e:  # report every failure as a FAIL line
        return False, str(e)[:200]


def _enabled(path: Path) -> tuple[bool, str]:
    """Whether the game's user.cfg enables zeroaid. A wrong path shows up here."""
    try:
        mods = service.enabled_mods(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:  # a broken file must not crash the check
        return False, f"{path}: {e}"
    return "zeroaid" in mods, str(path)


def check(cfg: Config) -> int:
    folder = cfg.game_dir or game_dir()
    results = [
        ("0 A.D. mods folder", (folder / "mods").is_dir(), str(folder / "mods")),
        (
            "zeroaid mod installed",
            (folder / "mods/zeroaid/mod.json").is_file(),
            "zeroaid install-mod",
        ),
        ("zeroaid enabled in the game's config", *_enabled(cfg.user_cfg())),
        (
            "LLM",
            *_probe(
                lambda: (
                    cfg.llm.client(cfg.llm_timeout)
                    .chat.completions.create(
                        model=cfg.llm.model,
                        messages=[{"role": "user", "content": "Reply with OK."}],
                    )
                    .choices[0]
                    .message.content
                )
            ),
        ),
    ]
    if cfg.voice:
        assert cfg.stt and cfg.tts
        try:  # building the voice reads the speech keys: a keychain failure is a FAIL line
            voice = Voice(cfg.stt, cfg.tts, cfg.audio_timeout, SpeechQueue(), print)
        except Exception as e:
            results.append(("voice", False, str(e)[:200]))
        else:
            results += [
                ("text-to-speech", *_probe(lambda: f"{len(voice.synthesize('Ready.'))} bytes")),
                ("speech-to-text", *_probe(lambda: repr(voice.transcribe(bytes(RATE))))),
            ]
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    return 0 if all(ok for _, ok, _ in results) else 1


def _game_closed() -> bool:
    if service.game_running():
        print("Close 0 A.D. first: it may overwrite its config while running.")
        return False
    return True


def install(path: Path) -> int:
    if not path.exists():
        print(f"Create the config file first: {path} (see the README).")
        return 2
    cfg = load(path)
    if not _game_closed():
        return 1
    exe = service.persistent_exe()
    if exe is None:
        print("Install zeroaid permanently first: uv tool install zeroaid")
        return 1
    print(f"Mod installed to {install_mod(cfg.game_dir or game_dir())}")
    service.update_user_cfg(cfg.user_cfg(), on=True)
    print(f"Mod enabled in {cfg.user_cfg()}")
    watch = cfg.exchange_dir() / "state.json"
    watch.parent.mkdir(parents=True, exist_ok=True)  # the watched folder must exist
    file, loaded = service.install_service(exe, watch)
    print(f"Service {'loaded' if loaded else 'written but not loaded'}: {file}")
    print("The advisor starts when a single-player match begins and exits after it.")
    print("On macOS, allow microphone access the first time you hold the talk key.")
    return 0 if loaded else 1


def uninstall(path: Path) -> int:
    if not _game_closed():
        return 1
    try:
        cfg = load(path) if path.exists() else None
    except ValueError:  # invalid TOML or config; a broken config must not block removal
        cfg = None
    user_cfg = cfg.user_cfg() if cfg else game_config_file()
    for file in service.uninstall_service() + service.uninstall_hub_service():
        print(f"Removed {file}")
    if user_cfg.exists():
        service.update_user_cfg(user_cfg, on=False)
    game = (cfg.game_dir if cfg else None) or game_dir()
    shutil.rmtree(game / "mods" / "zeroaid", ignore_errors=True)
    print("Removed the mod and its entry in the game's config. Your advisor config stays.")
    return 0


def status() -> int:
    file = service.service_files(Path("zeroaid"), Path("state.json"))[0][0]
    lock = service.acquire_lock()
    if lock:
        lock.close()
    print(f"Service: {'registered' if file.exists() else 'not registered'} ({file})")
    print(f"Advisor: {'idle, starts with the next match' if lock else 'running'}")
    hub_file = service.hub_service_file()
    print(
        f"Hub: {'registered' if hub_file.exists() else 'not registered'}, "
        f"{'reachable' if service.port_open(service.HUB_PORT) else 'not reachable'} "
        f"at http://127.0.0.1:{service.HUB_PORT}"
    )
    if (log := service.log_file()) and log.exists():
        print(f"Last log lines ({log}):")
        with log.open(errors="replace") as f:
            print("".join(deque(f, maxlen=10)), end="")  # streams: the log is never rotated
    elif sys.platform.startswith("linux"):
        print("Log: journalctl --user -u zeroaid -n 20")
    return 0


def wait_for_port(port: int, proc: subprocess.Popen, timeout: float = HUB_START_TIMEOUT) -> bool:
    """Poll until the hub accepts connections; False if it exits or times out first."""
    deadline = time.monotonic() + timeout
    while proc.poll() is None and time.monotonic() < deadline:
        if service.port_open(port):
            return True
        time.sleep(0.3)
    return False


def hub(path: Path, port: int, headless: bool, install: bool, uninstall: bool) -> int:
    """Run the analytics hub (Streamlit) in the foreground, or manage its login service."""
    url = f"http://127.0.0.1:{port}"
    if uninstall:
        for file in service.uninstall_hub_service():
            print(f"Removed {file}")
        return 0
    if find_spec("streamlit") is None:  # the service would fail at login: refuse to install it
        print(HUB_MISSING)
        return 1
    if install:
        exe = service.persistent_exe()
        if exe is None:
            print("Install zeroaid permanently first: uv tool install zeroaid")
            return 1
        file, loaded = service.install_hub_service(exe, port)
        print(f"Service {'loaded' if loaded else 'written but not loaded'}: {file}")
        print(f"The hub runs at login: {url}")
        return 0 if loaded else 1
    if service.port_open(port):  # the login service, or an earlier run: Streamlit could not bind
        print(f"Hub already running: {url}", flush=True)
        if not headless:
            webbrowser.open(url)
        return 0
    with as_file(files("zeroaid") / "hub" / "app.py") as app:
        cmd = [
            sys.executable,
            *("-m", "streamlit", "run", str(app)),
            *("--server.address", "127.0.0.1", "--server.port", str(port)),
            *("--server.headless", "true", "--browser.gatherUsageStats", "false"),
        ]
        proc = subprocess.Popen(cmd, env={**os.environ, "ZEROAID_CONFIG": str(path)})
        try:
            if wait_for_port(port, proc):
                print(f"Hub: {url}", flush=True)
                if not headless:
                    webbrowser.open(url)
            else:
                print("The hub did not start; see its output above.", flush=True)
                proc.terminate()
            return proc.wait()
        finally:
            if proc.poll() is None:  # Ctrl-C: stop Streamlit, then leave
                proc.terminate()
                proc.wait()


def show_review(folder: Path) -> int:
    file = review.last(folder)
    if file is None:
        print("No finished match yet: a review is written when a match ends.")
        return 0
    try:
        print(file.read_text(encoding="utf-8"), end="")
    except OSError as e:
        print(f"Could not read {file}: {e}")
        return 1
    return 0


def _game_folder(path: Path) -> Path:
    return (load(path).game_dir if path.exists() else None) or game_dir()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="zeroaid", description="LLM advisor for 0 A.D.")
    parser.add_argument("--config", type=Path, help=f"config file (default: {config_path()})")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="advise during single-player matches")
    sub.add_parser("check", help="test endpoints, permissions and the mod install")
    sub.add_parser("install-mod", help="copy the zeroaid mod into the 0 A.D. mods folder")
    rec = sub.add_parser("record", help="append every snapshot to a JSONL file")
    rec.add_argument("out", type=Path)
    run_parser.add_argument(
        "--exit-when-idle",
        action="store_true",
        help="exit after 60 s without a match (service use)",
    )
    sub.add_parser("install", help="install the mod, enable it and start the advisor with matches")
    sub.add_parser("uninstall", help="remove the service, the mod and its game config entry")
    sub.add_parser("status", help="show whether the advisor runs, and its last log lines")
    hub_parser = sub.add_parser("hub", help="open the analytics hub (local web app)")
    hub_parser.add_argument(
        "--port",
        type=int,
        default=service.HUB_PORT,
        help=f"listen port (default {service.HUB_PORT})",
    )
    hub_parser.add_argument("--headless", action="store_true", help="do not open the browser")
    hub_mode = hub_parser.add_mutually_exclusive_group()
    hub_mode.add_argument("--install", action="store_true", help="start the hub at login")
    hub_mode.add_argument("--uninstall", action="store_true", help="remove the hub's login service")
    sub.add_parser("review", help="print the review of the last finished match")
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
        if args.command == "install":
            return install(path)
        if args.command == "uninstall":
            return uninstall(path)
        if args.command == "status":
            return status()
        if args.command == "hub":
            return hub(path, args.port, args.headless, args.install, args.uninstall)
        if args.command == "review":
            return show_review(review.folder(path))
        if not path.exists():
            print(f"No config file at {path}. See the README for an example.")
            return 2
        cfg = load(path)
        if args.command == "check":
            return check(cfg)
        return run(cfg, args.exit_when_idle, review.folder(path))
    except KeyboardInterrupt:
        return 0
    except ValidationError as e:
        print(f"{'FAIL  ' if args.command == 'check' else ''}Invalid config {path}:\n{e}")
        return 2
