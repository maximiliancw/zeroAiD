import random
from itertools import pairwise

from snapshots import attack_event as attack
from snapshots import economy, snap

from zeroaid import pace
from zeroaid.alerts import Alerts, label, spend_option, target_label
from zeroaid.config import AlertConfig
from zeroaid.pace import soldiers


def fresh(**cfg):
    return Alerts(AlertConfig(**cfg), random.Random(0))


def run(alerts, *snaps):
    """Feed snapshots in order; return the alert keys raised for each one."""
    history, keys = [], []
    for s in snaps:
        history.append(s)
        keys.append([a.key for a in alerts.evaluate(history)])
    return keys


def idle(n):
    return {"workers": n, "military": 0}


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
    assert keys == [["attack"], [], [], ["attack"]]


def test_attack_alerts_share_one_cooldown_across_targets():
    """The 78-minute match: 79 fight alerts, one per wall, field, soldier and fortress."""
    hit = lambda seq, time, target: attack(seq, time) | {"target": target}  # noqa: E731
    keys = run(
        fresh(),
        snap(10, events=[hit(1, 10, "Wall"), hit(2, 10, "Infantry")]),
        snap(20, events=[hit(3, 20, "Field")]),
        snap(41, events=[hit(4, 41, "Fortress")]),
    )
    assert keys == [["attack"], [], ["attack"]]
    assert target_label("Other") == "position" and label("Other") == "other"


def test_army_needs_size_and_proximity():
    small = {"owner": 2, "count": 4, "classes": {"Cavalry": 4}, "near": "CivCentre", "dist": 30}
    far = small | {"count": 9, "dist": 90}
    big = small | {"count": 9, "classes": {"Cavalry": 6, "Infantry": 3}}
    assert run(fresh(), snap(10, threats=[small, far]), snap(12, threats=[big])) == [
        [],
        ["army:2"],
    ]
    # The same army walking from the civic centre to the wall is not a second army.
    moved = big | {"near": "Wall"}
    assert run(fresh(), snap(10, threats=[big]), snap(20, threats=[moved])) == [["army:2"], []]
    [alert] = fresh().evaluate([snap(10, threats=[big])])
    assert "9" in alert.text and "cavalry" in alert.text and "civic center" in alert.text


def test_gaia_bites_are_no_enemy_strike():
    wolf = attack(1, 10) | {"attacker": 0}
    assert run(fresh(), snap(10, events=[wolf])) == [[]]
    assert run(fresh(), snap(10, events=[wolf, attack(2, 10)])) == [["attack"]]


def test_one_army_split_by_nearest_structure_is_one_army():
    """The mod keys groups by owner and nearest structure class: 4 + 4 + 4 units are 12."""
    piece = THREAT | {"count": 4, "classes": {"Infantry": 4}, "dist": 40}
    pieces = [piece, piece | {"near": "Field", "dist": 20}, piece | {"near": "Tower"}]
    far = piece | {"count": 9, "dist": 90, "owner": 3}
    [alert] = fresh().evaluate([snap(10, threats=[*pieces, far])])
    assert alert.key == "army:2" and "12" in alert.text and "field" in alert.text


def test_housing_margin_foundations_and_max():
    assert run(fresh(), snap(10, pop=18, popCap=20)) == [["housing"]]
    assert run(fresh(), snap(10, pop=17, popCap=20)) == [[]]
    assert run(fresh(), snap(10, pop=18, popCap=20, foundations={"House": 2})) == [[]]
    assert run(fresh(), snap(10, pop=299, popCap=300, popMax=300)) == [[]]


def test_idle_civic_centre_needs_two_snapshots_room_and_food():
    """A civic centre that stops training is where tonight's 20 pop at 5:00 came from."""
    cc = {"CivCentre": 1}
    assert run(fresh(), snap(60, idleTrainers=cc), snap(62, idleTrainers=cc)) == [
        [],
        ["trainer"],
    ]
    # The first minute is the player setting the first queue, not an idle civic centre.
    assert run(fresh(), snap(0, idleTrainers=cc), snap(2, idleTrainers=cc)) == [[], []]
    assert run(fresh(), snap(60, idleTrainers=cc), snap(62, idleTrainers={})) == [[], []]
    busy = {"Barracks": 1}  # an idle barracks is not the economy's problem
    assert run(fresh(), snap(60, idleTrainers=busy), snap(62, idleTrainers=busy)) == [[], []]
    # Housed: the housing nag speaks, the trainer stays quiet.
    housed = [snap(t, idleTrainers=cc, pop=20, popCap=20) for t in (60, 62)]
    assert run(fresh(), *housed) == [["housing"], []]
    poor = [snap(t, idleTrainers=cc, res={"food": 49}) for t in (60, 62)]
    assert run(fresh(), *poor) == [[], []]


def test_idle_civic_centre_yields_to_idle_workers_and_ends_with_the_opening():
    """Tonight's match: at 60 min, 40 idle workers and 228 pop, it still asked for women."""
    cc = {"CivCentre": 1}
    # Workers already idle: training more of them is not the fix, the idle nag speaks.
    slack = [snap(t, idleTrainers=cc, idle=idle(3)) for t in (60, 62)]
    assert run(fresh(), *slack) == [[], ["idle"]]
    # Past Petra's town-phase population the opening is over: nothing more to teach here.
    grown = [snap(t, idleTrainers=cc, pop=150, popCap=200) for t in (60, 62)]
    assert run(fresh(), *grown) == [[], []]
    still = [snap(t, idleTrainers=cc, pop=149, popCap=200) for t in (60, 62)]
    assert run(fresh(), *still) == [[], ["trainer"]]
    # Reached once, the mark holds: losses that pull the population down do not reopen it.
    lost = grown + [snap(t, idleTrainers=cc, pop=93, popCap=200) for t in (300, 302)]
    assert run(fresh(), *lost) == [[], [], [], []]
    # The town phase ends the opening as well, whatever the population.
    aged = [snap(t, idleTrainers=cc, pop=60, popCap=200, phase="town") for t in (60, 62)]
    assert run(fresh(), *aged) == [[], []]


def test_idle_civic_centre_keeps_the_idle_cooldown():
    cc = {"CivCentre": 1}
    snaps = [snap(t, idleTrainers=cc) for t in (60, 62, 160, 242)]
    assert run(fresh(), *snaps) == [[], ["trainer"], [], ["trainer"]]


def test_idle_workers_need_two_snapshots():
    assert run(fresh(), snap(10, idle=idle(3)), snap(12, idle=idle(3))) == [[], ["idle"]]


def test_idle_realerts_at_once_only_when_it_gets_worse():
    keys = run(
        fresh(),
        snap(10, idle=idle(13)),
        snap(12, idle=idle(13)),
        snap(20, idle=idle(13)),  # same number, cooldown still running
        snap(30, idle=idle(30)),  # jumped: speak up at once
        snap(220, idle=idle(30)),  # unchanged, but the cooldown has run out
    )
    assert keys == [[], ["idle"], [], ["idle"], ["idle"]]


def test_idle_workers_stay_quiet_during_and_just_after_a_fight():
    """Four idle alerts in ten seconds while a raid scattered the workers (22:15 tonight)."""

    keys = run(
        fresh(),
        snap(100, idle=idle(10), events=[attack(1, 100)]),
        snap(102, idle=idle(10)),  # two snapshots idle, but the fight is 2 s old
        snap(106, idle=idle(16)),  # fleeing: worse by 6, would have spoken at once
        snap(110, idle=idle(25)),
        snap(159, idle=idle(25)),  # still inside the quiet window
        snap(160, idle=idle(25)),  # the window has passed: the stragglers are news
    )
    assert keys == [["attack"], [], [], [], [], ["idle"]]


def test_idle_alert_returns_when_the_problem_comes_back():
    keys = run(
        fresh(),
        snap(10, idle=idle(13)),
        snap(12, idle=idle(13)),
        snap(14, idle=idle(0)),  # the player put them to work
        snap(190, idle=idle(13)),  # and they went idle again
        snap(192, idle=idle(13)),  # two snapshots in a row, as the rule requires
    )
    assert keys == [[], ["idle"], [], [], ["idle"]]


def test_idle_cooldown_escalates_while_the_problem_persists():
    keys = run(fresh(), *(snap(t, idle=idle(13), popCap=200) for t in range(0, 1201, 60)))
    assert sum(k == ["idle"] for k in keys) <= 4  # 180 s, 360 s, 720 s, then quiet

    keys = run(
        fresh(),
        snap(0, idle=idle(13), popCap=200),
        snap(60, idle=idle(13), popCap=200),
        snap(240, idle=idle(13), popCap=200),
        snap(600, idle=idle(13), popCap=200),
        snap(660, idle=idle(13), popCap=200),  # escalated cooldown still running: quiet
        snap(720, idle=idle(20), popCap=200),  # jumped by 7: news, speak up at once
    )
    assert keys == [[], ["idle"], ["idle"], ["idle"], [], ["idle"]]


def test_idle_recurrence_after_a_resolve_restarts_the_cooldown_ladder():
    keys = run(
        fresh(),
        *(snap(t, idle=idle(4)) for t in range(0, 1201, 60)),  # 20 min: the ladder reaches 720 s
        snap(1260, idle=idle(0)),  # resolved
        snap(1320, idle=idle(4)),  # back again: the rule needs two snapshots
        snap(1380, idle=idle(4)),  # recurrence: news, speak up at once
        snap(1560, idle=idle(4)),  # 180 s later: still inside the first rung
        snap(1740, idle=idle(4)),  # 360 s after the recurrence: the ladder starts over
    )
    assert [i for i, k in enumerate(keys) if k == ["idle"]] == [1, 7, 19, 23, 25]


def test_idle_flicker_around_the_threshold_keeps_the_cooldown():
    """The 78-minute match: "5 idle workers" seven times in five minutes, no fight in sight."""
    keys = run(
        fresh(),
        snap(0, idle=idle(5)),
        snap(2, idle=idle(5)),  # first alert
        snap(30, idle=idle(2)),  # a few found work: resolved
        snap(60, idle=idle(5)),
        snap(62, idle=idle(5)),  # back: the clock still runs from the first alert
        snap(182, idle=idle(5)),  # 180 s after the first alert: news again
    )
    assert keys == [[], ["idle"], [], [], [], ["idle"]]


def test_idle_worsening_is_relative_to_the_last_count():
    # After a raid the idle count climbs for a while: 51, 56, 76 within ten seconds spoke thrice.
    keys = run(
        fresh(),
        snap(10, idle=idle(51)),
        snap(12, idle=idle(51)),
        snap(16, idle=idle(56)),  # five more of fifty: noise
        snap(22, idle=idle(76)),  # half again as many: news
    )
    assert keys == [[], ["idle"], [], ["idle"]]


def test_idle_jump_restarts_the_cooldown_ladder():
    keys = run(
        fresh(),
        *(snap(t, idle=idle(4)) for t in range(0, 1201, 60)),  # 20 min: the ladder reaches 720 s
        snap(1260, idle=idle(10)),  # jumped by 6: news, speak up at once
        snap(1320, idle=idle(10)),  # 60 s after the jump: quiet
        snap(1440, idle=idle(10)),  # 180 s after the jump: the ladder starts over
    )
    assert [i for i, k in enumerate(keys) if k == ["idle"]] == [1, 7, 19, 21, 23]


def test_cooldowns_are_long_enough_not_to_nag():
    cfg = AlertConfig()
    assert cfg.idle_cooldown == 180 and cfg.housing_cooldown == 120
    assert cfg.pace_cooldown == 600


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
    army = {"units": {"FemaleCitizen": 6, "Infantry": pace.Petra().first_wave[0]}}
    army["buildings"] = {"CivCentre": 1}
    assert run(fresh(), snap(10, res=rich, nextPhase=nxt, own=army)) == [["phase"]]
    started = snap(10, res=rich, nextPhase=nxt, own=army, researching=["phase_town_athen"])
    assert run(fresh(), started) == [[]]
    assert run(fresh(), snap(10, res=rich | {"wood": 100}, nextPhase=nxt, own=army)) == [[]]


def test_the_phase_alert_waits_for_an_army():
    """This alert speaks first and silences the advisor for 30 s, so it must not be the one
    telling the player to spend the army's wood on a phase advance."""
    nxt = {"name": "town", "cost": {"food": 500, "wood": 500}}
    rich = {"food": 600, "wood": 600, "stone": 0, "metal": 0}
    wave = pace.Petra().first_wave[0]
    weak = {"units": {"FemaleCitizen": 20, "Infantry": wave - 1}, "buildings": {"CivCentre": 1}}
    assert run(fresh(), snap(10, res=rich, nextPhase=nxt, own=weak)) == [[]]
    # A sandbox Petra never attacks: there is no wave to meet before the advance.
    sandbox = [{"player": 2, "ai": "petra", "difficulty": 0, "behavior": "random"}]
    assert run(fresh(), snap(10, res=rich, nextPhase=nxt, own=weak, enemies=sandbox)) == [["phase"]]
    strong = {"units": {"FemaleCitizen": 20, "Infantry": wave}, "buildings": {"CivCentre": 1}}
    assert run(fresh(), snap(10, res=rich, nextPhase=nxt, own=strong)) == [["phase"]]


def test_consecutive_alerts_vary_wording():
    alerts = fresh(attack_cooldown=0)
    texts = [alerts.evaluate([snap(t, events=[attack(t)])])[0].text for t in (1, 2, 3, 4)]
    assert all(a != b for a, b in pairwise(texts))


def test_minimal_snapshot_raises_nothing():
    assert Alerts(AlertConfig()).evaluate([{"v": 1, "seq": 1, "time": 0.0, "match": 1}]) == []


def test_old_events_are_not_announced_after_restart():
    old = attack(5) | {"time": 120.0}
    fresh_attack = attack(6) | {"time": 590.0}
    assert run(fresh(), snap(600, events=[old], popCap=200)) == [[]]
    assert run(fresh(), snap(600, events=[old, fresh_attack], popCap=200)) == [["attack"]]


SPEND_OPTIONS = {
    "build": {"Fortress": {"wood": 1000, "stone": 1000}, "House": {"wood": 150}, "Field": {}},
    "train": {"Archer": {"food": 50, "wood": 50}},
}


def test_spend_option_picks_priciest_affordable_user_of_resource():
    rich = {"food": 100, "wood": 1500, "stone": 100, "metal": 0}
    s = snap(0, v=2, res=rich, options=SPEND_OPTIONS)
    assert spend_option(s, "wood") == "House"  # Fortress needs stone, Field is free
    s["res"] = rich | {"stone": 1200}
    assert spend_option(s, "wood") == "Fortress"
    assert spend_option(s, "metal") is None


def test_spend_option_skips_one_off_options():
    opts = {
        "build": {"Germania Triumphant": {"wood": 2000}},
        "train": {"Pericles": {"wood": 300}, "Archer": {"wood": 100}},
        "oneOff": ["Germania Triumphant", "Pericles"],
    }
    s = snap(0, v=3, res={"food": 0, "wood": 5000, "stone": 0, "metal": 0}, options=opts)
    assert spend_option(s, "wood") == "Archer"
    only_once = opts | {"train": {"Pericles": {"wood": 300}}}
    assert spend_option(snap(0, v=3, res=s["res"], options=only_once), "wood") is None


def test_float_alert_names_option_or_falls_back():
    rich = {"food": 100, "wood": 1500, "stone": 100, "metal": 100}
    with_opts = [snap(t, v=2, res=rich, options=SPEND_OPTIONS) for t in (10, 40)]
    alerts = fresh()
    alerts.evaluate(with_opts[:1])
    (alert,) = alerts.evaluate(with_opts)
    assert alert.key == "float" and "House" in alert.text
    plain = [snap(t, res=rich) for t in (10, 40)]
    alerts = fresh()
    alerts.evaluate(plain[:1])
    (alert,) = alerts.evaluate(plain)
    assert "1500" in alert.text and "wood" in alert.text and "House" not in alert.text


THREAT = {"owner": 2, "count": 1, "classes": {"Infantry": 1}, "near": "House", "dist": 100}


def income_alerts(snaps, **cfg):
    """(time, text) of every income alert while feeding snaps in order."""
    alerts, history, out = fresh(**cfg), [], []
    for s in snaps:
        history.append(s)
        out += [(s["time"], a.text) for a in alerts.evaluate(history) if a.key == "income"]
    return out


def slump():
    """Food and wood fall from 300 to 150 per minute at 5:00."""
    return economy(600, lambda t: 300 if t < 300 else 150)


def test_income_alert_fires_once_on_a_clear_drop():
    ((time, text),) = income_alerts(slump())
    assert 330 < time <= 340  # the drop reaches 25% at 5:30, held on the next snapshot
    assert "food" in text


def test_income_alert_silent_when_steady_or_zero():
    assert income_alerts(economy(600, lambda t: 300)) == []
    assert income_alerts(economy(600, lambda t: 0)) == []


def test_income_alert_quiet_during_and_after_a_fight():
    def fight(until):
        snaps = slump()
        for s in snaps:
            if 290 <= s["time"] <= until:
                s["threats"] = [THREAT]
        return snaps

    assert [t for t, _ in income_alerts(fight(330))] == [390.0]  # 60 s after the last threat
    assert income_alerts(fight(400)) == []  # by 7:40 the drop is under 25%


def test_income_alert_quiet_after_an_attack_event():
    snaps = slump()
    for s in snaps:
        if s["time"] == 330:
            s["events"] = [attack(1, 330.0)]
    assert [t for t, _ in income_alerts(snaps)] == [390.0]


def test_a_lone_template_variant_still_speaks(monkeypatch):
    from zeroaid import alerts as module

    monkeypatch.setitem(module.TEMPLATES, "housing", ["Build houses, Your Highness."])
    a = fresh()
    assert a._say("housing", {}) == "Build houses, Your Highness."
    assert a._say("housing", {}) == "Build houses, Your Highness."


def test_soldiers_counts_the_land_army_and_nothing_else():
    """The phase alert's gate depends on this list: a class the mod emits but this misses would
    let the alert fire on an army that cannot fight."""
    units = {
        "Infantry": 1,
        "Cavalry": 1,
        "Champion": 1,
        "Siege": 1,
        "Hero": 1,
        "Elephant": 1,
        "FemaleCitizen": 9,
        "Civilian": 9,
        "Worker": 9,
        "Trader": 9,
        "Animal": 9,
        "Ship": 9,  # a navy does not defend the civic centre against a land wave
        "Other": 9,
    }
    assert soldiers(snap(0, own={"units": units, "buildings": {}})) == 6


def test_idle_civic_centre_stays_quiet_while_a_raid_mutes_the_idle_nag():
    """Muted idle workers are still idle: the trainer nag must not fill the gap."""
    cc = {"CivCentre": 1}
    raid = [snap(t, idleTrainers=cc, idle=idle(5), events=[attack(t, t)]) for t in (60, 62)]
    assert "trainer" not in run(fresh(), *raid)[-1]


def test_the_phase_alert_waits_for_the_buildings_the_game_requires():
    """2026-12-19: ten 'city phase within our means' alerts while the game still wanted three
    town structures; resources alone do not make the phase researchable."""
    rich = {"food": 900, "wood": 900, "stone": 900, "metal": 900}
    army = {"units": {"Infantry": 40}, "buildings": {"CivCentre": 1}}
    cost = {"stone": 750, "metal": 750}
    blocked = {
        "name": "city",
        "cost": cost,
        "ready": False,
        "needs": "Requires three Town Structures.",
    }
    assert run(fresh(), snap(10, res=rich, nextPhase=blocked, own=army)) == [[]]
    allowed = {"name": "city", "cost": cost, "ready": True, "needs": ""}
    assert run(fresh(), snap(10, res=rich, nextPhase=allowed, own=army)) == [["phase"]]
