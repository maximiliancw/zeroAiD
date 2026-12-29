"""The hub's data layer reads what the advisor wrote and must never crash on what it did not."""

import json
from dataclasses import replace
from datetime import datetime

from hubdata import DAY_MS, FIRST_ID, write_history

from zeroaid.hub import history
from zeroaid.hub.history import Match, advice_log, load, rows, totals

ROW_KEYS = [
    "id", "started", "civ", "duration", "phase", "peak_pop", "peak_workers", "pop_5", "pop_10",
    "town_at", "city_at", "at_cap", "loss", "difficulty", "behavior", "resigned", "tips",
    "questions", "apm", "stacked", "single_trains", "longest_gather_gap", "rearm",
]  # fmt: skip


def hub(tmp_path, **kwargs):
    """The fixture matches, loaded: (ids oldest first, matches newest first)."""
    folder = tmp_path / "reviews"
    ids = write_history(folder, **kwargs)
    return folder, ids, load(folder, advice_log(tmp_path / "advisor.jsonl"))


def sample(t, phase="village", pop=10):
    return {"time": float(t), "pop": pop, "popCap": 50, "workers": 5, "phase": phase}


def match(samples):
    return Match(FIRST_ID, samples, None, None, [])


def test_load_returns_the_matches_newest_first_with_their_derived_numbers(tmp_path):
    _, ids, matches = hub(tmp_path)
    assert [m.id for m in matches] == ids[::-1]
    newest = matches[0]
    assert newest.started == datetime.fromtimestamp(ids[-1] / 1000)
    assert (newest.civ, newest.duration, newest.phase) == ("athen", 1200.0, "town")
    assert (newest.peak_pop, newest.peak_workers) == (160, 80)
    assert (newest.pop_5, newest.pop_10) == (70, 100)
    assert (newest.town_at, newest.city_at) == (600.0, None)
    assert newest.loss == (19, 900.0, 960.0)
    assert (newest.petra.difficulty, newest.petra.behavior) == (3, "balanced")
    assert newest.review and newest.stats
    assert (newest.tips, newest.questions) == (2, 1)


def test_advice_joins_the_match_that_started_last_and_drops_what_came_before(tmp_path):
    _, ids, matches = hub(tmp_path)
    for m in matches:
        assert len(m.advice) == 6
        assert [a["at"] for a in m.advice] == sorted(a["at"] for a in m.advice)
        assert all(m.id / 1000 <= a["at"] < m.id / 1000 + DAY_MS / 1000 for a in m.advice)
    assert not [a for m in matches for a in m.advice if a.get("text") == "old"]


def test_a_record_after_the_end_still_belongs_to_the_match(tmp_path):
    """The advisor runs on past the end: with no later match the record is still the last one's."""
    _, ids, matches = hub(tmp_path, matches=1)
    after = [a for a in matches[0].advice if a["game_time"] > matches[0].duration]
    assert len(after) == 1 and after[0]["none"] is True
    log = tmp_path / "advisor.jsonl"
    late = {"at": ids[0] / 1000 + 5 * 3600, "game_time": 99.0, "kind": "tip", "text": "x"}
    log.write_text(log.read_text() + json.dumps(late) + "\n")
    assert load(tmp_path / "reviews", advice_log(log))[0].advice[-1].items() >= late.items()


def test_a_torn_sample_a_foreign_file_and_a_torn_advisor_line_are_skipped(tmp_path):
    folder = tmp_path / "reviews"
    ids = write_history(folder)
    with (folder / f"{ids[1]}.jsonl").open("a") as f:
        f.write('{"time": 1230.0, "pop"')  # a crash mid-write
    (folder / "notes.jsonl").write_text(json.dumps(sample(0)) + "\n")  # not a match id
    (folder / "99.jsonl").write_text('{"foreign": true}\nnot json\n')  # no sample in it
    (folder / "98.jsonl").write_bytes(b"\xff\xfe\n")  # not UTF-8
    log = tmp_path / "advisor.jsonl"
    log.write_text(log.read_text() + '{"at": 1.5, "ki\n[1, 2]\n{"kind": "tip"}\n')
    matches = load(folder, advice_log(log))
    assert [m.id for m in matches] == ids[::-1]
    assert len(matches[1].samples) == 41
    assert sum(len(m.advice) for m in matches) == 18


def test_a_match_without_stats_or_review_still_loads(tmp_path):
    folder, ids, _ = hub(tmp_path)
    (folder / f"{ids[2]}.md").unlink()
    (folder / f"{ids[2]}.commands.json").write_text("{torn")
    (folder / f"{ids[1]}.commands.json").write_text('{"minutes": 1}')  # an older shape
    newest, middle, oldest = load(folder, advice_log(tmp_path / "advisor.jsonl"))
    assert (newest.review, newest.stats) == (None, None)
    assert middle.stats is None and oldest.stats and oldest.review
    blank = rows([newest])[0]
    assert (blank["apm"], blank["stacked"], blank["single_trains"], blank["rearm"]) == (None,) * 4


def test_nothing_on_disk_is_no_matches(tmp_path):
    assert load(tmp_path / "missing", []) == []
    (tmp_path / "empty").mkdir()
    assert load(tmp_path / "empty", advice_log(tmp_path / "advisor.jsonl")) == []
    assert totals([]) == {} and rows([]) == []


def test_a_missing_advisor_log_leaves_every_match_without_advice(tmp_path):
    folder, _, _ = hub(tmp_path, advisor_log=False)
    for log in (None, tmp_path / "advisor.jsonl"):
        matches = load(folder, advice_log(log))
        assert len(matches) == 3 and not any(m.advice for m in matches)
        assert (matches[0].tips, matches[0].questions, matches[0].plans) == (0, 0, [])


def test_resigned_reads_the_command_stats(tmp_path):
    _, _, matches = hub(tmp_path)
    assert [m.resigned for m in matches] == [False, True, False]
    assert not match([sample(0)]).resigned  # no stats: not resigned


def test_town_at_is_none_when_the_match_started_in_town_or_never_got_there():
    assert match([sample(0, "town"), sample(30, "town")]).town_at is None
    assert match([sample(600, "town"), sample(630, "city")]).town_at is None  # advisor restart
    assert match([sample(0), sample(30)]).town_at is None
    got = match([sample(0), sample(30, "town"), sample(60, "town"), sample(90, "city")])
    assert (got.town_at, got.city_at) == (30.0, 90.0)
    assert match([sample(0, "town"), sample(30, "city")]).city_at == 30.0


def test_older_matches_without_enemies_get_a_medium_petra(tmp_path):
    _, _, matches = hub(tmp_path, enemies=False)
    assert (matches[0].petra.difficulty, matches[0].petra.behavior) == (3, "random")
    assert matches[0].petra.name == "medium"


def test_pop_at_a_checkpoint_past_the_end_is_blank_not_zero():
    short = match([sample(0), sample(30), sample(270, pop=40)])
    assert (short.pop_5, short.pop_10) == (None, None)
    row = rows([short])[0]
    assert row["pop_5"] is None and row["pop_10"] is None
    assert totals([short])["median_pop_5"] is None


def test_rows_keys_are_stable(tmp_path):
    _, _, matches = hub(tmp_path)
    table = rows(matches)
    assert all(list(r) == ROW_KEYS for r in table)
    first = table[0]
    assert first["started"] == matches[0].started
    assert (first["difficulty"], first["behavior"], first["loss"]) == ("medium", "balanced", 19)
    assert (first["apm"], first["single_trains"], first["longest_gather_gap"]) == (12.0, 6, 110.0)


def test_totals_sum_up_the_matches_and_the_advisor(tmp_path):
    _, _, matches = hub(tmp_path)
    assert totals(matches) == {
        "matches": 3,
        "hours": 1.0,
        "median_pop_5": 60,
        "median_pop_10": 90,
        "median_town_at": 540.0,
        "with_pop_5": 3,
        "with_pop_10": 3,
        "with_town_at": 3,
        "tips": 6,
        "questions": 3,
        "median_latency": 2.0,
        "tokens": 3 * (550 + 1100),
    }


def test_median_skips_blanks_and_is_none_without_values():
    assert history.median([]) is None and history.median([None]) is None
    assert history.median([1, None, 3]) == 2


def test_plans_list_each_change_once_and_phase_changes_name_the_entered_phase(tmp_path):
    _, _, matches = hub(tmp_path)
    newest = matches[0]
    assert newest.plans == ["boom | by 10:00 | houses; barracks", "town | by 12:00"]
    tips = [
        {"kind": "tip", "plan": "a"},
        {"kind": "tip", "plan": None, "none": True},
        {"kind": "answer", "plan": "ignored"},
    ]
    assert replace(match([sample(0)]), advice=tips).plans == ["a"]  # only tips with a plan count
    assert newest.phase_changes == [(600.0, "town")]  # started at 480 + 60 * 2 = 600
    assert match([sample(0), sample(30)]).phase_changes == []
    assert match([sample(0)]).plans == []


def test_hit_rate_and_modes_ignore_what_the_log_lacks(tmp_path):
    _, _, matches = hub(tmp_path)
    records = history.advice_log(tmp_path / "advisor.jsonl")
    assert len(records) == sum(len(m.advice) for m in matches) + 1  # one before the first match
    assert all("when" in r for r in records)
    joined = [a for m in matches for a in m.advice]
    assert history.tip_hit_rate(joined) == 0.5  # per match 4 tip calls, 2 with a tip
    assert history.tip_hit_rate(records) == 7 / 13  # the orphan before the first match hit too
    assert history.tip_hit_rate([]) is None
    assert history.modes(records) == {}
    assert history.modes(records + [{"kind": "tip", "mode": "coach"}] * 2) == {"coach": 2}


def test_review_body_drops_the_heading_line_only():
    m = match([sample(0)])
    assert m.review_body is None
    m = replace(m, review="# Match 1 — 55:16, cart, city phase\n\n## Opening\nSlow.\n")
    assert m.review_body == "## Opening\nSlow."
    assert replace(m, review="No heading.").review_body == "No heading."


def test_plan_steps_fold_plans_that_differ_only_in_their_deadline():
    plans = ["boom | by 8:00 | a", "boom | by 9:00 | a", "boom | by 10:00 | a", "town | by 12:00"]
    advice = [{"kind": "tip", "plan": p} for p in plans + ["boom | by 8:00 | a"]]
    m = replace(match([sample(0)]), advice=advice)
    assert m.plan_steps == [
        ("boom | by 10:00 | a", 3),
        ("town | by 12:00", 1),
        ("boom | by 8:00 | a", 1),
    ]
    assert match([sample(0)]).plan_steps == []


def test_unmatched_counts_what_the_log_cannot_place(tmp_path):
    _, _, matches = hub(tmp_path)
    records = history.advice_log(tmp_path / "advisor.jsonl")
    assert history.unmatched(matches, records) == 1


def test_odd_numbers_in_the_files_are_skipped_not_crashed_on(tmp_path):
    folder = tmp_path / "reviews"
    folder.mkdir()
    good = {"time": 0.0, "pop": 5, "popCap": None, "workers": 5, "phase": "village"}
    (folder / "1000.jsonl").write_text(
        json.dumps(good) + "\n" + json.dumps(good | {"time": 30.0, "pop": None}) + "\n"
    )
    log = tmp_path / "advisor.jsonl"
    log.write_text(
        '{"at": NaN, "kind": "tip", "game_time": 1}\n'
        '{"at": 1e30, "kind": "tip", "game_time": 1}\n'
        '{"at": 2.0, "kind": "tip", "game_time": null}\n'
        '{"at": 3.0, "kind": "answer", "game_time": NaN}\n'
    )
    records = advice_log(log)
    assert [r["game_time"] for r in records] == [0.0, 0.0]
    (m,) = load(folder, records)
    assert len(m.samples) == 1 and m.peak_pop == 5 and len(m.advice) == 2


def test_at_cap_counts_the_time_from_a_capped_sample_to_the_next():
    capped = [sample(0, pop=50), sample(30, pop=50), sample(60, pop=40), sample(90, pop=50)]
    assert match(capped).at_cap == 60.0  # 0-30 and 30-60; the last sample has no next one
    assert match([sample(0), sample(30)]).at_cap == 0.0
    unknown = [sample(0, pop=50) | {"popCap": None}, sample(30, pop=50)]
    assert match(unknown).at_cap == 0.0
    foreign = [sample(0, pop=50) | {"popCap": "many"}, sample(30, pop=50)]
    assert match(foreign).at_cap == 0.0  # not a number: no cap known, not a crash


def test_civ_names_come_from_the_game_codes_and_unknown_codes_stay():
    assert match([sample(0) | {"civ": "mace"}]).civ_name == "Macedonians"
    assert match([sample(0) | {"civ": "mymod"}]).civ_name == "mymod"
