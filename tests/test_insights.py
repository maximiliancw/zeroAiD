"""Each insight rule fires on crafted matches with its numbers in the evidence, and stays silent
without enough of them."""

from datetime import datetime, timedelta

import pytest
from hubdata import ENEMIES, stats, write_history

from zeroaid.commands import Stats
from zeroaid.hub import insights as rules
from zeroaid.hub.history import Match, advice_log, load
from zeroaid.hub.insights import MIN_MATCHES, Insight, insights

NOW = datetime(2026, 12, 25, 12, 0)


def make(
    n: int,
    *,
    pop5: int | None = 60,
    pop10: int | None = 120,
    town: float | None = 480.0,
    end: float = 900.0,
    civ: str = "athen",
    level: int = 3,
    loss: tuple[float, int] | None = None,
    stat: Stats | None = None,
    tips: tuple[str, ...] = (),
    ago: float | None = None,
) -> Match:
    """A match of crafted checkpoints; `ago` days before NOW, else spaced a day apart by `n`."""
    pops = {0: 10, 480: ((pop5 or 0) + (pop10 or 0)) // 2, end: (pop10 or 0) + 10}
    pops |= {300: pop5} if pop5 is not None else {}
    pops |= {600: pop10} if pop10 is not None else {}
    if loss:  # a fall of `size` units in the minute after `at`
        at, size = loss
        end = at + 300
        pops |= {at: 200, at + 60: 200 - size, end: 200}
    if town is not None:
        pops[town] = pops.get(town, 100)
    samples = [
        {
            "time": float(t),
            "pop": p,
            "popCap": 300,
            "workers": 5,
            "phase": "town" if town is not None and t >= town else "village",
            "civ": civ,
            "popMax": 300,
            "enemies": [ENEMIES[0] | {"difficulty": level}],
        }
        for t, p in sorted(pops.items())
        if t <= end
    ]
    start = NOW - timedelta(days=ago if ago is not None else n)
    given = [{"at": 0, "kind": "tip", "none": False, "text": t, "game_time": 1.0} for t in tips]
    return Match(int(start.timestamp() * 1000), samples, None, stat, given)


def lots(count: int, **fields) -> list[Match]:
    return [make(n, **fields) for n in range(1, count + 1)]


def test_nothing_is_nothing():
    assert insights([]) == []


@pytest.mark.parametrize("rule", rules.RULES)
def test_every_rule_stays_silent_below_min_matches(rule):
    few = lots(MIN_MATCHES - 1, stat=stats(0), tips=("houses", "wood") * 3, loss=(900, 40))
    assert rule(few) is None
    assert insights(few) == []


def test_a_rule_needs_the_data_it_reads_not_just_matches():
    bare = lots(5, pop5=None, pop10=None, town=None, end=240.0)
    assert [r.__name__ for r in rules.RULES if r(bare)] == ["rhythm"]


@pytest.mark.parametrize(
    ("pop10", "kind"), [(80, "act"), (95, "watch"), (120, "good")], ids=["slipped", "below", "up"]
)
def test_opening_pace_sets_the_recent_matches_against_the_players_earlier_ones(pop10, kind):
    recent, earlier = lots(5, pop5=40, pop10=pop10), lots(2, pop5=30, pop10=100)
    found = rules.opening_pace(recent + earlier)
    assert found and found.kind == kind and found.title == "Opening pace"
    assert f"5:00 40 (earlier 30), 10:00 {pop10} (earlier 100)" in found.evidence
    assert "Petra" not in found.evidence  # the opponent's town mark is not the player's target
    assert ("best 10:00 so far is 120" if kind == "good" else "Get back to 100") in found.advice


def test_opening_pace_without_earlier_matches_asks_to_beat_the_best():
    found = rules.opening_pace(lots(3, pop10=120) + lots(1, pop10=140))
    assert found.kind == "watch" and "Beat your best so far, 140, by 10:00" in found.advice


def test_town_phase_counts_the_matches_that_never_got_there():
    matches = lots(2, town=540.0) + lots(2, town=None, pop10=40, end=900.0)
    found = rules.town_phase(matches)
    assert found and found.kind == "act"
    assert "starts at 9:00 (median)" in found.evidence
    assert "2 of 4 matches never reached" in found.evidence
    assert "as soon as you can afford it: your fastest was 9:00" in found.advice
    never = rules.town_phase(lots(3, town=None, pop10=40, end=900.0))
    assert never.advice.endswith("afford it.")


def test_town_phase_is_slow_against_the_players_own_earlier_matches():
    slower = rules.town_phase(lots(5, town=840.0) + lots(3, town=480.0))
    assert slower.kind == "watch" and "starts at 14:00 (median, earlier 8:00)" in slower.evidence
    assert rules.town_phase(lots(5, town=420.0) + lots(3, town=480.0)).kind == "good"
    assert rules.town_phase(lots(4, town=840.0)).kind == "good"  # nothing of their own to beat
    one_missed = rules.town_phase(lots(5, town=480.0) + lots(1, town=None, pop10=40, end=900.0))
    assert one_missed.kind == "watch"  # below half: a look, not an act


def test_town_phase_ignores_short_matches_and_matches_that_began_in_town():
    short = lots(3, town=None, end=420.0, pop10=None)
    assert rules.town_phase(short) is None
    assert rules.town_phase(lots(3, town=0.0)) is None  # started in town: no change seen


def test_drops_name_the_minute_to_have_an_army_and_petras_rush():
    matches = lots(3, loss=(900, 40)) + lots(1)
    found = rules.drops(matches)
    assert found and found.kind == "act" and found.title == "Population drops"
    assert "3 of 4 matches" in found.evidence and "40 at the median" in found.evidence
    assert "from about 15:00" in found.evidence and "lost attack of your own" in found.evidence
    assert "army by 14:00" in found.advice
    assert "a rush of 19-32 units" in found.advice and "Petra (medium, balanced)" in found.advice


def test_drops_that_are_rare_are_a_watch():
    assert rules.drops(lots(3, loss=(900, 40)) + lots(4)).kind == "watch"


def test_command_discipline_flags_the_habits_over_the_thresholds():
    bad = Stats(10.0, 100, 2, (), {}, 10, 1, 3, 1, 1, 200.0, 45.0)
    found = rules.command_discipline([make(n, stat=bad) for n in range(1, 5)])
    assert found and found.kind == "act"
    assert "90% of trains were one unit" in found.evidence
    assert "2% of commands stacked (latest 2%)" in found.evidence
    assert "gather gap" not in found.evidence  # workers gather unordered: a gap is not idleness
    assert "back to work 0:45 after an army move" in found.evidence
    assert found.advice.startswith("Train in batches")  # the page adds its own "Next:"
    for fix in ("batches", "back to work"):
        assert fix in found.advice
    assert "queue orders" not in found.advice  # 2% is their habit, not a slip from their own


def test_command_discipline_praises_good_habits_and_watches_one_bad_one():
    one = Stats(10.0, 100, 30, (), {}, 10, 9, 3, 1, 1, 60.0, 10.0)
    assert rules.command_discipline([make(n, stat=one) for n in range(1, 4)]).kind == "good"
    single = Stats(10.0, 100, 30, (), {}, 10, 1, 3, 1, 1, 60.0, 10.0)
    found = rules.command_discipline([make(n, stat=single) for n in range(1, 4)])
    assert found and found.kind == "watch" and "batches" in found.advice
    assert "30% of commands stacked" in found.evidence


def test_stacking_less_than_in_their_own_earlier_matches_is_the_fix():
    def stacking(queued: int) -> Stats:
        return Stats(10.0, 100, queued, (), {}, 10, 9, 3, 1, 1, 60.0, 10.0)

    lately = [make(n, stat=stacking(10)) for n in range(1, 6)]
    earlier = [make(n, stat=stacking(30)) for n in range(6, 9)]
    found = rules.command_discipline(lately + earlier)
    assert found.kind == "watch" and "lately 10% of commands stacked, earlier 30%" in found.advice
    assert rules.command_discipline(earlier + lately).kind == "good"  # the other way round


def test_advisor_themes_name_the_topics_the_tips_repeat():
    said = ("Build houses now", "Pop cap is close", "more wood", "Barracks first")
    found = rules.advisor_themes(lots(3, tips=said))
    assert found and found.kind == "watch"
    assert "tips on housing (in 3 matches), barracks (in 3 matches), wood (in 3 matches)" in (
        found.evidence
    )
    assert found.advice.startswith("Sort out housing")


def test_advisor_themes_match_whole_words_not_the_middle_of_one():
    found = rules.advisor_themes(lots(3, tips=("The warehouse is full", "Build houses")))
    assert (
        found and "housing (in 3 matches)" in found.evidence and "warehouse" not in found.evidence
    )


def test_advisor_themes_stay_silent_without_a_repeat_or_without_tips():
    assert rules.advisor_themes(lots(2, tips=("Build houses",)) + lots(1, tips=("Hello",))) is None
    assert rules.advisor_themes(lots(5)) is None
    assert rules.advisor_themes([make(n, tips=("food",) * 3) for n in range(1, 3)]) is None


def test_civilisations_rank_the_median_opening_at_the_usual_difficulty():
    matches = lots(3, civ="athen", pop10=140) + lots(4, civ="mace", pop10=100) + lots(2, civ="gaul")
    found = rules.civilisations(matches)
    assert found and found.kind == "good"
    ranked = "at 10:00 at medium: Athenians 140 (3 matches), Macedonians 100 (4 matches)"
    assert ranked in found.evidence
    assert "gaul" not in found.evidence
    assert found.advice.startswith("Athenians opens fastest")


def test_civilisations_need_two_of_them_with_min_matches_at_one_difficulty():
    assert rules.civilisations(lots(4, civ="athen")) is None
    assert rules.civilisations(lots(3, civ="athen") + lots(2, civ="mace")) is None
    harder = lots(3, civ="athen", level=3) + lots(3, civ="mace", level=5)
    assert rules.civilisations(harder) is None  # mace was played against another Petra


def test_difficulty_suggests_the_next_one_once_the_usual_one_is_kept_up():
    found = rules.difficulty(lots(5, pop10=160) + lots(2, pop10=150))
    assert found and found.kind == "good"
    assert "last 5 matches at medium: none resigned" in found.evidence
    assert "10:00 160 (earlier 150)" in found.evidence
    assert found.advice.startswith("Try hard") and "1.25x" in found.advice
    assert rules.difficulty(lots(5, pop10=140) + lots(2, pop10=150)) is None  # slipped
    assert rules.difficulty(lots(5, pop10=160)) is None  # nothing earlier to hold against
    assert rules.difficulty(lots(5, pop10=160, level=5) + lots(2, pop10=150, level=5)) is None


def test_difficulty_reads_the_usual_level_only_and_waits_after_a_resignation():
    kept = lots(5, pop10=160) + lots(2, pop10=150)
    assert rules.difficulty(kept + lots(3, pop10=60, level=4)) is not None  # hard does not count
    resigned = [make(1, pop10=160, stat=stats(1))] + kept[1:]  # hubdata's stats(1) resigned
    assert rules.difficulty(resigned) is None


def test_rhythm_counts_the_last_week_and_month_and_the_longest_break():
    matches = [make(0, ago=a) for a in (1, 3, 10, 40, 41)]
    found = rules.rhythm(matches, NOW)
    assert found and found.kind == "good"
    assert "2 matches in the last 7 days, 3 in the last 30" in found.evidence
    assert "longest break between matches was 30 days" in found.evidence


def test_rhythm_nudges_after_a_week_without_a_match():
    found = rules.rhythm([make(0, ago=a) for a in (8, 9, 20)], NOW)
    assert found and found.kind == "watch" and "0 matches in the last 7 days" in found.evidence
    assert "longest break between matches was 11 days" in found.evidence
    stale = rules.rhythm([make(0, ago=a) for a in (30, 31, 32)], NOW)
    assert "longest break between matches was 1 days" in stale.evidence  # not the 30 since


def test_insights_put_the_most_actionable_first():
    matches = lots(3, pop10=60, loss=(900, 40)) + lots(3, pop10=60, civ="mace", stat=stats(0))
    found = insights(matches)
    assert all(isinstance(i, Insight) for i in found)
    kinds = [i.kind for i in found]
    assert kinds == sorted(kinds, key=["act", "watch", "good"].index)
    assert {"act", "watch"} <= set(kinds)
    assert found[0].kind == "act"


def test_the_fixture_history_yields_insights_end_to_end(tmp_path):
    folder = tmp_path / "reviews"
    write_history(folder)
    found = insights(load(folder, advice_log(tmp_path / "advisor.jsonl")))
    titles = [i.title for i in found]
    assert "Opening pace" in titles and "Population drops" in titles
