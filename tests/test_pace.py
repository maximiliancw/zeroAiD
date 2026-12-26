import json
from pathlib import Path

from snapshots import snap

from zeroaid import pace
from zeroaid.alerts import Alerts
from zeroaid.config import AlertConfig
from zeroaid.digest import render
from zeroaid.pace import Petra

FIXTURES = Path(__file__).parent / "fixtures"


def keys(*snaps):
    """Feed snapshots in order; return the alert keys raised for each one."""
    alerts, history = Alerts(AlertConfig()), []
    out = []
    for s in snaps:
        history.append(s)
        out.append([a.key for a in alerts.evaluate(history)])
    return out


def bot(difficulty, behavior="random", player=2, ai="petra"):
    return {"player": player, "ai": ai, "difficulty": difficulty, "behavior": behavior}


def test_medium_matches_the_petra_source():
    # config.js:35/:302 (town phase), :286/:306 (workers), :21-23/:299-301 (buildings).
    p = Petra()
    assert (p.name, p.label, p.pop_scaling) == ("medium", "Petra (medium, random)", 1.0)
    assert (p.town_pop, p.city_workers, p.target_workers) == (150, 150, 150)
    assert (p.barracks_pop, p.barracks2_pop, p.forge_pop) == (25, 55, 65)
    assert (p.support_ratio, p.traders) == (0.3, 5)
    # attackPlan.js:170-178 scaled by 0.8-1.2 (:183, :203-209): 16+16+6 -> 31 to 48 units.
    assert p.first_wave == (31, 48)
    # attackManager.js:45-61: 16-24 infantry plus 4 cavalry (attackPlan.js:131), scaled alike.
    assert p.rush == (17, 34)
    assert p.attacks and p.expansion_units == 70


def test_the_difficulty_arrives_as_a_string_from_the_game():
    # g_InitAttributes keeps AIDiff as a string; the easy match of 2026-12-25 was read as medium.
    assert Petra.from_snapshot({"enemies": [bot("2")]}).name == "easy"
    assert Petra.from_snapshot({"enemies": [bot("x")]}).name == "medium"


def test_the_difficulty_scales_the_pace():
    """config.js:247-257: popScaling 0.5 below easy, 0.7 on easy; :281-286 worker targets;
    :310 no city phase below easy; attackPlan.js:186-194 smaller waves on the easy levels."""
    easy = Petra(pace.EASY)
    assert easy.pop_scaling == 0.7
    assert "trades at 0.75x and builds at 0.91x speed" in easy.summary()
    assert (easy.town_pop, easy.city_workers, easy.target_workers) == (105, 105, 105)
    assert (easy.barracks_pop, easy.barracks2_pop, easy.forge_pop) == (17, 45, 45)
    assert (easy.support_ratio, easy.traders) == (0.4, 3)
    assert easy.first_wave == (15, 22)
    sandbox = Petra(pace.SANDBOX)
    assert (sandbox.town_pop, sandbox.city_workers, sandbox.target_workers) == (75, None, 75)
    assert not sandbox.attacks and "never attacks" in sandbox.attack_summary()
    assert sandbox.first_wave == (0, 0) and sandbox.rush is None  # no army to meet, ever
    hard = Petra(pace.VERY_HARD)
    assert (hard.traders, hard.first_wave) == (7, (31, 48))
    assert "gathers and trades at 1.56x;" in hard.summary()


def test_the_population_cap_and_the_behavior_scale_the_pace():
    assert (Petra(pop_max=200).town_pop, Petra(pop_max=200).target_workers) == (100, 100)
    assert (Petra(pop_max=100).town_pop, Petra(pop_max=100).target_workers) == (50, 50)
    assert Petra(pop_max=200).barracks_pop == 20  # floor(25 * sqrt(200/300))
    aggressive = Petra(behavior="aggressive")  # config.js:273-276
    assert (aggressive.barracks_pop, aggressive.town_pop) == (12, 50)
    assert (
        aggressive.rush == (17, 34) and aggressive.expansion_units == 66
    )  # floor(66.35): the test is a strict >
    defensive = Petra(behavior="defensive")
    assert defensive.rush is None and "never rushes" in defensive.attack_summary()
    assert Petra(behavior="balanced").rush == (19, 32)


def test_the_women_quota_fills_fast_then_saturates():
    # headquarters.js:466-481: 30% of 150 workers at most, alpha 0.85 at the start.
    p = Petra()
    assert p.support_target(10) == 8 and p.support_target(20) == 14
    assert p.support_target(150) == 42 and p.support_target(1000) == 45


def test_the_snapshot_names_the_bot():
    assert Petra.from_snapshot(snap(0)) == Petra()  # no bots listed: a medium Petra
    hard = snap(0, enemies=[bot(4, "aggressive")])
    assert Petra.from_snapshot(hard) == Petra(4, "aggressive", 300)
    # The hardest bot sets the pace; a human enemy carries no bot name and does not count.
    mixed = snap(0, popMax=200, enemies=[bot(1), {"player": 3, "ai": ""}, bot(5, "defensive", 4)])
    assert Petra.from_snapshot(mixed) == Petra(5, "defensive", 200)
    assert Petra.from_snapshot(snap(0, enemies=[bot(9)])) == Petra()  # a level we do not know
    assert Petra.from_snapshot(snap(0, enemies=[bot(None, None)])) == Petra()


def test_the_shadow_lists_what_petra_would_have_built_in_our_place():
    p = Petra()
    assert p.shadow(snap(0)) == []
    assert p.shadow(snap(400, pop=30)) == ["a barracks (it builds one past 25 pop)"]
    # headquarters.js:57,:1623: fortStartTime 180 + the lapse, 360 scaled by personality (:243).
    assert (p.tower_after, Petra(behavior="defensive").tower_after) == (540, 514)
    assert Petra(behavior="aggressive").tower_after == 566
    early = p.shadow(snap(540, pop=30))
    assert early == [
        "a barracks (it builds one past 25 pop)",
        "a sentry tower (its first at about 9 minutes)",
    ]
    assert p.shadow(snap(540, pop=30, foundations={"Barracks": 1, "Tower": 1})) == []
    own = {"units": {"Civilian": 6, "Infantry": 4}, "buildings": {"CivCentre": 1, "Range": 1}}
    assert p.shadow(snap(10, pop=60, own=own)) == ["a second barracks (past 55 pop)"]
    own["buildings"] |= {"Barracks": 1}
    town = snap(10, phase="town", pop=70, own=own)
    assert p.shadow(town) == ["a market (its first building of the town phase)"]
    own["buildings"] |= {"Market": 1}
    assert p.shadow(town) == ["a forge (at 65 pop, once a market stands)"]
    own["buildings"] |= {"Forge": 1}
    aged = snap(10, pop=150, own=own)
    assert p.shadow(aged) == [f"the town phase under research (at 150 units, {pace.WOOD_POOR})"]
    assert p.shadow(snap(10, pop=150, own=own, researching=["phase_town_athen"])) == []
    assert Petra(pace.SANDBOX).shadow(snap(400, pop=30)) == [
        "a barracks (it builds one past 12 pop)"
    ]
    assert "sentry" not in str(Petra(behavior="aggressive").shadow(snap(600, pop=10)))


def test_the_shadow_teaches_the_worker_mix_and_the_late_game():
    p = Petra()
    many = {"units": {"Civilian": 40, "Infantry": 10}, "buildings": {"CivCentre": 1}}
    [gap] = p.shadow(snap(10, own=many))
    assert gap == (
        f"only {p.support_target(50)} women among 50 workers, the rest citizen soldiers who"
        " gather and fight (we have 40)"
    )
    old = many | {"units": {"FemaleCitizen": 40, "Infantry": 10}}
    assert p.shadow(snap(10, own=old)) == [gap], "0 A.D. before 0.28 trained FemaleCitizen"
    big = {
        "units": {"Civilian": 30, "Infantry": 100, "Cavalry": 30, "Trader": 1},
        "buildings": {"CivCentre": 1, "Barracks": 2, "Market": 2, "Forge": 1},
    }
    late = snap(10, phase="town", pop=161, own=big)
    assert p.shadow(late) == [
        "the city phase under research (past 150 workers)",
        "a second civic centre (past 70 units)",
        "5 traders on a route (we have 1)",
    ]
    city = snap(
        10, phase="city", pop=161, own=big | {"buildings": big["buildings"] | {"CivCentre": 2}}
    )
    assert p.shadow(city) == [
        "a fortress (its first in the city phase)",
        "5 traders on a route (we have 1)",
    ]
    assert "second civic centre" not in str(Petra(pace.SANDBOX).shadow(late))


def test_digest_states_petra_pace_and_a_population_below_it():
    report = render([snap(60, pop=40, popCap=60)])
    assert (
        "- Petra (medium, random): gathers and trades at 1.00x; researches the town phase at"
        " 150 units" in report
    )
    assert "first barracks past 25 pop" in report
    assert f"- Petra's attacks: {Petra().attack_summary()}." in report
    assert "Our population is 40 of a cap of 60: Petra reaches 150" in report
    assert "cannot field an army" in report  # a cap below the mark is the loss
    assert (
        "- Petra in our place would already have: a barracks (it builds one past 25 pop)" in report
    )
    roomy = render([snap(60, pop=40, popCap=200)])
    assert "Our population is 40 of a cap of 200" in roomy
    assert "cannot field an army" not in roomy  # a low population is just early
    assert "Our population is" not in render([snap(60, pop=160, popCap=200)])
    assert "of a cap of 0" in render([snap(60, pop=40, popCap=None)])
    assert "- Petra in our place would have nothing we lack" in render([snap(0)])


def test_digest_follows_the_match_difficulty():
    hard = render([snap(60, pop=40, popCap=60, enemies=[bot(5, "aggressive")])])
    assert (
        "- Petra (very hard, aggressive): gathers and trades at 1.56x; researches the town"
        " phase at 50 units" in hard
    )
    assert "Our population is 40 of a cap of 60: Petra reaches 50" in hard
    assert "would already have: a barracks (it builds one past 12 pop)" in hard
    easy = render([snap(60, pop=40, popCap=60, enemies=[bot(1)])])
    assert (
        "- Petra (very easy, random): gathers and trades at 0.56x and builds at 0.80x speed" in easy
    )
    assert "never the city phase" in easy and "a rush of 3-4 units" in easy
    assert "waves of 5 units" in easy  # 0.2 of the wave, rounded up per category, then halved


def test_pace_alert_needs_ten_minutes_a_low_cap_and_no_house():
    assert keys(snap(700, pop=40, popCap=60)) == [["pace"]]
    assert keys(snap(500, pop=40, popCap=60)) == [[]]
    assert keys(snap(700, pop=40, popCap=60, foundations={"House": 1})) == [[]]
    assert keys(snap(700, pop=40, popCap=200)) == [[]]
    # A sandbox Petra ages at 75: a cap of 80 is not behind it.
    assert keys(snap(700, pop=40, popCap=80, enemies=[bot(0)])) == [[]]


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
    late = history("skirmish_late.jsonl")  # 1:51:10, pop 182 of 206: past the mark
    assert "Our population is" not in render(late)
