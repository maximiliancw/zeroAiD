---
id: zer-zfe5
status: closed
deps: []
links: [zer-e2uy]
created: 2026-12-25T20:44:41Z
type: task
priority: 3
assignee: maximiliancw
tags: [mod, root-cause]
---
# Group threats per owner in the mod, not in alerts

zeroAiDThreats (zeroaid.js ~L320) keys groups by player and nearest-structure class, so one army of 12 arrives as three pieces of 4. The pre-v1 fix (7e71094) merges them per owner in alerts.py before the army_min_units test; digest.py:150 still lists the split pieces to the LLM ("Player 2: 4 units near a house, 4 units near a field, ..."). Grouping per owner at the source gives every consumer one army per enemy.

## Design

Key the group by s.player; keep near and dist from the nearest piece (track them together instead of Math.min on dist alone). Drop the per-owner merge in alerts._candidates afterwards. Bump the state version if the shape changes for readers of older files. Needs install-mod with 0 A.D. closed.

## Acceptance Criteria

state.json carries one threat entry per enemy owner with the nearest structure's class and distance. test_one_army_split_by_nearest_structure_is_one_army either passes unchanged or is rewritten for the new shape. The digest lists one line per owner.


## Notes

**2026-12-25T23:20:36Z**

Done in the mod: zeroAiDThreats keys groups by owner, near and dist follow the nearest unit together. Python per-owner merge and test_one_army_split_by_nearest_structure_is_one_army removed; golden case 'one army near three buildings' covers it. Behaviour note: the army alert now counts every unit of the owner within 150 m when the nearest is within 60 m (spec table updated). state.json bumped to v4. Needs install-mod with 0 A.D. closed.
