---
id: zer-atzd
status: closed
deps: []
links: []
created: 2026-12-10T01:37:38Z
type: feature
priority: 2
assignee: maximiliancw
tags: [mod, advisor]
---
# Civ brief from the live tech tree, not just bonus prose

The opening brief currently reads only `civBonuses` (name + description from `g_CivData`), so it speaks marketing prose: "Workers +10% metal gather rate per phase advance." It cannot say what the civ actually does — no numbers, no tech tree, nothing about walls, towers or economy structures.

The brief should be grounded in the civ as the installed game defines it: the civ-specific technologies from `simulation/data/technologies/` with their real effect tooltips, read live by the mod so it always matches the running 0 A.D. version.

Scope (decided with Max): player's civ only, live game data from the mod, no bundled dataset.

## Design

Mod (`gui/session/zeroaid.js`): new cached `zeroAiDCivTechs(civ)` — `Engine.ListDirectoryFiles("simulation/data/technologies/", "*.json", true)` + `Engine.ReadJSONFile`, keep techs whose `requirements` mention the civ (recursive walk over `civ`/`all`/`any`), drop empty tooltips, dedupe. Emit `civTechs: [{name, tooltip}]` in the snapshot. Cache per civ; wrap in try/catch and fall back to `[]` so an API change degrades to the old bonus-only brief instead of breaking the snapshot. Additive field, no `stateVersion` bump.

Python: `Advisor.brief(civ, bonuses, techs, game_time)` renders both lists into the facts block; `BRIEF_REQUEST` says to use the bonuses and the technologies, and to prefer the concrete effect over the prose. `cli.py` passes `snap.get("civTechs") or []`. Gate stays on `civBonuses` so a v3 snapshot still briefs.

Measured on 0.28.0: 2 (iber) to 17 (han) civ-specific techs per civ, e.g. Carthage "Triple Walls | City Walls +200% health, but +100% build time and stone cost."

Not in scope: opponent civs, structure stat numbers (wall/tower hp via `GetTemplateData`) — follow-up if the brief still feels thin.

## Acceptance Criteria

A match start sends `civTechs` for the player's civ; the brief prompt contains both the bonus descriptions and the tech tooltips; a snapshot without `civTechs` still briefs from bonuses alone; `tests/test_advisor.py` and `tests/test_runner.py` cover both; `tests/test_mod_js.py` covers the requirement filter against a fixture.


## Notes

**2026-12-10T01:40:57Z**

Review (fresh context) found 6 defects, all fixed:
1. A failed scan was cached as [] forever and a mid-loop throw kept a partial list — now only a complete scan is cached, and each file read has its own try so one bad file cannot truncate the tree.
2. The fixture had no notciv case (the dominant real shape, 95 objects in 0.28.0) — added notciv and any cases; a notciv-matching mutant now fails the test.
3. The fixture ignored ListDirectoryFiles arguments — now records and asserts them; a wrong-path mutant now fails.
4. No test for the degradation path — added a broken mode that throws the listing, asserts civTechs == [], the snapshot still goes out, and the next snapshot retries.
5. Comment claimed pair techs have no tooltip; in 0.28.0 all 10 pair files do. Reworded, fixture case renamed.
6. config.py comment said 'bonuses' only.

Verified against real 0.28.0 data (177 tech files): 2 (iber) to 15 (han) techs per civ, ~5 ms per civ.
