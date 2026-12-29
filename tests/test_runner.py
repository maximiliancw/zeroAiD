import json
from concurrent.futures import Future

from httpx2 import Request
from openai import APITimeoutError
from snapshots import attack_event, snap

from zeroaid.cli import CANNOT_ANSWER, UNAVAILABLE, Runner
from zeroaid.config import Config
from zeroaid.voice import SpeechQueue

UNAVAILABLE_CHAT = UNAVAILABLE.replace(". ", ".\n")  # chat shows one sentence per line


class Held:
    """Collect submitted work, to run it when the test says so: a slow worker."""

    def __init__(self):
        self.jobs = []

    def submit(self, fn, *args):
        future = Future()
        self.jobs.append((fn, args, future))
        return future

    def run(self):
        while self.jobs:
            fn, args, future = self.jobs.pop(0)
            future.set_result(fn(*args))


class Immediate(Held):
    """Run submitted work at once, so tests see its effects synchronously."""

    def submit(self, fn, *args):
        future = super().submit(fn, *args)
        self.run()
        return future


class FakeAdvisor:
    def __init__(self, fail=False):
        self.fail, self.tips, self.recent = fail, 0, []
        self.reports = []

    def reset(self):
        self.recent.clear()
        self.plan = None

    def tip(self, report, game_time, wanted=lambda: True):
        if self.fail:
            raise RuntimeError("down")
        self.tips += 1
        self.reports.append(report)
        return "Build a barracks." if wanted() else None  # as Advisor: unwanted, so unsaid

    def brief(self, civ, bonuses, techs, game_time):
        self.briefs = getattr(self, "briefs", []) + [civ]
        self.brief_techs = getattr(self, "brief_techs", []) + [techs]
        return "Our people mine well, Your Highness."

    def answer(self, question, report, game_time):
        if self.fail:
            raise RuntimeError("down")
        yield "Build houses."
        yield "You are capped."


class FlakyAdvisor(FakeAdvisor):
    """The first call times out; every later call behaves like FakeAdvisor."""

    def __init__(self):
        super().__init__()
        self.calls = 0

    def _time_out_once(self):
        self.calls += 1
        if self.calls == 1:
            raise APITimeoutError(request=Request("POST", "http://llm"))

    def tip(self, report, game_time, wanted=lambda: True):
        self._time_out_once()
        return super().tip(report, game_time, wanted)

    def answer(self, question, report, game_time):
        self._time_out_once()
        yield from super().answer(question, report, game_time)


class TimeoutAdvisor(FakeAdvisor):
    """Every answer times out: the endpoint is unreachable, not merely flaky."""

    def __init__(self):
        super().__init__()
        self.calls = 0

    def answer(self, question, report, game_time):
        self.calls += 1
        raise APITimeoutError(request=Request("POST", "http://llm"))


class DroppedAdvisor(FakeAdvisor):
    """The stream drops after its first sentence: a retry would say it twice."""

    def __init__(self):
        super().__init__()
        self.calls = 0

    def answer(self, question, report, game_time):
        self.calls += 1
        yield "Build houses."
        raise APITimeoutError(request=Request("POST", "http://llm"))


class SilentAdvisor(FakeAdvisor):
    def answer(self, question, report, game_time):
        return iter(())


def runner(tmp_path, advisor, **cfg_extra):
    cfg = Config.model_validate(
        {"voice": False, "game_dir": str(tmp_path), "llm": {"base_url": "x", "model": "m"}}
        | cfg_extra
    )
    r = Runner(cfg, advisor=advisor, reviews_dir=tmp_path / "reviews")
    r.pool = Immediate()
    return r


def feed(r, s):
    r.bridge.history.append(s)
    r.on_snapshot(s)


def chat(r):
    path = r.bridge.folder / "advice.json"
    return [(line["kind"], line["text"]) for line in json.loads(path.read_text())["lines"]]


def test_alert_goes_to_chat(tmp_path):
    r = runner(tmp_path, FakeAdvisor())
    feed(r, snap(10, pop=19, popCap=20))
    assert chat(r)[0][0] == "alert"


def test_answer_shows_each_sentence_as_it_is_spoken(tmp_path):
    r = runner(tmp_path, FakeAdvisor())
    r.speech = SpeechQueue()
    feed(r, snap(10))
    r.ask("What now?")
    assert not (r.bridge.folder / "advice.json").exists()  # nothing shown before playback
    for _ in range(2):
        _, _, show = r.speech.get(0)
        show()
    assert chat(r) == [("answer", "Build houses."), ("answer", "You are capped.")]


def test_without_voice_chat_is_posted_at_once(tmp_path):
    r = runner(tmp_path, FakeAdvisor())
    feed(r, snap(10))
    r.ask("What now?")
    assert chat(r) == [("answer", "Build houses."), ("answer", "You are capped.")]


def test_failing_advisor_says_unavailable_once_and_alerts_continue(tmp_path):
    r = runner(tmp_path, FakeAdvisor(fail=True))
    feed(r, snap(10))
    r.ask("What now?")
    r.ask("And now?")
    feed(r, snap(12, pop=19, popCap=20))
    kinds = chat(r)
    assert kinds.count(("answer", UNAVAILABLE_CHAT)) == 1
    assert kinds[-1][0] == "alert"


def test_a_failed_tip_is_silent_but_a_failed_question_is_not(tmp_path):
    r = runner(tmp_path, FakeAdvisor(fail=True))
    feed(r, snap(0))
    feed(r, snap(180))  # the tip slot comes due and the call fails
    assert not (r.bridge.folder / "advice.json").exists()
    r.ask("What now?")
    assert chat(r) == [("answer", UNAVAILABLE_CHAT)]


def test_a_timed_out_answer_is_retried_once(tmp_path):
    advisor = FlakyAdvisor()
    r = runner(tmp_path, advisor)
    feed(r, snap(10))
    r.ask("What now?")
    assert advisor.calls == 2
    assert chat(r) == [("answer", "Build houses."), ("answer", "You are capped.")]


def test_a_stream_that_drops_midway_is_not_replayed(tmp_path):
    advisor = DroppedAdvisor()
    r = runner(tmp_path, advisor)
    feed(r, snap(10))
    r.ask("What now?")
    assert advisor.calls == 1, "nothing was asked twice, so nothing was said twice"
    assert chat(r) == [("answer", "Build houses.")]


def test_an_empty_answer_is_told_to_the_player(tmp_path):
    r = runner(tmp_path, SilentAdvisor())
    r.speech = SpeechQueue()
    feed(r, snap(10))
    r.ask("What now?")
    assert r.speech.get(0)[1] == CANNOT_ANSWER


def test_a_timed_out_tip_is_not_retried(tmp_path):
    advisor = FlakyAdvisor()
    r = runner(tmp_path, advisor)
    feed(r, snap(0))
    feed(r, snap(180))  # the tip slot comes due and the call times out
    assert advisor.calls == 1
    assert not (r.bridge.folder / "advice.json").exists()


def test_a_question_that_always_times_out_gives_up_after_one_retry(tmp_path):
    advisor = TimeoutAdvisor()
    r = runner(tmp_path, advisor)
    feed(r, snap(10))
    r.ask("What now?")  # must return: an endless retry would recurse until RecursionError
    assert advisor.calls == 2
    assert chat(r) == [("answer", UNAVAILABLE_CHAT)]


def test_tip_prompt_sees_more_than_the_last_few_alerts(tmp_path):
    advisor = FakeAdvisor()
    r = runner(tmp_path, advisor)
    feed(r, snap(0))  # a new match clears the memory
    r.recent.extend((float(i), f"alert number {i}") for i in range(12))
    assert len(r.recent) == 12
    feed(r, snap(180))
    assert "alert number 0" in advisor.reports[0]


def test_tips_follow_interval_and_signature(tmp_path):
    advisor = FakeAdvisor()
    r = runner(tmp_path, advisor)
    feed(r, snap(0))
    feed(r, snap(180))
    feed(r, snap(360))
    assert advisor.tips == 1
    feed(r, snap(540, phase="town"))
    assert advisor.tips == 2


def test_no_tip_right_after_an_alert(tmp_path):
    advisor = FakeAdvisor()
    r = runner(tmp_path, advisor)
    attack = attack_event(1, 180.0)
    feed(r, snap(0))
    feed(r, snap(180, events=[attack]))  # the tip slot is due, but the alert just spoke
    assert [kind for kind, _ in chat(r)] == ["alert"]
    assert advisor.tips == 0
    feed(r, snap(211))  # the quiet window has passed: the tip is offered again
    assert advisor.tips == 1


def test_new_match_clears_the_alert_quiet_window(tmp_path):
    advisor = FakeAdvisor()
    r = runner(tmp_path, advisor)
    feed(r, snap(900, pop=19, popCap=20, popMax=200))  # a housing alert late in match 1
    feed(r, snap(5, match=2))  # a new match starts at 0:05
    feed(r, snap(185, match=2, pop=15, popCap=20))  # tip slot due, the world changed
    assert advisor.tips == 1


def test_new_match_resets_alerts(tmp_path):
    r = runner(tmp_path, FakeAdvisor())
    attack = attack_event(1, 5.0)
    feed(r, snap(5, events=[attack]))
    r.advisor.plan = "town phase | by 12:00 | barracks"
    feed(r, snap(6, match=2, events=[attack]))
    assert r.advisor.plan is None
    assert [kind for kind, _ in chat(r)] == ["alert"]
    assert r.bridge.history[-1]["match"] == 2
    assert len(r.alerts._last) == 1


def test_render_failure_in_ask_is_reported_not_swallowed(tmp_path, monkeypatch):
    r = runner(tmp_path, FakeAdvisor())
    feed(r, snap(10))

    def broken(*args):
        raise RuntimeError("deque mutated during iteration")

    monkeypatch.setattr("zeroaid.digest.render", broken)
    r.ask("What now?")
    assert chat(r) == [("answer", UNAVAILABLE_CHAT)]


def test_every_question_gets_a_spoken_reply_while_llm_is_down(tmp_path):
    r = runner(tmp_path, FakeAdvisor(fail=True))
    r.speech = SpeechQueue()
    feed(r, snap(10))
    r.ask("What now?")
    r.ask("And now?")
    spoken = [r.speech.get(0)[1] for _ in range(2)]  # chat=False: no show callback
    assert spoken == [UNAVAILABLE, CANNOT_ANSWER]


class FakeVoice:
    def __init__(self):
        self.calls = []

    def start_recording(self):
        self.calls.append("start")

    def stop_recording(self):
        self.calls.append("stop")


def test_talk_key_drives_recording(tmp_path):
    r = runner(tmp_path, FakeAdvisor())
    r.voice = FakeVoice()
    r.on_talk(True, 0.0)
    r.on_talk(None, 1.0)
    r.on_talk(True, 1.5)
    r.on_talk(False, 2.0)
    r.on_talk(False, 2.5)
    assert r.voice.calls == ["start", "stop"]


def test_recording_stops_when_release_is_lost(tmp_path):
    r = runner(tmp_path, FakeAdvisor())
    r.voice = FakeVoice()
    r.on_talk(True, 0.0)
    r.on_talk(None, 10.0)
    r.on_talk(None, 15.1)
    assert r.voice.calls == ["start", "stop"]


def test_civ_brief_once_per_match_and_only_with_bonuses(tmp_path):
    adv = FakeAdvisor()
    r = runner(tmp_path, adv)
    feed(r, snap(1))  # a snapshot without civBonuses
    assert not hasattr(adv, "briefs")
    bonuses = [{"name": "Silver Owls", "description": "x"}]
    feed(r, snap(2, match=2, civBonuses=bonuses))
    feed(r, snap(4, match=2, civBonuses=bonuses))
    assert adv.briefs == ["athen"]
    assert adv.brief_techs == [[]], "a snapshot without civTechs briefs from the bonuses alone"
    assert ("answer", "Our people mine well, Your Highness.") in chat(r)
    off = FakeAdvisor()
    feed(runner(tmp_path, off, civ_brief=False), snap(2, match=3, civBonuses=bonuses))
    assert not hasattr(off, "briefs")


def test_civ_brief_carries_the_civs_own_technologies(tmp_path):
    adv = FakeAdvisor()
    techs = [{"name": "Triple Walls", "tooltip": "City Walls +200% health."}]
    feed(
        runner(tmp_path, adv),
        snap(2, civ="cart", civBonuses=[{"name": "x", "description": "y"}], civTechs=techs),
    )
    assert adv.brief_techs == [techs]


def test_new_match_drops_lines_queued_in_the_old_one(tmp_path):
    r = runner(tmp_path, FakeAdvisor())
    r.speech = SpeechQueue()
    feed(r, snap(10, pop=19, popCap=20))
    feed(r, snap(5, match=2))
    assert r.speech.get(0) is None


def test_no_civ_brief_when_joining_a_running_match(tmp_path):
    adv = FakeAdvisor()
    feed(runner(tmp_path, adv), snap(300, civBonuses=[{"name": "Silver Owls", "description": "x"}]))
    assert not hasattr(adv, "briefs")


def test_loop_writes_the_review_when_the_match_goes_stale(tmp_path):
    import math

    class StaleBridge:
        last_write = -math.inf

        def __init__(self):
            self.snaps = [snap(0), snap(600, pop=40, popCap=60)]
            self.states = ["ok", "stale"]

        def poll(self):
            return self.snaps.pop(0) if self.snaps else None

        def status(self):
            return self.states.pop(0) if self.states else "stale"

        def post(self, kind, text):
            pass

        def talk(self):
            return None

    cfg = Config.model_validate(
        {"voice": False, "game_dir": str(tmp_path), "llm": {"base_url": "x", "model": "m"}}
    )
    r = Runner(cfg, advisor=FakeAdvisor(), bridge=StaleBridge(), reviews_dir=tmp_path / "reviews")
    r.pool = Immediate()
    r.loop(idle_exit=0.2)
    text = (tmp_path / "reviews/1.md").read_text()
    assert "The population never reached Petra's 150-unit mark (40 at best)" in text


def test_the_advisor_log_follows_the_config_in_use(tmp_path):
    assert runner(tmp_path, None).advisor.log_path == tmp_path / "advisor.jsonl"


def test_a_review_that_fails_does_not_silence_alerts(tmp_path, monkeypatch):
    r = runner(tmp_path, FakeAdvisor())
    monkeypatch.setattr(r.review, "add", lambda snap: 1 / 0)
    attack = attack_event(1, 5.0)
    feed(r, snap(5, events=[attack]))
    assert [kind for kind, _ in chat(r)] == ["alert"]


def test_coach_mode_tips_twice_as_often(tmp_path):
    adv = FakeAdvisor()
    r = runner(tmp_path, adv, mode="coach")
    feed(r, snap(0))
    feed(r, snap(89, pop=15))
    assert adv.tips == 0
    feed(r, snap(90, pop=16))  # a changed world, and no housing alert to quiet the tip
    assert adv.tips == 1


def test_runner_gives_the_advisor_the_configured_mode(tmp_path):
    cfg = Config.model_validate(
        {
            "voice": False,
            "game_dir": str(tmp_path),
            "mode": "coach",
            "llm": {"base_url": "http://localhost:9/v1", "model": "m"},
        }
    )
    r = Runner(cfg, reviews_dir=tmp_path / "reviews")
    assert r.advisor.mode == "coach"
    feed(r, snap(0))
    assert r.next_tip == 90


def test_the_tip_report_carries_the_keys_the_mod_reported(tmp_path):
    """The keys come from the game, which maps its scancodes to the player's layout: the report
    must carry what the snapshot says, not a guess."""
    adv = FakeAdvisor()
    r = runner(tmp_path, adv)
    feed(r, snap(0, hotkeys={"backtowork": "Z", "idleworker": ","}))
    feed(r, snap(200, idle={"workers": 12, "military": 0}, hotkeys={"backtowork": "Z"}))
    assert "## Shortcuts" in adv.reports[-1]
    assert "- Z: send the selected units back to their last task" in adv.reports[-1]
    assert "Town bell" in adv.reports[-1]


def test_a_snapshot_without_hotkeys_names_no_key(tmp_path):
    """An older mod sends none: naming a key we cannot verify would be a guess."""
    adv = FakeAdvisor()
    r = runner(tmp_path, adv)
    feed(r, snap(0))
    feed(r, snap(200, idle={"workers": 12, "military": 0}))
    assert "Town bell" in adv.reports[-1]
    assert "- Y:" not in adv.reports[-1]


def test_the_tip_prompt_ages_alerts_out_and_gives_their_time(tmp_path):
    advisor = FakeAdvisor()
    r = runner(tmp_path, advisor)
    feed(r, snap(0))
    feed(r, snap(10, pop=19, popCap=20))
    alert = r.recent[0][1]
    feed(r, snap(200, pop=15))
    assert f"- [0:10] {alert}" in advisor.reports[-1]
    feed(r, snap(560, phase="town"))  # more than ALERT_MEMORY later
    assert alert not in advisor.reports[-1]


def test_one_tip_at_a_time_and_a_late_one_is_dropped(tmp_path):
    advisor = FakeAdvisor()
    r = runner(tmp_path, advisor)
    r.pool = Held()
    feed(r, snap(0))
    feed(r, snap(180))
    feed(r, snap(360, phase="town"))  # due, but the first tip has not come back
    assert len(r.pool.jobs) == 1
    feed(r, snap(400, phase="town"))
    r.pool.run()  # it comes back 220 game seconds late
    assert advisor.tips == 1 and not (r.bridge.folder / "advice.json").exists()
    feed(r, snap(580, phase="castle"))  # the slot is free again
    assert len(r.pool.jobs) == 1


def test_work_from_the_previous_match_is_not_posted_into_the_next(tmp_path):
    bonuses = [{"name": "Silver Owls", "description": "x"}]
    r = runner(tmp_path, FakeAdvisor())
    r.pool = Held()
    feed(r, snap(2, civBonuses=bonuses))
    feed(r, snap(5, match=2))
    r.pool.run()  # the brief of match 1 arrives in match 2
    assert not (r.bridge.folder / "advice.json").exists()


def test_an_answer_is_cut_off_when_a_new_match_begins_while_it_streams(tmp_path):
    class Switching(FakeAdvisor):
        def answer(self, question, report, game_time):
            yield "Build houses."
            r.match = 3  # the main thread starts a new match while the answer streams
            yield "You are capped."

    r = runner(tmp_path / "ask", Switching())
    feed(r, snap(10))
    r.ask("What now?")
    assert chat(r) == [("answer", "Build houses.")]


def test_a_failing_poll_or_review_does_not_end_the_loop(tmp_path, monkeypatch):
    r = runner(tmp_path, FakeAdvisor())
    polls = []

    def poll():
        polls.append(1)
        raise ValueError("bad snapshot")

    monkeypatch.setattr(r.bridge, "poll", poll)
    r.loop(idle_exit=0.3)  # returns by itself: the failure did not kill it
    assert len(polls) >= 2
    monkeypatch.setattr(r.review, "finish", lambda: 1 / 0)
    r.finish_review()


def test_a_stream_that_drops_mid_read_is_retried_like_a_timeout(tmp_path):
    """The SDK wraps only the request: a read timeout while streaming is a raw httpx2 error."""
    import httpx2

    class MidStreamDrop(FakeAdvisor):
        calls = 0

        def answer(self, question, report, game_time):
            self.calls += 1
            if self.calls == 1:
                raise httpx2.ReadTimeout("timed out")
            yield from super().answer(question, report, game_time)

    advisor = MidStreamDrop()
    r = runner(tmp_path, advisor)
    feed(r, snap(10))
    r.ask("What now?")
    assert advisor.calls == 2
    assert [kind for kind, _ in chat(r)] == ["answer", "answer"]


def test_a_pause_renders_the_review_on_the_pool_not_the_polling_thread(tmp_path):
    import math

    class StaleBridge:
        last_write = -math.inf

        def __init__(self):
            self.snaps = [snap(0), snap(600, pop=40, popCap=60)]
            self.states = ["ok", "stale"]

        def poll(self):
            return self.snaps.pop(0) if self.snaps else None

        def status(self):
            return self.states.pop(0) if self.states else "stale"

        def post(self, kind, text):
            pass

        def talk(self):
            return None

    cfg = Config.model_validate(
        {"voice": False, "game_dir": str(tmp_path), "llm": {"base_url": "x", "model": "m"}}
    )
    r = Runner(cfg, advisor=FakeAdvisor(), bridge=StaleBridge(), reviews_dir=tmp_path / "reviews")
    r.pool = Held()
    r.loop(idle_exit=0.2)
    assert not (tmp_path / "reviews/1.md").exists()
    r.pool.run()
    assert (tmp_path / "reviews/1.md").exists()
