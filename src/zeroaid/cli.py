"""zeroaid command line."""

import argparse
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import webbrowser
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from importlib.metadata import version as package_version
from importlib.resources import as_file, files
from importlib.util import find_spec
from pathlib import Path

import httpx2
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
    game_dir_in,
    load,
    parse,
)
from zeroaid.voice import RATE, SpeechQueue, Voice

log = logging.getLogger("zeroaid")
# A hiccup on the way, not the endpoint's answer: worth one retry.
TRANSIENT = (APITimeoutError, APIConnectionError, httpx2.RequestError)
DOCS = "https://maximiliancw.github.io/zeroAiD/configuration/"
ENABLE_HINT = "In 0 A.D.: Settings → Mod Selection → zeroaid → Enable → Save and Restart."
TEMPLATE = files("zeroaid") / "config_template.toml"  # what `zeroaid init` writes


OPENAI_URL = "https://api.openai.com/v1"


def _ask(question: str, default: str = "") -> str:
    answer = input(f"{question} [{default}]: " if default else f"{question}: ").strip()
    return answer or default


def _set(text: str, section: str, key: str, value: str | bool) -> str:
    """Set `key` in `[section]` ("" is the top level) of the template text.

    The key's line is replaced, uncommented if it was one, and the explanation behind it stays.
    A key the section lacks is added at its end.
    """
    lines = text.rstrip("\n").split("\n")
    start = lines.index(f"[{section}]") + 1 if section else 0
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("[")), len(lines))
    toml_value = json.dumps(value)  # a JSON string or bool is valid TOML
    for i in range(start, end):
        if m := re.match(rf"(?:# )?{key} *=[^#]*(#.*)?$", lines[i]):
            lines[i] = f"{key} = {toml_value}" + (f"  {m[1]}" if m[1] else "")
            break
    else:
        while end > start and not lines[end - 1].strip():  # before the gap to the next section
            end -= 1
        lines.insert(end, f"{key} = {toml_value}")
    return "\n".join(lines) + "\n"


def _interview(text: str) -> str:
    """Ask for the endpoints and write the answers into the template text."""
    print("Enter accepts the value in brackets.")
    print("Where does the language model run?")
    print("  1  OpenAI (cloud)\n  2  a local server such as llama-server")
    local = _ask("Choice", "1") == "2"
    llm_url, speech_url = (
        ("http://localhost:8080/v1", "http://localhost:8000/v1")
        if local
        else (OPENAI_URL, OPENAI_URL)
    )
    text = _set(text, "llm", "base_url", _ask("Language model base URL", llm_url))
    if model := _ask("Chat model name, exactly as the provider lists it (Enter to fill in later)"):
        text = _set(text, "llm", "model", model)
    env = _ask("Environment variable that holds the API key", "OPENAI_API_KEY")
    item = ""
    if sys.platform == "darwin":
        item = _ask("macOS keychain item to read the key from instead (Enter for none)")
    if item:
        print(f"  Store the key there once: security add-generic-password -s {item} -w")
    for section in (
        "llm",
        "stt",
        "tts",
    ):  # one key for every endpoint; a cut section takes its lines
        text = _set(text, section, "api_key_env", env)
        if item:
            text = _set(text, section, "api_key_keychain", item)
    if _ask("Talk to the advisor by voice? (y/n)", "y").lower().startswith("y"):
        for section, label in (("stt", "Speech-to-text"), ("tts", "Text-to-speech")):
            text = _set(text, section, "base_url", _ask(f"{label} base URL", speech_url))
            if model := _ask(f"{label} model (Enter to fill in later)"):
                text = _set(text, section, "model", model)
        voice = _ask('Voice: "male", "female" or the server\'s own voice name', "female")
        text = _set(text, "tts", "voice", voice)
    else:
        text = _set(text, "", "voice", False)
        text = text[: text.index("\n[stt]\n")] + "\n"  # the speech sections end the template
    return text


def init(path: Path, interactive: bool) -> int:
    """Write the commented starting config to `path`, unless a file is there already.

    Interactive: ask for the endpoints and write the answers into the template, so its
    explanations stay. Otherwise the template is written as it is.
    """
    if path.exists():
        print(f"There is already a config file at {path}. Edit it instead.")
        return 1
    text = TEMPLATE.read_text(encoding="utf-8")
    if interactive:
        try:
            text = _interview(text)
        except EOFError:  # Ctrl-D
            print("\nNothing written.")
            return 1
        try:
            parse(text)
        except ValidationError as e:
            print(f"The answers do not make a valid config; nothing written:\n{e}")
            return 2
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    todo = "Fill in the values in <angle brackets>, then run" if '"<' in text else "Run"
    print(f"Wrote {path}. {todo} `zeroaid check`.")
    return 0


def install_mod(game: Path) -> Path:
    """Copy the packaged mod into the 0 A.D. mods folder."""
    target = game / "mods" / "zeroaid"
    # A file this version dropped must not linger. A folder that cannot be removed (a symlink, a
    # file the game holds open on Windows) is copied over, not an error.
    shutil.rmtree(target, ignore_errors=True)
    with as_file(files("zeroaid") / "mod" / "zeroaid") as source:
        shutil.copytree(source, target, dirs_exist_ok=True)
    return target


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
# game seconds a tip may take; its report is older than this when it arrives late
TIP_MAX_AGE = 90.0
ALERT_MEMORY = 300.0  # game seconds an alert stays in the tip prompt's "already given" list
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
        self.bridge = bridge or Bridge(exchange_dir(cfg.game()))
        reviews_dir = reviews_dir or review.folder(config_path())
        log_path = reviews_dir.parent / "advisor.jsonl"  # beside the config, as the hub reads
        self.review = review.Review(reviews_dir, cfg.game())
        self.advisor = advisor or Advisor(
            cfg.llm, cfg.llm_timeout, log_path, tip_timeout=cfg.tip_timeout, mode=cfg.mode
        )
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.speech: SpeechQueue | None = None
        self.voice: Voice | None = None
        self.talk_started: float | None = None
        self.match: int | None = None
        self.alerts = Alerts(cfg.alerts)
        self.recent: deque[tuple[float, str]] = deque(maxlen=12)  # (game time, text): not repeated
        self.next_tip = 0.0
        self.last_alert_time = -math.inf
        self.tip_sig: tuple | None = None
        self._tip: Future | None = None  # one tip at a time: two could overwrite each other's plan
        self._failing = False
        self._last_error = -math.inf

    def say(self, kind: str, text: str, chat: bool = True) -> None:
        # One sentence per chat line: three sentences in one block go unread mid-fight.
        show = (
            (lambda: self.bridge.post(kind, "\n".join(SENTENCE_END.split(text)))) if chat else None
        )
        if self.speech:
            self.speech.put(kind, text, show)  # chat follows the speech, not the request
        elif show:
            show()
        log.info("%s: %s", kind, text)

    def _recent_alerts(self, now: float) -> list[str]:
        """The alerts of the last ALERT_MEMORY game seconds, with their time."""
        return [f"[{digest.mmss(t)}] {text}" for t, text in self.recent if now - t <= ALERT_MEMORY]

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
                    self.match,
                )
        for alert in self.alerts.evaluate(self.bridge.history):
            self.recent.append((snap["time"], alert.text))
            self.last_alert_time = snap["time"]
            self.say("alert", alert.text)
        if snap["time"] >= self.next_tip and (self._tip is None or self._tip.done()):
            if snap["time"] - self.last_alert_time < TIP_AFTER_ALERT:
                return  # an alert just spoke: a tip now would only repeat it
            self.next_tip = snap["time"] + self.cfg.tip_seconds
            if (sig := digest.signature(snap)) != self.tip_sig:
                self.tip_sig = sig
                report = digest.render(self.bridge.history, self._recent_alerts(snap["time"]))
                self._tip = self.pool.submit(self.tip, report, snap["time"], self.match)

    def tip(self, report: str, game_time: float, match: int | None) -> None:
        def wanted() -> bool:
            # A tip that took long describes a game that has moved on: drop it, as a new match's.
            last = next(reversed(self.bridge.history), None)  # one read: poll() may clear
            late = last is not None and last["time"] - game_time > TIP_MAX_AGE
            if late and match == self.match:
                self.tip_sig = None  # dropped unspoken: the same situation may be asked again
            return match == self.match and not late

        text = self._guard(self.advisor.tip, report, game_time, wanted)
        if text:
            self.say("tip", text)

    def brief(
        self, civ: str, bonuses: list[dict], techs: list[dict], game_time: float, match: int | None
    ) -> None:
        text = self._guard(self.advisor.brief, civ, bonuses, techs, game_time)
        if text and match == self.match:
            self.say("answer", text)  # answer priority: an alert must not cut the brief off

    def ask(self, question: str) -> None:
        # Runs in a worker: copy the history once, the main thread keeps appending to it.
        history = list(self.bridge.history)
        match = self.match
        if not history:
            self.say("answer", "I cannot see the game yet, Your Highness.", chat=False)
            return
        was_failing = self._failing
        spoken = False

        def answer() -> bool:
            nonlocal spoken
            if spoken:  # a retry after a mid-stream drop would say the opening twice
                return True
            report = digest.render(history, self._recent_alerts(history[-1]["time"]))
            for sentence in self.advisor.answer(question, report, history[-1]["time"]):
                if match != self.match:
                    return True  # a new match began: the rest is not for its chat
                self.say("answer", sentence)
                spoken = True
            return spoken

        # False: the model said nothing visible. None: the call failed (announced once).
        done = self._guard(answer, announce_failure=True, retries=1)
        if match == self.match and (done is False or (done is None and was_failing)):
            self.say("answer", CANNOT_ANSWER, chat=False)

    def finish_review(self) -> None:
        try:
            self.review.finish()
        except Exception as e:  # a review that cannot render must not end the loop or the exit
            self._warn("review failed: %s", e)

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
        the network hiccuped. Only `ask` spends a retry, so a tip never waits twice. A drop
        while a stream is being read arrives as the raw httpx2 error: the SDK wraps only the
        request itself.
        """
        try:
            result = fn(*args)
        except Exception as e:  # an endpoint failure must leave alerts running
            if retries > 0 and isinstance(e, TRANSIENT):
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
                try:
                    if snap := self.bridge.poll():
                        self.on_snapshot(snap)
                except Exception as e:  # one bad snapshot must not end the match
                    self._warn("snapshot failed: %s", e)
                if (state := self.bridge.status()) != status:
                    status = state
                    if state == "stale":
                        # Ended or only paused: write what there is, the next finish rewrites it.
                        # On the pool: rendering globs the game's replays, too slow for polling.
                        self.pool.submit(self.finish_review)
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
    try:  # both constructors read their API keys now, so a key problem is one message, not a trace
        runner = Runner(cfg, reviews_dir=reviews_dir)
        if cfg.voice:
            assert cfg.stt and cfg.tts  # guaranteed by Config validation
            runner.speech = SpeechQueue()
            ask = lambda question: runner.pool.submit(runner.ask, question)  # noqa: E731
            runner.voice = Voice(cfg.stt, cfg.tts, cfg.audio_timeout, runner.speech, ask)
            runner.voice.start()  # a thread; nothing here touches the audio device yet
    except (subprocess.SubprocessError, OSError) as e:  # a locked keychain, or a folder
        lock.close()
        print(
            f"Cannot start: {e}. Check the keychain entry and the folders in the config.",
            flush=True,
        )
        return 2
    if cfg.voice:
        print("In a match, hold the talk key (Shift+S unless you changed it).", flush=True)
    try:
        runner.loop(service.IDLE_EXIT if exit_when_idle else None)
    finally:
        runner.finish_review()  # a match still running when the advisor exits keeps its review
        lock.close()  # the next match's advisor must not meet "already running"
        # launchd appends forever: rotate on exit, so the live log stays intact while we write
        # to it and the next launch starts a fresh file.
        if (service_log := service.log_file()) is not None:
            service.rotate(service_log)
        # Nobody plays any more, so a running call has no one to tell: do not wait for it.
        # ponytail: the interpreter still joins a call in flight at exit, at most the LLM timeout.
        runner.pool.shutdown(wait=False, cancel_futures=True)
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
    folder = cfg.game()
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
    for label, ep in (("LLM", cfg.llm), ("STT", cfg.stt), ("TTS", cfg.tts)):
        has_key = ep is not None and (ep.api_key_keychain or os.environ.get(ep.api_key_env))
        if ep is not None and has_key and not ep.trusted:
            detail = f"withheld from {ep.base_url}: use https or a loopback host"
            results.append((f"{label} API key", False, detail))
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
        print(f"Create the config file first: {path} (see {DOCS}).")
        return 2
    cfg = load(path)
    if not _game_closed():
        return 1
    exe = service.persistent_exe()
    if exe is None:
        print("Install zeroaid permanently first: uv tool install zeroaid")
        return 1
    print(f"Mod installed to {install_mod(cfg.game())}")
    service.update_user_cfg(cfg.user_cfg(), on=True)
    print(f"Mod enabled in {cfg.user_cfg()}")
    watch = exchange_dir(cfg.game()) / "state.json"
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
        found = game_dir_in(path)  # but its game folder may still be readable
        cfg = Config.model_construct(game_dir=found) if found else None
    user_cfg = cfg.user_cfg() if cfg else game_config_file()
    for file in service.uninstall_service() + service.uninstall_hub_service():
        print(f"Removed {file}")
    if user_cfg.exists():
        service.update_user_cfg(user_cfg, on=False)
    game = cfg.game() if cfg else game_dir()
    shutil.rmtree(game / "mods" / "zeroaid", ignore_errors=True)
    print("Removed the mod and its entry in the game's config. Your advisor config stays.")
    return 0


def status(port: int = service.HUB_PORT) -> int:
    file = service.service_file()
    lock = service.acquire_lock()
    if lock:
        lock.close()
    print(f"Service: {'registered' if file.exists() else 'not registered'} ({file})")
    print(f"Advisor: {'idle, starts with the next match' if lock else 'running'}")
    hub_file = service.hub_service_file()
    print(
        f"Hub: {'registered' if hub_file.exists() else 'not registered'}, "
        f"{'reachable' if service.hub_alive(port) else 'not reachable'} "
        f"at http://127.0.0.1:{port}"
    )
    if (log := service.log_file()) and log.exists():
        print(f"Last log lines ({log}):")
        with log.open(errors="replace") as f:
            print("".join(deque(f, maxlen=10)), end="")  # stream it: the log can be up to LOG_CAP
    elif sys.platform.startswith("linux"):
        print("Log: journalctl --user -u zeroaid -n 20")
    return 0


def wait_for_port(port: int, proc: subprocess.Popen, timeout: float = HUB_START_TIMEOUT) -> bool:
    """Poll until the hub accepts connections; False if it exits or times out first."""
    deadline = time.monotonic() + timeout
    while proc.poll() is None and time.monotonic() < deadline:
        if service.hub_alive(port):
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
    if service.hub_alive(port):  # the login service, or an earlier run: Streamlit could not bind
        if path != config_path():  # that hub shows another config's history, not this one's
            print(f"A hub already runs at {url}. Pick another port for this config: --port")
            return 1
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
            # Only these Host headers reach the app: a page on another site cannot point a name
            # it controls at 127.0.0.1 and talk to the websocket (DNS rebinding).
            *("--server.allowedHosts", "127.0.0.1", "--server.allowedHosts", "localhost"),
            *("--client.toolbarMode", "minimal"),
        ]
        # Streamlit also reads .streamlit/config.toml from the cwd: not from where the shell is.
        proc = subprocess.Popen(
            cmd, cwd=app.parent, env={**os.environ, "ZEROAID_CONFIG": str(path.absolute())}
        )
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
    return load(path).game() if path.exists() else game_dir()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="zeroaid", description="LLM advisor for 0 A.D.")
    parser.add_argument("-v", "--version", action="version", version=package_version("zeroaid"))
    parser.add_argument("--config", type=Path, help=f"config file (default: {config_path()})")
    sub = parser.add_subparsers(dest="command", required=True)
    init_parser = sub.add_parser(
        "init", help="write a starting config file, asking for your endpoints"
    )
    init_parser.add_argument(
        "--defaults", action="store_true", help="write the commented template without asking"
    )
    run_parser = sub.add_parser("run", help="advise during single-player matches")
    sub.add_parser("check", help="test endpoints, permissions and the mod install")
    sub.add_parser("install-mod", help="copy the zeroaid mod into the 0 A.D. mods folder")
    run_parser.add_argument(
        "--exit-when-idle",
        action="store_true",
        help="exit after 60 s without a match (service use)",
    )
    sub.add_parser("install", help="install the mod, enable it and start the advisor with matches")
    sub.add_parser("uninstall", help="remove the service, the mod and its game config entry")
    status_parser = sub.add_parser(
        "status", help="show whether the advisor runs, and its last log lines"
    )
    hub_parser = sub.add_parser("hub", help="open the analytics hub (local web app)")
    for p in (hub_parser, status_parser):
        p.add_argument(
            "--port",
            type=int,
            default=service.HUB_PORT,
            help=f"the hub's listen port (default {service.HUB_PORT})",
        )
    hub_parser.add_argument("--headless", action="store_true", help="do not open the browser")
    hub_mode = hub_parser.add_mutually_exclusive_group()
    hub_mode.add_argument("--install", action="store_true", help="start the hub at login")
    hub_mode.add_argument("--uninstall", action="store_true", help="remove the hub's login service")
    sub.add_parser("review", help="print the review of the last finished match")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "openai"):  # one INFO line per request would swamp the service log
        logging.getLogger(noisy).setLevel(logging.WARNING)
    path = args.config or config_path()
    try:
        if args.command == "init":
            return init(path, interactive=not args.defaults and sys.stdin.isatty())
        if args.command == "install-mod":
            print(f"Installed to {install_mod(_game_folder(path))}. {ENABLE_HINT}")
            return 0
        if args.command == "install":
            return install(path)
        if args.command == "uninstall":
            return uninstall(path)
        if args.command == "status":
            return status(args.port)
        if args.command == "hub":
            return hub(path, args.port, args.headless, args.install, args.uninstall)
        if args.command == "review":
            return show_review(review.folder(path))
        if not path.exists():
            print(f"No config file at {path}. Run `zeroaid init` to create one; see {DOCS}.")
            return 2
        cfg = load(path)
        if args.command == "check":
            return check(cfg)
        return run(cfg, args.exit_when_idle, review.folder(path))
    except KeyboardInterrupt:
        return 0
    except (ValidationError, tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        print(f"{'FAIL  ' if args.command == 'check' else ''}Invalid config {path}:\n{e}")
        return 2
