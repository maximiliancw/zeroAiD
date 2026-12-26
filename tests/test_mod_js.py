"""The mod's JavaScript, run under node against small stubs of the game's GUI API."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

MOD = Path(__file__).parent.parent / "src/zeroaid/mod/zeroaid/gui/session/zeroaid.js"
HARNESS = Path(__file__).parent / "fixtures/mod_threats.mjs"
OPTIONS_HARNESS = Path(__file__).parent / "fixtures/mod_options.mjs"
CIVTECHS_HARNESS = Path(__file__).parent / "fixtures/mod_civtechs.mjs"
HOTKEYS_HARNESS = Path(__file__).parent / "fixtures/mod_hotkeys.mjs"
CHAT_HARNESS = Path(__file__).parent / "fixtures/mod_chat.mjs"
GOLDEN = Path(__file__).parent / "fixtures/mod_threats.json"

# Skipped without node on a dev machine; with CI set (GitHub Actions does), a missing node fails.
pytestmark = pytest.mark.skipif(
    shutil.which("node") is None and not os.environ.get("CI"), reason="needs node"
)


def run(harness: Path, *args: str) -> dict:
    """The harness's JSON output for the mod under test."""
    cmd = ["node", str(harness), str(MOD), *args]
    return json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout)


def test_threat_scan_matches_the_golden_groups():
    """mod_threats.json holds the expected groups: one per enemy owner, named after the building
    nearest to any of its units, same distances, same tie-break as the linear scan the grid
    replaced. A scan that names a different building or splits an army is a regression."""
    assert run(HARNESS)["cases"] == json.loads(GOLDEN.read_text())


def test_gaia_attacks_never_become_events():
    """A wolf biting a hunter is owner 0: the watcher drops it before it reaches state.json, so
    no consumer has to filter it."""
    assert run(HARNESS)["attacks"] == [["attack", 2, "Cavalry"]]


def test_options_cache_survives_an_unchanged_world_and_breaks_on_new_research():
    """A technology completing unlocks units and extends trainer lists without changing the phase
    or the building classes, so the started research belongs in the options key: an unchanged
    world must not recompute, a new tech must."""
    got = run(OPTIONS_HARNESS)
    assert got["first"]["build"] == ["unit_infantry"]
    assert got["first"]["idleTrainers"] == {"CivCentre": 1}, "an idle house is not an idle building"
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
    got = run(CIVTECHS_HARNESS)
    assert [t["name"] for t in got["techs"]] == ["Triple Walls", "Servants", "Colonization"]
    assert got["listArgs"] == ["simulation/data/technologies/", "*.json", True]
    assert got["reads"] == got["readsAfterRepeat"] == got["readsAfterThird"], "re-read a cached civ"
    assert got["repeat"] == got["techs"]
    assert got["bonuses"] == [{"name": "Triple Walls", "description": "prose"}]


def test_a_failed_civ_tech_scan_is_retried_not_cached():
    """A missing Engine API must not break the snapshot, and must not pin an empty tech list for
    the rest of the match: the next snapshot tries again."""
    got = run(CIVTECHS_HARNESS, "broken")
    assert got["techs"] == []
    assert got["civ"] == "cart" and got["time"] == 0, "the snapshot still went out"
    assert got["bonuses"], "the brief falls back to the bonus texts"
    assert [t["name"] for t in got["retried"]] == ["Triple Walls", "Servants", "Colonization"]
    assert got["readsAfterThird"] == got["readsAfterRepeat"], "the retry was not cached"


def test_hotkeys_are_reported_as_the_players_own_key_labels():
    """The game stores hotkeys as scancodes (QWERTY positions) and maps them to the layout. A tip
    that said "press Y" would be wrong on a German keyboard, where that key is Z."""
    got = run(HOTKEYS_HARNESS)
    assert got["hotkeys"] == {
        "backtowork": "Z",
        "idleworker": ".",  # the shortest binding, as the game shows it
        "idlewarrior": "-",
        "idleonly": "Ctrl+H",  # modifiers first, as the game shows them
    }
    assert "stop" not in got["hotkeys"], "an unbound action is omitted, not named empty"


def test_a_rebind_mid_match_is_not_frozen_by_the_cache():
    """The hotkey editor is a child page, so the bindings can change while the session lives."""
    got = run(HOTKEYS_HARNESS)
    assert got["rebound"]["backtowork"] == "Y"
    assert got["rebound"]["idleworker"] == ".", "the layout map is still cached"


def test_a_missing_hotkey_api_leaves_the_snapshot_whole():
    got = run(HOTKEYS_HARNESS, "broken")
    assert got["hotkeys"] == {}, "no key is better than a guessed one"
    assert got["civ"] == "germ", "the snapshot still went out"


def test_chat_lines_are_labelled_and_coloured_by_kind():
    """One colour for everything is noise mid-fight: each kind gets its own label and colour,
    and the player's brackets never open a tag."""
    got = run(CHAT_HARNESS)
    assert got["alert"] == '[color="255 170 60"]Alert:[/color] Raiders at the farms.'
    assert got["tip"] == '[color="130 200 255"]Tip:[/color] Build a Market now.'
    assert got["answer"] == '[color="220 220 220"]Advisor:[/color] Yes \\[sic], Your Highness.'
    assert got["unknown"].startswith('[color="220 220 220"]Advisor:'), "unknown reads as answer"
