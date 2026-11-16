import json
import random
from pathlib import Path

from snapshots import snap

from zeroaid.alerts import Alerts
from zeroaid.config import AlertConfig
from zeroaid.digest import mmss, render, signature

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
    report = render([snap(60, threats=[threat])], ["Sire, our house is under attack!"])
    assert "Player 2: 9 units (cavalry 9), 40 m from our civic center" in report
    assert "- Sire, our house is under attack!" in report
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
