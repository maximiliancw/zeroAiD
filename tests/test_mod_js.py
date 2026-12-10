"""The mod's threat scan must stay identical to the linear scan the grid replaced."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

MOD = Path(__file__).parent.parent / "src/zeroaid/mod/zeroaid/gui/session/zeroaid.js"
HARNESS = Path(__file__).parent / "fixtures/mod_threats.mjs"
OPTIONS_HARNESS = Path(__file__).parent / "fixtures/mod_options.mjs"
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
    assert got["repeat"]["calls"] == got["first"]["calls"], "options recomputed without a change"
    assert got["afterTech"]["calls"] > got["repeat"]["calls"], "options stale after a new tech"
    assert got["afterTech"]["build"] == ["unit_infantry", "unit_archer"]
