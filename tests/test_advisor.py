import json
from types import SimpleNamespace

from openai import Omit

from zeroaid.advisor import (
    BRIEF_SYSTEM,
    PLAN_REQUEST,
    RECENT_CHARS,
    SYSTEM,
    Advisor,
    visible,
)
from zeroaid.config import Endpoint
from zeroaid.modes import MODES

ENDPOINT = Endpoint(base_url="http://localhost/v1", model="m")


class FakeCompletions:
    def __init__(self, chunks=(), content=""):
        self.chunks, self.content, self.calls = chunks, content, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get("stream"):
            return iter(
                SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=c))])
                for c in self.chunks
            )
        message = SimpleNamespace(content=self.content)
        usage = SimpleNamespace(prompt_tokens=100, completion_tokens=7)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def advisor(tmp_path, tip_timeout=None, **fake):
    completions = FakeCompletions(**fake)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    adv = Advisor(ENDPOINT, 15, tmp_path / "log.jsonl", client=client, tip_timeout=tip_timeout)
    return adv, completions


def logged(tmp_path):
    return [json.loads(line) for line in (tmp_path / "log.jsonl").read_text().splitlines()]


def test_visible_strips_think_blocks():
    assert visible("<think>plan</think>\n\nBuild houses.") == "Build houses."
    assert visible("<think>still thinking") == ""


def test_answer_streams_sentences_across_chunks(tmp_path):
    adv, fake = advisor(
        tmp_path, chunks=["Build two ho", "uses. You are", " capped! Then", " scout"]
    )
    assert list(adv.answer("What now?", "# report", 61.0)) == [
        "Build two houses.",
        "You are capped!",
        "Then scout",
    ]
    messages = fake.calls[0]["messages"]
    assert messages[0]["content"].startswith(SYSTEM)
    assert MODES["advisor"].answer_rule in messages[0]["content"]
    assert "# report" in messages[1]["content"] and "What now?" in messages[1]["content"]
    [entry] = logged(tmp_path)
    assert entry["kind"] == "answer" and entry["question"] == "What now?"


def test_answer_never_speaks_think_blocks(tmp_path):
    adv, _ = advisor(tmp_path, chunks=["<think>The player", " is capped.</think>", "Build houses."])
    assert list(adv.answer("?", "# r", 1.0)) == ["Build houses."]


def test_a_tip_the_caller_no_longer_wants_is_not_remembered_or_logged(tmp_path):
    adv, _ = advisor(tmp_path, content="Scout the north.")
    assert adv.tip("# r", 1.0, wanted=lambda: False) is None
    assert not adv.recent and not (tmp_path / "log.jsonl").exists()


def test_tip_none_and_think(tmp_path):
    assert advisor(tmp_path, content="NONE")[0].tip("# r", 1.0) is None
    assert advisor(tmp_path, content="None.")[0].tip("# r", 1.0) is None
    adv, _ = advisor(tmp_path, content="<think>hmm</think>Scout the north.")
    assert adv.tip("# r", 1.0) == "Scout the north."
    entries = logged(tmp_path)
    assert [e["none"] for e in entries] == [True, True, False]
    assert entries[-1]["tokens_in"] == 100


def test_visible_drops_reasoning_without_opening_tag():
    assert (
        visible("The user wants houses. </think>\n\nYour Highness, build a house.")
        == "Your Highness, build a house."
    )


def test_a_leaked_think_block_holds_speech_without_the_reasoning_flag(tmp_path):
    # The endpoint is not configured for reasoning, but the server leaks a block anyway. The
    # preamble is already spoken by then; what matters is that the answer is not cut short.
    adv, _ = advisor(
        tmp_path, chunks=["Let me think. ", "<think>", "hmm", "</think>", "Build houses now."]
    )
    assert list(adv.answer("?", "# r", 1.0)) == ["Let me think.", "Build houses now."]


def test_reasoning_endpoint_holds_speech_until_think_closes(tmp_path):
    completions = FakeCompletions(
        chunks=["Let me think. The player", " is capped. </think>", "Build houses."]
    )
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    endpoint = Endpoint(base_url="http://localhost/v1", model="m", reasoning=True)
    adv = Advisor(endpoint, 15, tmp_path / "log.jsonl", client=client)
    assert list(adv.answer("?", "# r", 1.0)) == ["Build houses."]


def test_effort_per_request_kind(tmp_path):
    endpoint = ENDPOINT.model_copy(update={"answer_effort": "low", "tip_effort": "off"})
    completions = FakeCompletions(chunks=["Build a house."], content="Scout.")
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    adv = Advisor(endpoint, 15, tmp_path / "log.jsonl", client=client)
    list(adv.answer("What now?", "digest", 60))
    adv.tip("digest", 60)
    answer, tip = (c["extra_body"] for c in completions.calls)
    assert answer == {"thinking": {"type": "enabled"}, "reasoning_effort": "low"}
    assert tip == {"thinking": {"type": "disabled"}}
    assert advisor(tmp_path)[0].tip_extra == {}  # unset: server default, nothing sent


def test_recent_conversation_is_sent_with_the_next_request(tmp_path):
    adv, completions = advisor(tmp_path, chunks=["Build a house."], content="Scout west.")
    list(adv.answer("I just queued a house.", "digest", 125))
    adv.tip("digest", 130)
    list(adv.answer("What now?", "digest", 140))
    prompt = completions.calls[-1]["messages"][1]["content"]
    assert "[2:05] Player: I just queued a house.\nYou: Build a house." in prompt
    assert "You (tip): Scout west." in prompt
    assert prompt.endswith("The player asks: What now?")


def test_tips_get_their_own_timeout(tmp_path):
    """One client; a tip passes its longer timeout per request, an answer uses the client's."""
    adv, completions = advisor(tmp_path, chunks=["Yes."], content="Scout.", tip_timeout=40)
    adv.tip("# r", 1.0)
    list(adv.answer("Ready?", "# r", 2.0))
    assert completions.calls[0]["timeout"] == 40
    assert "timeout" not in completions.calls[1]


def test_system_prompt_requires_affordable_options():
    assert "marked affordable" in SYSTEM


BONUSES = [
    {"name": "Silver Owls", "description": "Workers +10% metal gather rate per phase advance."}
]

TECHS = [{"name": "Athenian Long Walls", "tooltip": "Build Walls in own or neutral territory."}]


def test_brief_uses_only_the_given_bonuses_and_is_remembered(tmp_path):
    adv, completions = advisor(tmp_path, content="We mine metal faster each phase, Your Highness.")
    assert adv.brief("athen", BONUSES, TECHS, 0.0) == (
        "We mine metal faster each phase, Your Highness."
    )
    prompt = completions.calls[0]["messages"][1]["content"]
    assert "Silver Owls: Workers +10% metal gather rate per phase advance." in prompt
    assert "Athenian Long Walls: Build Walls in own or neutral territory." in prompt
    assert "only" in prompt.lower()
    assert "You (brief)" in adv._recent()


def test_brief_without_techs_still_speaks_the_bonuses(tmp_path):
    """An older mod sends no civTechs: the brief must not turn into an empty prompt."""
    adv, completions = advisor(tmp_path, content="We mine metal, Your Highness.")
    adv.brief("athen", BONUSES, [], 0.0)
    prompt = completions.calls[0]["messages"][1]["content"]
    assert "Silver Owls" in prompt
    assert "Technology" not in prompt


def test_each_mode_gets_its_own_prompt_and_tip_request(tmp_path):
    for mode in ("advisor", "coach", "teacher"):
        completions = FakeCompletions(chunks=["Build houses."], content="Build houses.")
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        adv = Advisor(ENDPOINT, 15, tmp_path / "log.jsonl", client=client, mode=mode)
        list(adv.answer("?", "# r", 1.0))
        assert MODES[mode].answer_rule in completions.calls[0]["messages"][0]["content"]
        adv.tip("# r", 2.0)
        assert MODES[mode].tip_request in completions.calls[-1]["messages"][1]["content"]
        assert logged(tmp_path)[-1]["mode"] == mode


def test_the_prompt_lets_a_tip_name_a_shortcut_without_inventing_one():
    """The key must ride in the one recommendation sentence, and only from the report's list."""
    from zeroaid.advisor import SYSTEM

    assert "Never invent a key" in SYSTEM
    assert "Shortcuts list" in SYSTEM
    assert "one sentence" in SYSTEM and "one clause" not in SYSTEM


def test_the_prompt_makes_a_repeat_sound_like_one():
    """The advisor asked for the Market three times in the same words; by the third the player
    had tuned the voice out."""
    from zeroaid.advisor import SYSTEM

    assert "repeat" in SYSTEM and "what the delay has cost" in SYSTEM


def test_the_prompt_forbids_trading_the_army_for_a_phase_advance():
    """The advisor told the player to stop training soldiers to save wood for the town phase,
    against an AI that rushes at 16:30. That advice lost the match."""
    from zeroaid.advisor import SYSTEM

    assert "Never advise holding back soldiers" in SYSTEM
    assert "whether or not we have aged" in SYSTEM
    # The threshold itself is in the report's "not yet allowed" slot, computed by the same rule
    # as the phase alert, so the prompt only has to obey that slot.
    assert "soldiers included" in SYSTEM


def test_the_prompt_turns_the_shadow_line_into_tips():
    from zeroaid.advisor import SYSTEM

    assert '"Petra in our place would already have" line' in SYSTEM
    assert "closes one of those gaps" in SYSTEM and "never retreat" in SYSTEM


def test_none_is_a_whole_reply_in_any_markdown_and_a_tip_may_start_with_none(tmp_path):
    for reply in ("**NONE**", '"NONE"', "`none`"):
        assert advisor(tmp_path, content=reply)[0].tip("# r", 1.0) is None
    for reply in ("None of the barracks is training, queue spearmen.", "Nonetheless, build."):
        assert advisor(tmp_path, content=reply)[0].tip("# r", 1.0) == reply


def test_a_decorated_plan_line_is_stored_clean_and_leaves_speech_whole(tmp_path):
    for plan_line in ("**PLAN:** town | by 9:00 | a; b", "`PLAN: town | by 9:00 | a; b`"):
        adv, _ = advisor(tmp_path, content=f"Build a house.\n{plan_line}")
        assert adv.tip("# r", 1.0) == "Build a house."
        assert adv.plan == "town | by 9:00 | a; b"


def test_tip_keeps_the_plan_line_out_of_speech_and_in_the_next_prompt(tmp_path):
    adv, fake = advisor(
        tmp_path, content="Build a barracks now.\nPLAN: town phase | by 12:00 | barracks; 10 women"
    )
    assert adv.tip("# r", 1.0) == "Build a barracks now."
    assert adv.plan == "town phase | by 12:00 | barracks; 10 women"
    assert "PLAN" in fake.calls[0]["messages"][1]["content"]  # the tip request asks for it
    assert "## Plan" not in fake.calls[0]["messages"][1]["content"]  # no plan, no block
    list(adv.answer("What now?", "# r", 2.0))
    assert (
        "## Plan\ntown phase | by 12:00 | barracks; 10 women"
        in (fake.calls[1]["messages"][1]["content"])
    )
    assert logged(tmp_path)[0]["plan"] == "town phase | by 12:00 | barracks; 10 women"


def test_tip_none_still_updates_the_plan_and_a_missing_line_keeps_it(tmp_path):
    adv, fake = advisor(tmp_path, content="NONE\nPLAN: rams | by 16:00 | workshop")
    assert adv.tip("# r", 1.0) is None
    assert adv.plan == "rams | by 16:00 | workshop"
    fake.content = "Scout the north."  # no PLAN line: the plan stays
    assert adv.tip("# r", 2.0) == "Scout the north."
    assert adv.plan == "rams | by 16:00 | workshop"
    fake.content = "Keep going.\nPLAN:"  # an empty line keeps it too
    assert adv.tip("# r", 3.0) == "Keep going."
    assert adv.plan == "rams | by 16:00 | workshop"


def test_plan_on_the_same_line_stays_out_of_speech_and_the_last_plan_wins(tmp_path):
    adv, _ = advisor(
        tmp_path, content="Build a barracks. PLAN: a | by 1:00 | b\nPLAN: c | by 2:00 | d"
    )
    assert adv.tip("# r", 1.0) == "Build a barracks."
    assert adv.plan == "c | by 2:00 | d"


def test_a_tip_in_flight_across_reset_does_not_write_the_old_plan(tmp_path):
    adv, fake = advisor(tmp_path, content="Go.\nPLAN: old | by 1:00 | x")
    create = fake.create
    fake.create = lambda **kw: (adv.reset(), create(**kw))[1]
    assert adv.tip("# r", 1.0) is None  # the new match must not hear the old one's tip
    assert adv.plan is None and not adv.recent
    assert logged(tmp_path)[-1]["none"] is True


def test_the_prompt_forbids_the_phase_while_the_report_marks_it_blocked():
    assert 'Never recommend the phase while the report marks it "not yet allowed"' in SYSTEM


def test_the_plan_request_wants_a_checkable_goal():
    assert "never an ongoing duty" in PLAN_REQUEST


def test_the_word_thinking_in_an_ordinary_reply_does_not_hold_speech(tmp_path):
    adv, _ = advisor(tmp_path, chunks=["Keep thinking about wood. ", "Then build a house."])
    stream = adv.answer("?", "# r", 1.0)
    assert next(stream) == "Keep thinking about wood."  # spoken before the stream ends
    assert list(stream) == ["Then build a house."]


def test_plan_inside_a_sentence_is_prose_not_the_marker(tmp_path):
    adv, _ = advisor(tmp_path, content="Our PLAN: hold the wall is sound, Your Highness.")
    assert adv.tip("# r", 1.0) == "Our PLAN: hold the wall is sound, Your Highness."
    assert adv.plan is None


def test_an_exchange_is_one_recent_entry_so_rotation_cannot_orphan_an_answer(tmp_path):
    adv, _ = advisor(tmp_path, chunks=["Build a house."])
    for i in range(9):
        list(adv.answer(f"q{i}", "# r", float(i)))
    assert len(adv.recent) == 8
    assert all("Player:" in e and "\nYou:" in e for e in adv.recent)
    assert adv.recent[0].startswith("[0:01] Player: q1")


def test_a_long_answer_is_cut_in_the_recent_conversation(tmp_path):
    adv, _ = advisor(tmp_path, chunks=["Word " * 400 + "end."])
    list(adv.answer("?", "# r", 1.0))
    assert len(adv.recent[0]) == RECENT_CHARS


def test_an_answer_or_brief_in_flight_across_reset_is_not_remembered(tmp_path):
    adv, fake = advisor(tmp_path, chunks=["Build a house."], content="We mine metal.")
    stream = adv.answer("?", "# r", 1.0)
    assert next(stream) == "Build a house."
    adv.reset()  # the new match starts while the old answer is still streaming
    assert list(stream) == []
    assert not adv.recent
    create = fake.create
    fake.create = lambda **kw: (adv.reset(), create(**kw))[1]
    assert adv.brief("athen", BONUSES, [], 0.0) == "We mine metal."
    assert not adv.recent


def test_the_brief_has_its_own_system_prompt_without_the_answer_rules(tmp_path):
    adv, fake = advisor(tmp_path, content="We mine metal.")
    adv.brief("athen", BONUSES, TECHS, 0.0)
    system = fake.calls[0]["messages"][0]["content"]
    assert system == BRIEF_SYSTEM
    assert "Options" not in system and "recommendation" not in system
    assert "three short sentences" not in system
    assert "recommendation" not in fake.calls[0]["messages"][1]["content"]


def test_a_factual_question_gets_no_unrequested_recommendation():
    assert "A factual question gets the fact" in SYSTEM


def test_a_configured_cap_goes_on_every_request_and_none_sends_nothing(tmp_path):
    adv, completions = advisor(tmp_path, chunks=["Yes."], content="Scout.")
    list(adv.answer("Houses?", "# Match", 10.0))
    adv.tip("# Match", 20.0)
    assert all(isinstance(c["max_tokens"], Omit) for c in completions.calls)  # the SDK drops it
    capped = Endpoint(base_url="http://localhost/v1", model="m", max_tokens=4096)
    Advisor(capped, 15, tmp_path / "log.jsonl", client=adv.client).tip("# Match", 30.0)
    assert completions.calls[-1]["max_tokens"] == 4096
