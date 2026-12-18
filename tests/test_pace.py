import json
from pathlib import Path

from snapshots import snap

from zeroaid import pace
from zeroaid.alerts import Alerts
from zeroaid.config import AlertConfig
from zeroaid.digest import render

FIXTURES = Path(__file__).parent / "fixtures"


def keys(*snaps):
    """Feed snapshots in order; return the alert keys raised for each one."""
    alerts, history = Alerts(AlertConfig()), []
    out = []
    for s in snaps:
        history.append(s)
        out.append([a.key for a in alerts.evaluate(history)])
    return out


def test_pace_matches_the_petra_source():
    # config.js:35/:302 (town phase) and :286/:306 (workers), read from the 0.28 Petra.
    assert (pace.town_phase_pop(300), pace.target_workers(300)) == (150, 150)
    assert (pace.town_phase_pop(200), pace.target_workers(200)) == (100, 100)
    assert (pace.town_phase_pop(100), pace.target_workers(100)) == (50, 50)
    assert pace.FIRST_WAVE == (31, 48) and pace.BARRACKS_POP == 25
    assert pace.RUSH == (16, 24)  # attackManager.js:45-61: rushSize [20], [18, 22], [16, 20, 24]
    assert pace.AGGRESSIVE_TOWN_POP == 50


def test_digest_states_petra_pace_and_a_population_below_it():
    report = render([snap(60, pop=40, popCap=60)])
    assert "Petra's pace: 150 units before it researches town phase, 150 workers" in report
    assert "first barracks at 25 pop" in report
    assert f"- Petra's attacks: {pace.attacks()}, whatever our phase." in report
    assert "Our population is 40 of a cap of 60: Petra reaches 150" in report
    assert "cannot field an army" in report  # a cap below the mark is the loss
    roomy = render([snap(60, pop=40, popCap=200)])
    assert "Our population is 40 of a cap of 200" in roomy
    assert "cannot field an army" not in roomy  # a low population is just early
    assert "Our population is" not in render([snap(60, pop=160, popCap=200)])
    assert "of a cap of 0" in render([snap(60, pop=40, popCap=None)])


def test_pace_alert_needs_ten_minutes_a_low_cap_and_no_house():
    assert keys(snap(700, pop=40, popCap=60)) == [["pace"]]
    assert keys(snap(500, pop=40, popCap=60)) == [[]]
    assert keys(snap(700, pop=40, popCap=60, foundations={"House": 1})) == [[]]
    assert keys(snap(700, pop=40, popCap=200)) == [[]]


def test_pace_alert_keeps_its_cooldown_and_speaks_with_the_housing_nag():
    assert keys(*(snap(t, pop=40, popCap=60) for t in (600, 660, 1200))) == [
        ["pace"],
        [],
        ["pace"],
    ]
    # At the cap both speak: the nag says build houses, the pace says how far behind that is.
    assert keys(snap(700, pop=59, popCap=60)) == [["housing", "pace"]]


def history(name):
    return [json.loads(line) for line in (FIXTURES / name).read_text().splitlines()]


def test_the_recorded_sessions_teach_the_pace_without_nagging():
    early = history("skirmish.jsonl")  # 2:02 in, cap 20
    alerts, fired = Alerts(AlertConfig()), set()
    for i in range(len(early)):
        fired |= {a.key for a in alerts.evaluate(early[: i + 1])}
    assert "pace" not in fired  # the 10 min gate, not the cap, keeps it quiet this early
    assert "Our population is 9 of a cap of 20" in render(early)
    # The same session, ten minutes later: the cap is what the alert is about.
    late = [{**r, "time": r["time"] + 600} for r in early]
    alerts = Alerts(AlertConfig())
    pace_alerts = [
        a for i in range(len(late)) for a in alerts.evaluate(late[: i + 1]) if a.key == "pace"
    ]
    assert pace_alerts and "150" in pace_alerts[0].text
    late = history("skirmish_v2.jsonl")  # 1:51:10, pop 182 of 206: past the mark
    assert "Our population is" not in render(late)
