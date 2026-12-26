"""File exchange with the zeroaid mod: read state.json, write advice.json."""

import json
import logging
import math
import threading
import time
from collections import deque
from pathlib import Path

from zeroaid.alerts import INCOME_PRIOR, INCOME_RECENT

log = logging.getLogger(__name__)

VERSION = 1  # of advice.json, which we write; STATE_VERSION is state.json, which the mod writes
STATE_VERSION = 4
STALE_AFTER = 10.0  # seconds without a new snapshot
KEEP_LINES = 10
# The game sizes its read buffer from a stat and then reads that many bytes, so a file that grows
# or shrinks between the two is read torn: 56 of 167 writes in one recorded session. An atomic
# rename does not help. Keep the length constant instead, padded with spaces JSON ignores.
ADVICE_SIZE = 16 * 1024
# Game seconds, not a snapshot count: snapshots come every 2 s of real time at any game speed.
HISTORY_SECONDS = 2 * (INCOME_RECENT + INCOME_PRIOR)  # income windows with a margin
# A paused game keeps sending snapshots without game time passing; cap them too.
# ponytail: assumes about one snapshot per game second, raise if slow game speeds cut history.
HISTORY_MAX = 2 * int(HISTORY_SECONDS)
TALK_MIN_GAP = 1.0  # seconds between recordings started from talk.json


class Bridge:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.session = time.time()
        self.history: deque[dict] = deque(maxlen=HISTORY_MAX)
        self._mtime = 0.0
        self._last_new = 0.0
        self.last_write = -math.inf  # last valid state.json write, incl. paused-game heartbeats
        self._seq = 0
        self._match = None
        self._lines: list[dict] = []
        self._lock = threading.Lock()
        try:  # a talk.json from before this run, e.g. a stuck "down", is not a new press
            self._talk_mtime = (folder / "talk.json").stat().st_mtime_ns
        except OSError:
            self._talk_mtime = 0
        self._talk_seq = None
        self._talk_started = -math.inf
        self._warned = False
        folder.mkdir(parents=True, exist_ok=True)

    def poll(self, now: float | None = None) -> dict | None:
        """Return the snapshot if state.json holds a new one, else None."""
        path = self.folder / "state.json"
        try:
            mtime = path.stat().st_mtime
            if mtime == self._mtime:
                return None
            snap = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None  # absent, or caught mid-write: retry on the next poll
        self._mtime = mtime
        if not isinstance(snap, dict) or snap.get("v") != STATE_VERSION:
            if not self._warned:  # once: the mod rewrites the file every few seconds
                self._warned = True
                log.warning("state.json is not v%d: run `zeroaid install-mod`", STATE_VERSION)
            return None
        # The mod writes numbers; the file is user-writable, so a wrong type must not reach history.
        if not all(isinstance(snap.get(k), (int, float)) for k in ("time", "seq", "match")):
            return None
        self.last_write = time.monotonic() if now is None else now
        if self.history and snap["match"] != self.history[-1]["match"]:
            self.history.clear()
            self._talk_seq = None  # the mod restarts its talk counter with each match
        elif self.history and snap["seq"] == self.history[-1]["seq"]:
            return None
        self.history.append(snap)
        while snap["time"] - self.history[0]["time"] > HISTORY_SECONDS:
            self.history.popleft()
        self._last_new = time.monotonic() if now is None else now
        return snap

    def status(self, now: float | None = None) -> str:
        if not self.history:
            return "waiting"
        now = time.monotonic() if now is None else now
        return "stale" if now - self._last_new > STALE_AFTER else "ok"

    def post(self, kind: str, text: str) -> None:
        """Append one line to advice.json for the mod to show as chat."""
        with self._lock:
            if not self.history:
                return
            match = self.history[-1].get("match")
            if match != self._match:
                self._match, self._lines = match, []
            self._seq += 1
            self._lines = [*self._lines, {"seq": self._seq, "kind": kind, "text": text}]
            self._lines = self._lines[-KEEP_LINES:]
            # ljust never truncates: drop the oldest lines until the padded length is constant.
            head = {"v": VERSION, "session": self.session, "match": match}
            # ensure_ascii keeps the byte length equal to the string length
            while len(body := json.dumps(head | {"lines": self._lines})) > ADVICE_SIZE:
                if len(self._lines) == 1:
                    self._lines = []
                    log.warning("advice line of %d bytes exceeds advice.json, dropped", len(body))
                    return
                self._lines = self._lines[1:]
            tmp = self.folder / "advice.json.tmp"
            try:
                tmp.write_text(body.ljust(ADVICE_SIZE), encoding="utf-8")
                tmp.replace(self.folder / "advice.json")
            except OSError as e:  # e.g. Windows refuses the rename while the game reads the file
                log.warning("could not write advice.json (retried on the next line): %s", e)

    def talk(self, now: float | None = None) -> bool | None:
        """The talk key's new state (True down, False up) if talk.json changed, else None."""
        path = self.folder / "talk.json"
        if not self.history:
            return None  # nothing to match the press against yet: leave it unread, not dropped
        try:
            mtime = path.stat().st_mtime_ns
            if mtime == self._talk_mtime:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if (
            not isinstance(data, dict)
            or data.get("v") != VERSION
            or data.get("match") != self.history[-1]["match"]
            or data.get("seq") == self._talk_seq
        ):
            self._talk_mtime = mtime
            return None
        down = bool(data.get("down"))
        if down:
            # Trust boundary: talk.json is as trusted as the user-writable game folder it lives in.
            # Whatever writes it can open the microphone, so recordings are rate-bound.
            now = time.monotonic() if now is None else now
            if now - self._talk_started < TALK_MIN_GAP:
                return None  # too soon: left unread, so the same press is accepted on a later poll
            self._talk_started = now
        self._talk_mtime, self._talk_seq = mtime, data.get("seq")
        return down
