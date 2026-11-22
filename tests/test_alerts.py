import random
from itertools import pairwise

from snapshots import snap

from zeroaid.alerts import Alerts, label
from zeroaid.config import AlertConfig


def fresh(**cfg):
    return Alerts(AlertConfig(**cfg), random.Random(0))


def run(alerts, *snaps):
    """Feed snapshots in order; return the alert keys raised for each one."""
    history, keys = [], []
    for s in snaps:
        history.append(s)
        keys.append([a.key for a in alerts.evaluate(history)])
    return keys


def attack(seq, time=0.0):
    return {"seq": seq, "time": time, "type": "attack", "target": "House", "attacker": 2}


def test_label():
    assert label("CivCentre") == "civic center"
    assert label("FemaleCitizen") == "female citizen"


def test_attack_alerts_once_per_event_with_cooldown():
    keys = run(
        fresh(),
        snap(10, events=[attack(1, 10)]),
        snap(12, events=[attack(1, 10)]),
        snap(20, events=[attack(1, 10), attack(2, 20)]),
        snap(41, events=[attack(2, 20), attack(3, 41)]),
    )
    assert keys == [["attack:House"], [], [], ["attack:House"]]


def test_army_needs_size_and_proximity():
    small = {"owner": 2, "count": 4, "classes": {"Cavalry": 4}, "near": "CivCentre", "dist": 30}
    far = small | {"count": 9, "dist": 90}
    big = small | {"count": 9, "classes": {"Cavalry": 6, "Infantry": 3}}
    assert run(fresh(), snap(10, threats=[small, far]), snap(12, threats=[big])) == [
        [],
        ["army:2:CivCentre"],
    ]
    [alert] = fresh().evaluate([snap(10, threats=[big])])
    assert "9" in alert.text and "cavalry" in alert.text and "civic center" in alert.text


def test_housing_margin_foundations_and_max():
    assert run(fresh(), snap(10, pop=18, popCap=20)) == [["housing"]]
    assert run(fresh(), snap(10, pop=17, popCap=20)) == [[]]
    assert run(fresh(), snap(10, pop=18, popCap=20, foundations={"House": 2})) == [[]]
    assert run(fresh(), snap(10, pop=299, popCap=300, popMax=300)) == [[]]


def test_idle_workers_need_two_snapshots():
    idle = {"workers": 3, "military": 0}
    assert run(fresh(), snap(10, idle=idle), snap(12, idle=idle)) == [[], ["idle"]]


def test_floating_resource_needs_duration():
    rich = {"food": 100, "wood": 1500, "stone": 100, "metal": 100}
    poor = rich | {"wood": 900}
    assert run(fresh(), snap(10, res=rich), snap(30, res=rich), snap(40, res=rich)) == [
        [],
        [],
        ["float"],
    ]
    both = rich | {"food": 2000}
    assert run(fresh(), snap(10, res=both), snap(40, res=both), snap(50, res=both))[1:] == [
        ["float"],
        [],
    ]
    assert run(fresh(), snap(10, res=rich), snap(30, res=poor), snap(45, res=rich)) == [[], [], []]


def test_phase_ready_when_affordable_and_not_started():
    nxt = {"name": "town", "cost": {"food": 500, "wood": 500}}
    rich = {"food": 600, "wood": 600, "stone": 0, "metal": 0}
    assert run(fresh(), snap(10, res=rich, nextPhase=nxt)) == [["phase"]]
    started = snap(10, res=rich, nextPhase=nxt, researching=["phase_town_athen"])
    assert run(fresh(), started) == [[]]
    assert run(fresh(), snap(10, res=rich | {"wood": 100}, nextPhase=nxt)) == [[]]


def test_consecutive_alerts_vary_wording():
    alerts = fresh(attack_cooldown=0)
    texts = [alerts.evaluate([snap(t, events=[attack(t)])])[0].text for t in (1, 2, 3, 4)]
    assert all(a != b for a, b in pairwise(texts))


def test_minimal_snapshot_raises_nothing():
    assert Alerts(AlertConfig()).evaluate([{"v": 1, "seq": 1, "time": 0.0, "match": 1}]) == []


def test_old_events_are_not_announced_after_restart():
    old = attack(5) | {"time": 120.0}
    fresh_attack = attack(6) | {"time": 590.0}
    assert run(fresh(), snap(600, events=[old])) == [[]]
    assert run(fresh(), snap(600, events=[old, fresh_attack])) == [["attack:House"]]
