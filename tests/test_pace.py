from snapshots import snap

from zeroaid import pace
from zeroaid.alerts import Alerts
from zeroaid.config import AlertConfig
from zeroaid.digest import render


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
    assert pace.AGGRESSIVE_TOWN_POP == 50


def test_digest_states_petra_pace_and_a_cap_below_it():
    report = render([snap(60, pop=40, popCap=60)])
    assert "Petra's pace: 150 units before it researches town phase, 150 workers" in report
    assert "first barracks at 25 pop, first attack 31-48 units" in report
    assert "Our cap is 60: below Petra's 150-unit mark" in report
    assert "Our cap is" not in render([snap(60, pop=40, popCap=200)])


def test_pace_alert_needs_ten_minutes_a_low_cap_and_no_house():
    assert keys(snap(700, pop=40, popCap=60)) == [["pace"]]
    assert keys(snap(500, pop=40, popCap=60)) == [[]]
    assert keys(snap(700, pop=40, popCap=60, foundations={"House": 1})) == [[]]
    assert keys(snap(700, pop=40, popCap=200)) == [[]]


def test_pace_alert_keeps_its_cooldown_and_yields_to_the_housing_nag():
    assert keys(*(snap(t, pop=40, popCap=60) for t in (600, 660, 1200))) == [
        ["pace"],
        [],
        ["pace"],
    ]
    # At the cap the relative housing alert already speaks: one nag, not two.
    assert keys(snap(700, pop=59, popCap=60)) == [["housing"]]
