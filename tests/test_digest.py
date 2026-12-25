import json
import random
from pathlib import Path

from snapshots import economy, snap

from zeroaid import pace
from zeroaid.alerts import Alerts
from zeroaid.config import AlertConfig
from zeroaid.digest import mmss, options, render, shortfall, signature

FIXTURE = Path(__file__).parent / "fixtures/skirmish.jsonl"


def wood(t, amount):
    return snap(t, res={"food": 100, "wood": amount, "stone": 100, "metal": 100})


def test_mmss():
    assert mmss(431.2) == "7:11"
    assert mmss(5) == "0:05"


def test_render_trends_over_window():
    report = render([wood(0, 0), wood(150, 100), wood(300, 400)])
    assert report.startswith("# Game report at 5:00")
    assert "wood 400 (+300)" in report
    assert "last 2:30" in report


def test_render_threats_alerts_and_options():
    threat = {"owner": 2, "count": 9, "classes": {"Cavalry": 9}, "near": "CivCentre", "dist": 40}
    report = render([snap(60, threats=[threat])], ["Your Highness, our house is under attack!"])
    assert "Player 2: 9 units (cavalry 9), 40 m from our civic center" in report
    assert "- Your Highness, our house is under attack!" in report
    assert "- Build: House" in report and "- Train: Hoplite" in report
    assert "- none visible" in render([snap(60)])


def test_signature_ignores_small_changes_but_not_phase():
    base = snap(60)
    assert signature(base) == signature(base | {"res": base["res"] | {"wood": 120}})
    assert signature(base) != signature(base | {"phase": "town"})


def test_recorded_match_renders_and_evaluates():
    snaps = [json.loads(line) for line in FIXTURE.read_text().splitlines()]
    alerts = Alerts(AlertConfig(), random.Random(0))
    for i in range(1, len(snaps) + 1):
        alerts.evaluate(snaps[:i])
    report = render(snaps)
    assert report.startswith("# Game report at")
    assert f"Civilization: {snaps[-1]['civ']}" in report


V2_OPTIONS = {
    "build": {"Barracks": {"wood": 200, "stone": 100}, "House": {"wood": 150}},
    "train": {"Hoplite": {"food": 50, "wood": 40}},
}


def test_shortfall_rounds_up_and_empty_means_affordable():
    assert shortfall({"wood": 150}, {"wood": 149.6}) == {"wood": 1}
    assert shortfall({"wood": 150}, {"wood": 150.0}) == {}
    assert shortfall({"stone": 100}, {}) == {"stone": 100}


def test_options_accepts_v1_lists_and_missing_key():
    assert options(snap(0)) == {"build": {"House": {}}, "train": {"Hoplite": {}}}
    s = snap(0)
    del s["options"]
    assert options(s) == {"build": {}, "train": {}}


def test_render_options_with_costs_and_affordability():
    res = {"food": 100, "wood": 150, "stone": 300, "metal": 0}
    report = render([snap(60, v=2, res=res, options=V2_OPTIONS)])
    assert (
        "- Build: Barracks (wood 200, stone 100; need 50 wood), House (wood 150; affordable)"
        in report
    )
    assert "- Train: Hoplite (food 50, wood 40; affordable)" in report


def test_render_hides_one_off_options():
    opts = V2_OPTIONS | {
        "build": V2_OPTIONS["build"] | {"Germania Triumphant": {"wood": 1000}},
        "train": V2_OPTIONS["train"] | {"Pericles": {"food": 200}},
        "oneOff": ["Germania Triumphant", "Pericles"],
    }
    res = {"food": 900, "wood": 900, "stone": 900, "metal": 900}
    report = render([snap(60, v=3, res=res, options=opts)])
    assert "Germania Triumphant" not in report and "Pericles" not in report
    assert "House (wood 150; affordable)" in report  # the rest still listed


def test_render_v1_and_missing_options():
    assert "- Build: House\n" in render([snap(60)]) + "\n"
    s = snap(60)
    del s["options"]
    assert "- Build: unknown" in render([s])


def test_render_income_recent_vs_prior():
    report = render(economy(300, lambda t: 300 if t < 240 else 150))
    assert (
        "- Income per minute (last 1:00 vs prior 2:00): food 150 (-150), wood 150 (-150),"
        " stone 0 (+0), metal 0 (+0); total 300 (-50%)" in report
    )  # vegetarianFood is not counted


def test_render_income_needs_history_and_gathered():
    econ = economy(800, lambda t: 300)
    assert "Income" not in render(econ[200:280])  # restart: 158 s of history
    assert "Income" in render(econ[200:])
    assert "Income" not in render([snap(t) for t in range(0, 301, 2)])  # old mod
    line = next(x for x in render(economy(300, lambda t: 0)).splitlines() if "Income" in x)
    assert "total 0" in line and "%" not in line


def test_recorded_v2_snapshot_shows_costs():
    fixture = Path(__file__).parent / "fixtures/skirmish_v2.jsonl"
    report = render([json.loads(fixture.read_text())])
    assert "affordable" in report or "need " in report


def test_render_names_the_shortcuts_and_the_town_bell():
    """A tip about idle units or a pile left after a fight must be able to name the key that
    fixes it, and must not invent one: the report carries the keys the config resolved."""
    keys = {"backtowork": "Y", "idleworker": "."}
    report = render([snap(0)], keys=keys)
    assert "## Shortcuts" in report
    assert "- Y: send the selected units back to their last task" in report
    assert "- .: select the next idle worker" in report
    assert "Town bell" in report and "gold one garrisons" in report
    assert "- H:" not in report, "only the keys passed in are named"


def test_render_without_keys_still_offers_the_bell():
    report = render([snap(0)])
    assert "Town bell" in report
    assert "- Y:" not in report


def test_the_attacks_get_their_own_line():
    """The deadline outranks the phase: a tip that trades the army for an advance loses the
    match, so the attacks must not be a clause at the end of the pace line. The rush comes
    first: an 18-unit rush at 16:50 took 43 of 57 units while the digest promised a 31-48 wave."""
    report = render([snap(0)])
    attacks = pace.Petra().attack_summary()
    assert f"- Petra's attacks: {attacks}." in report
    assert (
        "a rush of 17-34 units" in attacks and "waves of 31-48 units, whatever our phase" in attacks
    )
    assert "whether or not we have aged" not in report, "the prompt says it; the digest must not"
    pace_line = next(x for x in report.splitlines() if x.startswith("- Petra (medium"))
    assert "a rush of" not in pace_line, "the attacks are not buried in the pace line"


def test_idle_buildings_are_named_only_when_there_are_any():
    assert "- Idle: 0 workers, 0 soldiers\n" in render([snap(0)])
    report = render([snap(0, idleTrainers={"CivCentre": 1, "Barracks": 2})])
    assert "- Idle: 0 workers, 0 soldiers; idle buildings: barracks 2, civic center 1" in report


def test_report_says_why_the_next_phase_is_not_yet_allowed():
    nxt = {
        "name": "city",
        "cost": {"stone": 750},
        "ready": False,
        "needs": "Requires three Town Structures.",
    }
    army = {"units": {"Infantry": 40}, "buildings": {"CivCentre": 1}}
    report = render([snap(10, nextPhase=nxt, own=army)])
    assert (
        "- Next phase: city (costs stone 750; not yet allowed: Requires three Town Structures.)"
        in report
    )
    # Our own gate shares the slot: the advance invites Petra's wave, so the army comes first.
    weak = render([snap(10, nextPhase=nxt)])
    assert (
        "Requires three Town Structures. and 27 more soldiers to meet Petra's smallest wave" in weak
    )
    ready = nxt | {"ready": True}
    assert "not yet allowed: 27 more soldiers" in render([snap(10, nextPhase=ready)])
    assert "not yet allowed" not in render([snap(10, nextPhase=ready, own=army)])
    assert "not yet allowed" not in render(
        [snap(10, nextPhase={"name": "city", "cost": {"stone": 750}}, own=army)]
    )
    # The game also answers "not ready" while the phase itself is researched: no suffix then.
    assert "not yet allowed" not in render(
        [snap(10, nextPhase=nxt, researching=["phase_city_cart"])]
    )
