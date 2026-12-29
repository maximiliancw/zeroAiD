import json
import os
import time

from zeroaid.bridge import ADVICE_SIZE, FILE_MAX, HISTORY_SECONDS, KEEP_LINES, Bridge


def write_state(folder, seq, /, at=None, **fields):
    """Write state.json and stamp its mtime `at`, by default now + seq, so every write looks new
    and none older than this run."""
    path = folder / "state.json"
    path.write_text(json.dumps({"v": 4, "seq": seq, "time": float(seq), "match": 1} | fields))
    at = time.time() + seq if at is None else at
    os.utime(path, (at, at))


def started(folder):
    """A bridge that has read the first snapshot of match 1."""
    bridge = Bridge(folder)
    write_state(folder, 1)
    bridge.poll()
    return bridge


def advice(bridge):
    return json.loads((bridge.folder / "advice.json").read_text())


def test_poll_returns_each_new_snapshot_once(tmp_path):
    bridge = Bridge(tmp_path)
    assert bridge.poll() is None
    write_state(tmp_path, 1)
    assert bridge.poll()["seq"] == 1
    assert bridge.poll() is None
    write_state(tmp_path, 2)
    assert bridge.poll()["seq"] == 2
    assert [s["seq"] for s in bridge.history] == [1, 2]


def test_poll_skips_partial_and_wrong_version_files(tmp_path, caplog):
    bridge = Bridge(tmp_path)
    (tmp_path / "state.json").write_text('{"v": 4, "seq": ')
    assert bridge.poll() is None
    write_state(tmp_path, 2, v=99)
    assert bridge.poll() is None
    assert "install-mod" in caplog.text  # an outdated mod is said once, not ignored silently
    write_state(tmp_path, 3)
    assert bridge.poll()["seq"] == 3


def test_poll_skips_repeated_seq(tmp_path):
    bridge = Bridge(tmp_path)
    write_state(tmp_path, 5)
    bridge.poll()
    path = tmp_path / "state.json"
    os.utime(path, (time.time() + 6, time.time() + 6))
    assert bridge.poll() is None


def test_state_left_over_from_before_this_run_is_not_a_match(tmp_path):
    write_state(tmp_path, 1, at=time.time() - 60)  # the game wrote it a minute before this run
    bridge = Bridge(tmp_path)
    assert bridge.poll() is None and bridge.status() == "waiting"
    write_state(tmp_path, 2, at=time.time() - 3)  # the write that started the service on demand
    assert bridge.poll()["seq"] == 2


def test_a_nested_or_huge_file_is_skipped_not_fatal(tmp_path):
    bridge = started(tmp_path)
    (tmp_path / "talk.json").write_text("[" * 100_000)  # json.loads raises RecursionError
    assert bridge.talk() is None
    (tmp_path / "state.json").write_text("[" * 100_000)
    assert bridge.poll() is None
    write_state(tmp_path, 2)
    path = tmp_path / "state.json"
    path.write_text(path.read_text() + " " * FILE_MAX)  # valid JSON, but not the mod's size
    assert bridge.poll() is None
    write_state(tmp_path, 3)
    assert bridge.poll()["seq"] == 3


def test_nan_and_infinity_are_not_snapshot_numbers(tmp_path):
    bridge = started(tmp_path)
    path = tmp_path / "state.json"
    for bad in ("NaN", "Infinity"):  # json.loads takes both
        path.write_text(
            json.dumps({"v": 4, "seq": 2, "match": 1}).replace("}", f', "time": {bad}}}')
        )
        os.utime(path, (time.time() + 2, time.time() + 2))
        assert bridge.poll() is None
    assert len(bridge.history) == 1


def test_new_match_clears_history(tmp_path):
    bridge = started(tmp_path)
    write_state(tmp_path, 2, match=2)
    bridge.poll()
    assert [s["match"] for s in bridge.history] == [2]


def test_status_waiting_ok_stale(tmp_path):
    bridge = Bridge(tmp_path)
    assert bridge.status(now=0) == "waiting"
    write_state(tmp_path, 1)
    bridge.poll(now=100)
    assert bridge.status(now=105) == "ok"
    assert bridge.status(now=111) == "stale"


def test_post_before_any_snapshot_writes_nothing(tmp_path):
    bridge = Bridge(tmp_path)
    bridge.post("alert", "hello")
    assert not (tmp_path / "advice.json").exists()


def test_post_writes_session_match_and_keeps_last_lines(tmp_path):
    bridge = Bridge(tmp_path)
    write_state(tmp_path, 1, match=7)
    bridge.poll()
    for i in range(KEEP_LINES + 2):
        bridge.post("tip", f"line {i}")
    data = advice(bridge)
    assert data["v"] == 1 and data["match"] == 7 and data["session"] == bridge.session
    assert [line["seq"] for line in data["lines"]] == list(range(3, KEEP_LINES + 3))
    assert not (tmp_path / "advice.json.tmp").exists()


def test_post_drops_lines_from_previous_match(tmp_path):
    bridge = started(tmp_path)
    bridge.post("alert", "old match")
    write_state(tmp_path, 2, match=2)
    bridge.poll()
    bridge.post("alert", "new match")
    assert [line["text"] for line in advice(bridge)["lines"]] == ["new match"]


def test_post_survives_a_locked_advice_file(tmp_path, monkeypatch):
    bridge = started(tmp_path)

    def locked(self, target):
        raise PermissionError("file in use")

    monkeypatch.setattr(type(tmp_path), "replace", locked)
    bridge.post("alert", "still running")
    assert not (tmp_path / "advice.json").exists()

    monkeypatch.undo()
    bridge.post("tip", "and now it works")
    texts = [line["text"] for line in json.loads((tmp_path / "advice.json").read_text())["lines"]]
    assert texts == ["still running", "and now it works"]  # the locked line was kept for the retry


def write_talk(folder, seq, down, match=1, start=None):
    """Write talk.json; its mtime is start + seq seconds, by default after the Bridge began."""
    path = folder / "talk.json"
    path.write_text(json.dumps({"v": 1, "match": match, "seq": seq, "down": down}))
    t = (time.time_ns() if start is None else start) + seq * 10**9
    os.utime(path, ns=(t, t))


def test_talk_reports_each_new_key_event_of_the_current_match(tmp_path):
    bridge = started(tmp_path)
    assert bridge.talk() is None
    write_talk(tmp_path, 1, True)
    assert bridge.talk() is True
    assert bridge.talk() is None
    write_talk(tmp_path, 2, False)
    assert bridge.talk() is False


def test_talk_ignores_other_matches_and_missing_match(tmp_path):
    bridge = Bridge(tmp_path)
    write_talk(tmp_path, 1, True)
    assert bridge.talk() is None
    write_state(tmp_path, 1, match=2)
    bridge.poll()
    write_talk(tmp_path, 2, True, match=1)
    assert bridge.talk() is None


def test_rewrite_of_same_snapshot_counts_as_alive_but_not_new(tmp_path):
    bridge = Bridge(tmp_path)
    write_state(tmp_path, 1)
    assert bridge.poll(now=0.0)
    assert bridge.last_write == 0.0
    beat = time.time() + 5  # the paused game's heartbeat rewrite
    os.utime(tmp_path / "state.json", (beat, beat))
    assert bridge.poll(now=3.0) is None
    assert bridge.last_write == 3.0


def test_history_spans_game_time_at_slow_speed(tmp_path):
    bridge = Bridge(tmp_path)
    for seq in range(1, 401):  # 0.5x speed: 1 game second per 2 s snapshot
        write_state(tmp_path, seq, time=seq * 1.0)
        bridge.poll()
    times = [s["time"] for s in bridge.history]
    assert times[-1] - times[0] >= 180  # the income windows still fit
    assert times[-1] - times[0] <= HISTORY_SECONDS  # and old snapshots still drop out


def test_advice_file_keeps_a_fixed_size(tmp_path):
    """The game sizes its read buffer from a stat, so a file that changes size is read torn."""
    bridge = started(tmp_path)
    sizes = []
    for text in ("short", "x" * 4000, "short again"):
        bridge.post("alert", text)
        sizes.append((tmp_path / "advice.json").stat().st_size)
    assert len(set(sizes)) == 1
    assert advice(bridge)["lines"][-1]["text"] == "short again"


def test_poll_ignores_wrongly_typed_fields(tmp_path):
    bridge = started(tmp_path)
    for stamp, bad in enumerate(({"time": None}, {"time": "9"}, {"seq": "x"}, {"match": None}), 2):
        write_state(tmp_path, stamp, **bad)  # stamp only differentiates the mtimes
        assert bridge.poll() is None
    write_state(tmp_path, 9)
    assert bridge.poll()["seq"] == 9  # the history was not poisoned
    assert [s["seq"] for s in bridge.history] == [1, 9]


def test_advice_file_drops_old_lines_instead_of_outgrowing_its_size(tmp_path):
    bridge = started(tmp_path)
    for i in range(4):
        bridge.post("tip", f"{i} " + "x" * 5000)
    path = tmp_path / "advice.json"
    assert path.stat().st_size == ADVICE_SIZE
    assert [line["text"][0] for line in advice(bridge)["lines"]] == ["1", "2", "3"]
    bridge.post("tip", "y" * ADVICE_SIZE)  # one line alone cannot fit: dropped, file untouched
    assert path.stat().st_size == ADVICE_SIZE and advice(bridge)["lines"][-1]["text"][0] == "3"


def test_talk_press_before_the_first_snapshot_is_kept(tmp_path):
    bridge = Bridge(tmp_path)
    write_talk(tmp_path, 1, True)
    assert bridge.talk() is None
    write_state(tmp_path, 1)
    bridge.poll()
    assert bridge.talk() is True


def test_talk_leftover_from_before_this_run_is_ignored(tmp_path):
    write_talk(tmp_path, 1, True, start=1)  # a stuck "down" from an earlier run, same match
    bridge = started(tmp_path)
    assert bridge.talk() is None


def test_talk_seq_restarts_with_each_match(tmp_path):
    bridge = started(tmp_path)
    write_talk(tmp_path, 1, True)
    assert bridge.talk() is True
    write_state(tmp_path, 2, match=2)
    bridge.poll()
    write_talk(tmp_path, 1, True, match=2, start=time.time_ns() + 10**9)  # the mod's seq restarts
    assert bridge.talk(now=time.monotonic() + 5) is True


def test_talk_recordings_are_rate_bound(tmp_path):
    bridge = started(tmp_path)
    write_talk(tmp_path, 1, True)
    assert bridge.talk(now=100.0) is True
    write_talk(tmp_path, 2, False)
    assert bridge.talk(now=100.1) is False  # releasing is never held back
    write_talk(tmp_path, 3, True)
    assert bridge.talk(now=100.2) is None  # too soon: left unread, not dropped
    assert bridge.talk(now=101.5) is True  # the same press is accepted once the gap has passed
