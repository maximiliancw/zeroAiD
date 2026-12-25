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
    ("pop10", "kind"), [(60, "act"), (100, "watch"), (150, "good")], ids=["far", "near", "past"]
)
def test_opening_pace_sets_the_population_against_petras_town_mark(pop10, kind):
    recent, earlier = lots(5, pop5=40, pop10=pop10), lots(2, pop5=30, pop10=50)
    found = rules.opening_pace(recent + earlier)
    assert found and found.kind == kind and found.title == "Opening pace"
    assert f"5:00 40 (earlier 30), 10:00 {pop10} (earlier 50)" in found.evidence
    assert "Petra (medium, balanced)" in found.evidence and "150 units" in found.evidence
    assert (f"{150 - pop10} short" if pop10 < 150 else "past it") in found.evidence


def test_opening_pace_uses_the_usual_difficulty():
    hard = lots(4, pop10=90, level=4) + lots(1, pop10=90, level=2)
    assert "Petra (hard, balanced)" in rules.opening_pace(hard).evidence


def test_town_phase_counts_the_matches_that_never_got_there():
    matches = lots(2, town=540.0) + lots(2, town=None, pop10=40, end=900.0)
    found = rules.town_phase(matches)
    assert found and found.kind == "act"
    assert "starts at 9:00 (median)" in found.evidence
    assert "2 of 4 matches never reached" in found.evidence
    assert "150 units" in found.advice


def test_town_phase_is_slow_or_good_by_the_median():
    assert rules.town_phase(lots(4, town=840.0)).kind == "watch"
    assert rules.town_phase(lots(4, town=420.0)).kind == "good"


def test_town_phase_ignores_short_matches_and_matches_that_began_in_town():
    short = lots(3, town=None, end=420.0, pop10=None)
    assert rules.town_phase(short) is None
    assert rules.town_phase(lots(3, town=0.0)) is None  # started in town: no change seen


def test_raids_name_the_minute_to_have_an_army_and_petras_rush():
    matches = lots(3, loss=(900, 40)) + lots(1)
    found = rules.raids(matches)
    assert found and found.kind == "act"
    assert "3 of 4 matches" in found.evidence and "40 at the median" in found.evidence
    assert "from about 15:00" in found.evidence
    assert "army by 14:00" in found.advice
    assert "a rush of 19-32 units" in found.advice and "Petra (medium, balanced)" in found.advice


def test_raids_that_are_rare_are_a_watch():
    assert rules.raids(lots(3, loss=(900, 40)) + lots(4)).kind == "watch"


def test_command_discipline_flags_the_habits_over_the_thresholds():
    bad = Stats(10.0, 100, 2, (), {}, 10, 1, 3, 1, 1, 200.0, 45.0)
    found = rules.command_discipline([make(n, stat=bad) for n in range(1, 5)])
    assert found and found.kind == "act"
    assert "90% of trains were one unit" in found.evidence
    assert "2% of commands stacked (latest 2%)" in found.evidence
    assert "longest gather gap 3:20 (latest 3:20)" in found.evidence
    assert "back to work 0:45 after an army move" in found.evidence
    assert found.advice.startswith("Train in batches")  # the page adds its own "Next:"
    for fix in ("batches", "queue orders", "under 2:00", "back to work"):
        assert fix in found.advice


def test_command_discipline_praises_good_habits_and_watches_one_bad_one():
    one = Stats(10.0, 100, 30, (), {}, 10, 9, 3, 1, 1, 60.0, 10.0)
    assert rules.command_discipline([make(n, stat=one) for n in range(1, 4)]).kind == "good"
    single = Stats(10.0, 100, 30, (), {}, 10, 1, 3, 1, 1, 60.0, 10.0)
    found = rules.command_discipline([make(n, stat=single) for n in range(1, 4)])
    assert found and found.kind == "watch" and "batches" in found.advice
    assert "30% of commands stacked" in found.evidence


def test_the_latest_match_is_set_against_the_players_median():
    mixed = [make(n, stat=stats(i)) for n, i in enumerate((2, 0, 0, 0), start=1)]
    found = rules.command_discipline(mixed)
    assert "longest gather gap 1:30 (latest 1:50)" in found.evidence


def test_advisor_themes_name_the_topics_the_tips_repeat():
    said = ("Build houses now", "Pop cap is close", "more wood", "Barracks first")
    found = rules.advisor_themes(lots(3, tips=said))
    assert found and found.kind == "watch"
    assert "tips on housing (6), wood (3), barracks (3)" in found.evidence
    assert found.advice.startswith("Sort out housing")


def test_advisor_themes_match_whole_words_not_the_middle_of_one():
    found = rules.advisor_themes(lots(3, tips=("The warehouse is full", "Build houses")))
    assert found and "housing (3)" in found.evidence and "warehouse" not in found.evidence


def test_advisor_themes_stay_silent_without_a_repeat_or_without_tips():
    assert rules.advisor_themes(lots(2, tips=("Build houses",)) + lots(1, tips=("Hello",))) is None
    assert rules.advisor_themes(lots(5)) is None
    assert rules.advisor_themes([make(n, tips=("food",) * 3) for n in range(1, 3)]) is None


def test_civilisations_rank_the_median_opening_with_two_matches_each():
    matches = lots(2, civ="athen", pop10=140) + lots(3, civ="mace", pop10=100) + lots(1, civ="gaul")
    found = rules.civilisations(matches)
    assert found and found.kind == "good"
    assert "athen 140 (2 matches), mace 100 (3 matches)" in found.evidence
    assert "gaul" not in found.evidence
    assert found.advice.startswith("athen opens fastest")


def test_civilisations_need_two_of_them_with_two_matches():
    assert rules.civilisations(lots(4, civ="athen")) is None
    assert rules.civilisations(lots(2, civ="athen") + lots(1, civ="mace")) is None


def test_difficulty_suggests_the_next_one_once_the_opening_beats_petra():
    found = rules.difficulty(lots(4, pop10=160))
    assert found and found.kind == "good"
    assert "160" in found.evidence and "town mark of 150 at medium" in found.evidence
    assert found.advice.startswith("Try hard") and "1.25x" in found.advice
    assert rules.difficulty(lots(4, pop10=140)) is None
    assert rules.difficulty(lots(4, pop10=160, level=5)) is None


def test_difficulty_looks_at_the_last_five_only():
    assert rules.difficulty(lots(5, pop10=160) + lots(5, pop10=60)) is not None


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
    assert "Opening pace" in titles and "Raids" in titles
