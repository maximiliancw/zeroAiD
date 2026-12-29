import json
import os

import pytest
from snapshots import snap

from zeroaid import pace
from zeroaid.pace import workers
from zeroaid.review import Review, last, render


def samples(folder, match=1):
    """The readable samples; a torn line left by a crash is skipped, as the review does."""
    out = []
    for line in (folder / f"{match}.jsonl").read_text().splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def test_workers_counts_gatherers_only():
    # Ships are keyed "Ship" (fishing boats indistinguishable from warships) and champion
    # cavalry is keyed "Cavalry": both approximations are documented in pace.py.
    units = {"FemaleCitizen": 6, "Infantry": 4, "Champion": 3, "Animal": 5, "Trader": 2}
    assert workers(snap(0, own={"units": units, "buildings": {}})) == 12


def test_review_samples_every_thirty_game_seconds(tmp_path):
    r = Review(tmp_path)
    for t in (0, 10, 29, 30, 60, 61):
        r.add(snap(t, pop=t // 10))
    assert [s["time"] for s in samples(tmp_path)] == [0, 30, 60]
    assert [s["pop"] for s in samples(tmp_path)] == [0, 3, 6]


def test_a_match_id_that_is_not_a_number_never_reaches_a_path(tmp_path):
    r = Review(tmp_path / "reviews")
    for bad in ("../../x", "/tmp/x", None):
        with pytest.raises((TypeError, ValueError)):
            r.add(snap(0, match=bad))
    assert not (tmp_path / "reviews").exists() and not (tmp_path / "x.jsonl").exists()
    r.add(snap(0, match="7"))  # a numeric string is coerced
    assert (tmp_path / "reviews/7.jsonl").is_file()


def test_review_names_a_population_that_never_reached_petra(tmp_path):
    r = Review(tmp_path)
    for t in (0, 600, 1200):
        r.add(snap(t, pop=40, popCap=60, phase="village" if t < 600 else "town"))
    path = r.finish()
    text = path.read_text()
    assert path.name == "1.md" and path.parent == tmp_path
    assert text.startswith("# Match 1 — 20:00, athen, town phase")
    assert "Peak population 40 of a cap of 60 (max 300)" in text
    petra = pace.Petra()
    assert f"- {petra.label}: {petra.summary()}; attacks: {petra.attack_summary()}." in text
    assert "researches the town phase at 150 units" in text and "first barracks past 25 pop" in text
    assert "Population at 5:00" not in text, "no sample on the grid point, no claim"
    assert "Biggest loss" not in text
    assert "The population never reached Petra's 150-unit mark (40 at best)" in text
    assert "Phases: village at 0:00, town at 10:00." in text


def test_review_says_when_the_population_reached_petra(tmp_path):
    r = Review(tmp_path)
    for t, pop in ((0, 100), (600, 160)):
        r.add(snap(t, pop=pop, popCap=200))
    text = r.finish().read_text()
    assert "The population reached Petra's 150-unit mark between 0:00 and 10:00." in text


def test_review_does_not_claim_a_crossing_it_never_saw(tmp_path):
    r = Review(tmp_path)  # a mid-match restart: the first sample is already above the mark
    for t, pop in ((600, 160), (900, 180)):
        r.add(snap(t, pop=pop, popCap=200))
    text = r.finish().read_text()
    assert "was already above Petra's 150-unit mark at 10:00." in text
    assert "reached Petra's" not in text


def test_a_new_match_writes_the_previous_review(tmp_path):
    r = Review(tmp_path)
    r.add(snap(0, match=1))
    r.add(snap(600, match=1))
    r.add(snap(5, match=2))  # the previous match ended without a stale status
    assert sorted(p.name for p in tmp_path.iterdir()) == ["1.jsonl", "1.md", "2.jsonl"]
    assert r.match == 2 and [s["time"] for s in samples(tmp_path, 2)] == [5]


def test_a_restarted_advisor_completes_the_review_of_the_same_match(tmp_path):
    first = Review(tmp_path)
    for t in (0, 300):
        first.add(snap(t, pop=10, popCap=60, popMax=200))
    first.finish()  # e.g. a pause longer than the service's idle exit
    second = Review(tmp_path)  # the service starts again on the same match
    for t in (300, 600, 900):  # 300 is the sample the first process already took
        second.add(snap(t, pop=40, popCap=60, phase="town", popMax=200))
    text = second.finish().read_text()
    assert [s["time"] for s in samples(tmp_path)] == [0, 300, 600, 900]
    assert "Peak population 40" in text and "max 200" in text
    assert "Phases: village at 0:00, town at 10:00." in text


def test_a_save_load_does_not_rewind_the_sample_grid(tmp_path):
    r = Review(tmp_path)
    for t in (0, 300, 600):
        r.add(snap(t))
    r.add(snap(300))  # loaded an earlier save: game time went backwards
    assert [s["time"] for s in samples(tmp_path)] == [0, 300, 600]


def test_a_match_killed_before_its_review_is_rendered_later(tmp_path):
    killed = Review(tmp_path)
    killed.add(snap(0, match=111))
    killed.add(snap(600, match=111))  # no finish: the advisor was killed
    later = Review(tmp_path)
    later.add(snap(0, match=222))
    assert (tmp_path / "111.md").is_file() and (tmp_path / "222.jsonl").is_file()


def test_a_torn_last_line_does_not_eat_the_next_sample(tmp_path):
    r = Review(tmp_path)
    r.add(snap(0))
    r.add(snap(300))
    path = tmp_path / "1.jsonl"
    path.write_text(path.read_text()[:-10])  # a crash mid-write of the second sample
    r.add(snap(600))
    assert [s["time"] for s in samples(tmp_path)] == [0, 600]
    with path.open("a") as f:
        f.write('5\n{"time": 999}\n')  # valid JSON, but not a sample
    assert r.finish() is not None


def test_a_failed_write_does_not_raise(tmp_path):
    (tmp_path / "reviews").write_text("not a folder")
    r = Review(tmp_path / "reviews")
    r.add(snap(0))  # the sample is dropped, the match goes on
    assert r.finish() is None


def test_last_returns_the_newest_review(tmp_path):
    assert last(tmp_path) is None
    (tmp_path / "1794797811899.md").write_text("old")
    (tmp_path / "1794797811900.md").write_text("new")
    (tmp_path / "notes.md").write_text("not a review")
    assert last(tmp_path).name == "1794797811900.md"


def test_review_compares_the_opening_against_the_players_own_matches(tmp_path):
    """The two matches of 18 Dec: 20 pop at 5:00 lost, 25 won. Petra's own growth is not in
    the replay, so the yardstick is the player's earlier matches, and only with two or more."""
    for match, pops in ((1, (24, 50)), (2, (30, 60))):
        r = Review(tmp_path)
        for t, pop in zip((0, 300, 600), (10, *pops), strict=True):
            r.add(snap(t, match=match, pop=pop))
        r.finish()
    assert "Population at 5:00: 24, at 10:00: 50." in (tmp_path / "1.md").read_text()
    r = Review(tmp_path)
    for t, pop in ((0, 10), (300, 20), (600, 40)):
        r.add(snap(t, match=3, pop=pop))
    text = r.finish().read_text()
    assert "- Population at 5:00: 20 (your last 2 matches: 27), at 10:00: 40 (your last 2" in text
    assert "matches: 55)." in text
    short = Review(tmp_path / "short")  # resigned at 4:30: no 5:00 to report
    for t, pop in ((0, 10), (270, 20)):
        short.add(snap(t, pop=pop))
    assert "Population at" not in short.finish().read_text()


def test_review_names_the_biggest_loss(tmp_path):
    """Match 1797620176358: 57 units at 16:32, 14 at 18:37, after an 18-unit rush."""
    r = Review(tmp_path)
    for t, pop in ((0, 10), (990, 57), (1050, 29), (1110, 14), (1200, 33), (1800, 35)):
        r.add(snap(t, pop=pop))
    text = r.finish().read_text()
    assert "- Biggest loss: 43 units between 16:30 and 18:30 (57 to 14)." in text
    slow = Review(tmp_path / "slow")
    for t, pop in ((0, 60), (300, 55), (600, 50), (900, 45)):  # attrition, not a raid
        slow.add(snap(t, pop=pop))
    assert "Biggest loss" not in slow.finish().read_text()


def test_render_of_a_single_sample_has_no_phase_change():
    one = {"time": 0, "pop": 5, "popCap": 20, "workers": 3, "phase": "village"}
    assert "Phases: village at 0:00." in render(7, [one])


def test_render_without_a_cap_reading_claims_nothing_about_the_cap():
    one = {"time": 0, "pop": 5, "popCap": None, "workers": 3, "phase": "village"}
    text = render(7, [one])
    assert "Peak population 5 (max 300)" in text
    assert "of a cap" not in text
    assert "The population never reached Petra's 150-unit mark (5 at best)" in text


def test_samples_stay_on_the_grid_and_a_phase_change_is_dated_exactly(tmp_path):
    r = Review(tmp_path)
    for t, phase in ((0, "village"), (31, "village"), (59, "village"), (60, "village"),
                     (75, "town"), (90, "town")):  # fmt: skip
        r.add(snap(t, phase=phase))
    got = [(s["time"], s["phase"]) for s in samples(tmp_path)]
    # 31 does not push the next sample to 61: 60 is still taken. 75 is off the grid, a phase change.
    assert got == [(0, "village"), (31, "village"), (60, "village"), (75, "town"), (90, "town")]
    assert "Phases: village at 0:00, town at 1:15." in r.finish().read_text()


def test_a_restart_mid_match_does_not_write_a_review_of_the_running_match(tmp_path):
    Review(tmp_path).add(snap(0, match=5))  # the first advisor was killed: no review yet
    r = Review(tmp_path)
    r.add(snap(300, match=5))
    assert not (tmp_path / "5.md").exists(), "the match is still running"


def test_a_pause_review_is_rendered_again_once_the_match_went_on(tmp_path):
    first = Review(tmp_path)
    first.add(snap(0, match=111))
    first.finish()  # a pause longer than 10 s writes a provisional review
    os.utime(tmp_path / "111.md", ns=(1, 1))  # ... which is older than what follows
    first.add(snap(600, match=111, pop=40))  # the match went on, then the advisor was killed
    Review(tmp_path).add(snap(0, match=222))
    assert "10:00" in (tmp_path / "111.md").read_text()


def test_finish_keeps_rendering_the_match_it_started_with(tmp_path):
    """A worker's finish must not follow `self.match` to the next match mid-render."""
    from unittest.mock import patch

    from zeroaid import review as review_mod

    r = review_mod.Review(tmp_path, tmp_path / "game")
    r.add({"match": 1, "time": 0, "pop": 5})
    r.add({"match": 1, "time": 600, "pop": 40, "popCap": 60})

    def move_on(*args, **kwargs):
        r.match = 2  # the polling thread saw the next match while we rendered
        return render(*args, **kwargs)

    with patch.object(review_mod, "render", move_on):
        path = r.finish()
    assert path == tmp_path / "1.md" and path.exists()
    assert not (tmp_path / "2.md").exists()
