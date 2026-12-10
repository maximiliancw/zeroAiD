import json
import os

from zeroaid.bridge import HISTORY_SECONDS, KEEP_LINES, Bridge


def write_state(folder, seq, **fields):
    """Write state.json and stamp its mtime with seq, so every write looks new."""
    path = folder / "state.json"
    path.write_text(json.dumps({"v": 1, "seq": seq, "time": float(seq), "match": 1} | fields))
    os.utime(path, (seq, seq))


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


def test_poll_skips_partial_and_wrong_version_files(tmp_path):
    bridge = Bridge(tmp_path)
    (tmp_path / "state.json").write_text('{"v": 1, "seq": ')
    os.utime(tmp_path / "state.json", (1, 1))
    assert bridge.poll() is None
    write_state(tmp_path, 2, v=99)
    assert bridge.poll() is None
    write_state(tmp_path, 3)
    assert bridge.poll()["seq"] == 3


def test_poll_skips_repeated_seq(tmp_path):
    bridge = Bridge(tmp_path)
    write_state(tmp_path, 5)
    bridge.poll()
    path = tmp_path / "state.json"
    os.utime(path, (6, 6))
    assert bridge.poll() is None


def test_new_match_clears_history(tmp_path):
    bridge = Bridge(tmp_path)
    write_state(tmp_path, 1)
    bridge.poll()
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
    bridge = Bridge(tmp_path)
    write_state(tmp_path, 1, match=1)
    bridge.poll()
    bridge.post("alert", "old match")
    write_state(tmp_path, 2, match=2)
    bridge.poll()
    bridge.post("alert", "new match")
    assert [line["text"] for line in advice(bridge)["lines"]] == ["new match"]


def test_post_survives_a_locked_advice_file(tmp_path, monkeypatch):
    bridge = Bridge(tmp_path)
    write_state(tmp_path, 1)
    bridge.poll()

    def locked(self, target):
        raise PermissionError("file in use")

    monkeypatch.setattr(type(tmp_path), "replace", locked)
    bridge.post("alert", "still running")


def write_talk(folder, seq, down, match=1):
    path = folder / "talk.json"
    path.write_text(json.dumps({"v": 1, "match": match, "seq": seq, "down": down}))
    os.utime(path, ns=(seq * 10**9, seq * 10**9))


def test_talk_reports_each_new_key_event_of_the_current_match(tmp_path):
    bridge = Bridge(tmp_path)
    write_state(tmp_path, 1)
    bridge.poll()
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
    os.utime(tmp_path / "state.json", (5, 5))  # the paused game's heartbeat rewrite
    assert bridge.poll(now=3.0) is None
    assert bridge.last_write == 3.0


def test_poll_accepts_state_v2_and_v3(tmp_path):
    bridge = Bridge(tmp_path)
    write_state(tmp_path, 1, v=2)
    assert bridge.poll() is not None
    write_state(tmp_path, 2, v=3)
    assert bridge.poll() is not None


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
    bridge = Bridge(tmp_path)
    write_state(tmp_path, 1)
    bridge.poll()
    sizes = []
    for text in ("short", "x" * 4000, "short again"):
        bridge.post("alert", text)
        sizes.append((tmp_path / "advice.json").stat().st_size)
    assert len(set(sizes)) == 1
    assert advice(bridge)["lines"][-1]["text"] == "short again"
