"""The mod's threat scan must stay identical to the linear scan the grid replaced."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

MOD = Path(__file__).parent.parent / "src/zeroaid/mod/zeroaid/gui/session/zeroaid.js"
HARNESS = Path(__file__).parent / "fixtures/mod_threats.mjs"
OPTIONS_HARNESS = Path(__file__).parent / "fixtures/mod_options.mjs"
CIVTECHS_HARNESS = Path(__file__).parent / "fixtures/mod_civtechs.mjs"
HOTKEYS_HARNESS = Path(__file__).parent / "fixtures/mod_hotkeys.mjs"
GOLDEN = Path(__file__).parent / "fixtures/mod_threats.json"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def test_threat_scan_matches_the_recorded_linear_scan():
    """mod_threats.json was recorded from the O(enemies × buildings) scan: same groups, same
    distances, same tie-break. A faster scan that names a different building is a regression."""
    out = subprocess.run(
        ["node", str(HARNESS), str(MOD)], capture_output=True, text=True, check=True
    ).stdout
    assert json.loads(out) == json.loads(GOLDEN.read_text())


def test_options_cache_survives_an_unchanged_world_and_breaks_on_new_research():
    """A technology completing unlocks units and extends trainer lists without changing the phase
    or the building classes, so the started research belongs in the options key: an unchanged
    world must not recompute, a new tech must."""
    out = subprocess.run(
        ["node", str(OPTIONS_HARNESS), str(MOD)], capture_output=True, text=True, check=True
    ).stdout
    got = json.loads(out)
    assert got["first"]["build"] == ["unit_infantry"]
    # The enemy bots and their setup, allies left out: Petra's pace depends on the difficulty.
    assert got["first"]["enemies"] == [
        {"player": 2, "ai": "petra", "difficulty": 4, "behavior": "aggressive"}
    ]
    assert got["repeat"]["calls"] == got["first"]["calls"], "options recomputed without a change"
    assert got["afterTech"]["calls"] > got["repeat"]["calls"], "options stale after a new tech"
    assert got["afterTech"]["build"] == ["unit_infantry", "unit_archer"]


def test_civ_techs_keep_only_this_civs_techs_and_are_read_once():
    """The brief's tech list comes from the game's own data files: a tech whose requirements name
    the civ at any nesting depth, deduped, with a tooltip, read once from the technologies
    directory, recursively."""
    out = subprocess.run(
        ["node", str(CIVTECHS_HARNESS), str(MOD)], capture_output=True, text=True, check=True
    ).stdout
    got = json.loads(out)
    assert [t["name"] for t in got["techs"]] == ["Triple Walls", "Servants", "Colonization"]
    assert got["listArgs"] == ["simulation/data/technologies/", "*.json", True]
    assert got["reads"] == got["readsAfterRepeat"] == got["readsAfterThird"], "re-read a cached civ"
    assert got["repeat"] == got["techs"]
    assert got["bonuses"] == [{"name": "Triple Walls", "description": "prose"}]


def test_a_failed_civ_tech_scan_is_retried_not_cached():
    """A missing Engine API must not break the snapshot, and must not pin an empty tech list for
    the rest of the match: the next snapshot tries again."""
    out = subprocess.run(
        ["node", str(CIVTECHS_HARNESS), str(MOD), "broken"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    got = json.loads(out)
    assert got["techs"] == []
    assert got["civ"] == "cart" and got["time"] == 0, "the snapshot still went out"
    assert got["bonuses"], "the brief falls back to the bonus texts"
    assert [t["name"] for t in got["retried"]] == ["Triple Walls", "Servants", "Colonization"]
    assert got["readsAfterThird"] == got["readsAfterRepeat"], "the retry was not cached"


def test_hotkeys_are_reported_as_the_players_own_key_labels():
    """The game stores hotkeys as scancodes (QWERTY positions) and maps them to the layout. A tip
    that said "press Y" would be wrong on a German keyboard, where that key is Z."""
    out = subprocess.run(
        ["node", str(HOTKEYS_HARNESS), str(MOD)], capture_output=True, text=True, check=True
    ).stdout
    got = json.loads(out)
    assert got["hotkeys"] == {
        "backtowork": "Z",
        "idleworker": ".",  # the shortest binding, as the game shows it
        "idlewarrior": "-",
        "idleonly": "Ctrl+H",  # modifiers first, as the game shows them
    }
    assert "stop" not in got["hotkeys"], "an unbound action is omitted, not named empty"


def test_a_rebind_mid_match_is_not_frozen_by_the_cache():
    """The hotkey editor is a child page, so the bindings can change while the session lives."""
    out = subprocess.run(
        ["node", str(HOTKEYS_HARNESS), str(MOD)], capture_output=True, text=True, check=True
    ).stdout
    got = json.loads(out)
    assert got["rebound"]["backtowork"] == "Y"
    assert got["rebound"]["idleworker"] == ".", "the layout map is still cached"


def test_a_missing_hotkey_api_leaves_the_snapshot_whole():
    out = subprocess.run(
        ["node", str(HOTKEYS_HARNESS), str(MOD), "broken"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    got = json.loads(out)
    assert got["hotkeys"] == {}, "no key is better than a guessed one"
    assert got["civ"] == "germ", "the snapshot still went out"
