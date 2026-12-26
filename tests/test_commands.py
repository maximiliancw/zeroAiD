"""The command-chain analysis reads a replay's commands.txt, not the mod: the GUI never
exposes an order queue, only hasWorkOrders and isIdle."""

import json
from dataclasses import asdict

from replay import TURNS, write_replay
from snapshots import snap

from zeroaid import commands
from zeroaid.review import Review


def test_only_the_humans_commands_are_counted(tmp_path):
    """Only the human's commands say anything about the player's micromanagement, so a stray
    AI command in the file must not reach the stats."""
    path = write_replay(tmp_path, "2026-12-10_0001")
    parsed, seconds = commands.parse(path / "commands.txt")
    assert seconds == TURNS * 0.2
    assert all(c.type != "?" for c in parsed)
    assert len(parsed) == 12, "the AI's gather is not in the human's list"


def test_a_chain_is_consecutive_queued_orders_on_the_same_units(tmp_path):
    path = write_replay(tmp_path, "2026-12-10_0001")
    parsed, seconds = commands.parse(path / "commands.txt")
    stats = commands.analyse(parsed, seconds)
    # construct+gather on [1,2], then gather×3 on [1]: two chains, the longest three orders.
    assert sorted(stats.chains) == [2, 3]
    assert stats.queued == 3
    assert stats.commands == 12


def test_the_habits_that_cost_the_most_commands(tmp_path):
    path = write_replay(tmp_path, "2026-12-10_0001")
    parsed, seconds = commands.parse(path / "commands.txt")
    stats = commands.analyse(parsed, seconds)
    assert (stats.trains, stats.batched) == (2, 1), "one of the two trains was batched"
    assert (stats.army, stats.attacks) == (2, 1), "one walk and one attack"
    assert stats.rallypoints == 1


def test_the_modern_army_command_names_count_as_army():
    names = ("walk-custom", "attack-walk", "attack-walk-custom", "attack-request", "gather")
    cmds = [commands.Command(i, name, frozenset({1}), False, 1) for i, name in enumerate(names)]
    stats = commands.analyse(cmds, 10.0)
    assert (stats.army, stats.attacks) == (3, 2), "attack-request is no army move"


def test_the_gap_from_an_army_move_to_the_next_gather_order(tmp_path):
    path = write_replay(tmp_path, "2026-12-10_0001")
    parsed, seconds = commands.parse(path / "commands.txt")
    stats = commands.analyse(parsed, seconds)
    # walk at turn 400 (80 s) -> gather at turn 500 (100 s): 20 s.
    # attack at turn 600 (120 s) -> gather at turn 700 (140 s): 20 s.
    assert stats.rearm == 20.0
    # gathers at 0, 20, 100, 140 s: the longest stretch is 80 s.
    assert stats.longest_gather_gap == 80.0


def test_the_replay_is_found_by_the_match_id_within_a_tolerance(tmp_path):
    write_replay(tmp_path, "2026-12-10_0001", timestamp=1000)
    write_replay(tmp_path, "2026-12-10_0002", timestamp=5000)
    assert commands.replay(tmp_path, 1_002_000).parent.name == "2026-12-10_0001"
    assert commands.replay(tmp_path, 5_001_000).parent.name == "2026-12-10_0002"
    assert commands.replay(tmp_path, 9_000_000) is None, "no replay within the tolerance"
    assert commands.replay(tmp_path / "nowhere", 1_002_000) is None


def test_the_review_gains_a_command_section_and_remembers_the_numbers(tmp_path):
    write_replay(tmp_path, "2026-12-10_0001", timestamp=1000)
    r = Review(tmp_path / "reviews", tmp_path)
    for t in (0, 60, 120):
        r.add(snap(t, match=1_002_000, pop=20, popCap=40))
    text = r.finish().read_text()
    assert "## Command discipline" in text
    assert "12 commands in 3.0 min (4.0/min), 25% stacked, 2 chains (longest 3)." in text
    assert "1 of 2 were one unit (1 batched)" in text
    assert (tmp_path / "reviews/1002000.commands.json").is_file()


def test_the_trend_needs_two_previous_matches(tmp_path):
    stats = commands.Stats(
        minutes=10.0,
        commands=100,
        queued=40,
        chains=(2,),
        by_type={},
        trains=0,
        batched=0,
        army=0,
        attacks=0,
        rallypoints=0,
        longest_gather_gap=0.0,
        rearm=None,
    )
    assert not any("Against your last" in line for line in commands.render(stats, [stats]))
    lines = commands.render(stats, [stats, stats])
    assert any("Against your last 2 matches" in line for line in lines)


def test_a_match_without_a_replay_still_renders_the_pace_review(tmp_path):
    r = Review(tmp_path / "reviews", tmp_path)
    for t in (0, 60):
        r.add(snap(t, match=1, pop=20, popCap=40))
    text = r.finish().read_text()
    assert "Peak population" in text
    assert "Command discipline" not in text


def test_a_torn_command_stats_file_does_not_break_the_trend(tmp_path):
    folder = tmp_path / "reviews"
    folder.mkdir()
    (folder / "1.commands.json").write_text("{not json", encoding="utf-8")
    (folder / "2.commands.json").write_text(json.dumps({"minutes": 1}), encoding="utf-8")
    assert commands.history(folder, 3) == []


def test_the_stretch_after_the_last_gather_counts(tmp_path):
    """A player who stopped gathering produced exactly that tail: leaving it out understates
    the metric in the matches where it matters most."""
    path = write_replay(tmp_path, "2026-12-10_0001")
    parsed, seconds = commands.parse(path / "commands.txt")
    # The fixture's last gather is at 140 s of a 180 s match: a 40 s tail, under the 80 s gap.
    assert commands.analyse(parsed, seconds).longest_gather_gap == 80.0
    # Cut the match short after the last gather: the tail is now the longest stretch.
    assert commands.analyse(parsed, 200.0).longest_gather_gap == 80.0
    assert commands.analyse(parsed, 400.0).longest_gather_gap == 260.0


def test_a_match_with_no_gather_at_all_reports_the_whole_match(tmp_path):
    path = write_replay(tmp_path, "2026-12-10_0001")
    parsed, seconds = commands.parse(path / "commands.txt")
    only_army = [c for c in parsed if c.type != "gather"]
    assert commands.analyse(only_army, seconds).longest_gather_gap == seconds


def test_a_torn_start_header_is_skipped_for_a_good_replay(tmp_path):
    """A crash can leave a replay whose header is missing: it must not win the match."""
    good = write_replay(tmp_path, "2026-12-10_0001", timestamp=1000)
    for name, text in (("torn", 'start {"settings"'), ("empty", ""), ("nohdr", "turn 0 200\n")):
        broken = tmp_path / "replays/0.28.0" / name
        broken.mkdir(parents=True)
        (broken / "commands.txt").write_text(text, encoding="utf-8")
    assert commands.replay(tmp_path, 1_002_000) == good / "commands.txt"


def test_the_trend_does_not_count_the_match_being_reviewed(tmp_path):
    folder = tmp_path / "reviews"
    folder.mkdir()
    stats = commands.Stats(
        minutes=10.0,
        commands=100,
        queued=40,
        chains=(2,),
        by_type={},
        trains=0,
        batched=0,
        army=0,
        attacks=0,
        rallypoints=0,
        longest_gather_gap=0.0,
        rearm=None,
    )
    for match in (1, 2, 3):
        (folder / f"{match}.commands.json").write_text(json.dumps(asdict(stats)))
    assert [s.commands for s in commands.history(folder, 3)] == [100, 100]
    assert len(commands.history(folder, 3)) == 2, "the match under review is not its own history"


def test_the_other_ways_back_to_work_end_a_gather_gap():
    names = ("walk", "back-to-work", "attack", "returnresource", "gather-near-position")
    cmds = [commands.Command(i * 25, n, frozenset({1}), False, 1) for i, n in enumerate(names)]
    stats = commands.analyse(cmds, 25.0)  # 5 s apart: walk 0, work 5, attack 10, work 15, work 20
    assert stats.rearm == 5.0
    assert stats.longest_gather_gap == 10.0  # work at 5, 15 and 20 s


def test_a_malformed_replay_is_skipped_without_raising(tmp_path):
    good = write_replay(tmp_path, "2026-12-10_0001", timestamp=1000)
    text = (good / "commands.txt").read_text(encoding="utf-8").splitlines()
    junk = ["cmd 1 [1, 2]", 'cmd 1 {"type": "walk", "entities": 5}', "cmd x {}", "turn y 200"]
    (good / "commands.txt").write_text("\n".join([text[0], *junk, *text[1:]]), encoding="utf-8")
    stats = commands.stats_for(tmp_path, tmp_path / "reviews", 1_000_000)
    assert stats is not None and stats.commands > 0
    for header in ("start []", 'start {"settings": [], "timestamp": 1000}'):
        (good / "commands.txt").write_text(header + "\nturn 1 200\n", encoding="utf-8")
        assert commands.stats_for(tmp_path, tmp_path / "reviews", 1_000_000) is None
