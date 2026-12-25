---
id: zer-e2uy
status: closed
deps: []
links: [zer-zfe5]
created: 2026-12-25T20:44:41Z
type: task
priority: 3
assignee: maximiliancw
tags: [mod, root-cause]
---
# Drop Gaia attacks in the mod, not in alerts

zeroAiDWatch("attack") in src/zeroaid/mod/zeroaid/gui/session/zeroaid.js (~L529) records every attack notification, including owner 0 (Gaia: wolves, lions biting a hunter). The pre-v1 fix (7e71094) filters attacker 0 in alerts.py only; digest.py:47 still renders "attack on our X by player 0" for the LLM, so the two consumers disagree. Filtering at the source keeps every consumer in line and is one condition instead of one per reader.

## Design

Skip the event in the mod when n.attacker is 0 (or no player). Remove the attacker != 0 test from alerts._candidates once the mod no longer sends them, or keep it as belt and braces for v1 state files. Needs install-mod with 0 A.D. closed.

## Acceptance Criteria

A Gaia attack produces no event in state.json (replay fixture or a test on the JS logic). digest.render shows no 'by player 0'. test_gaia_bites_are_no_enemy_strike still passes.


## Notes

**2026-12-25T23:20:35Z**

Done in the mod: zeroAiDAttackEvent returns null for attacker 0, zeroAiDWatch skips null events. Python filter and test_gaia_bites_are_no_enemy_strike removed; covered by test_gaia_attacks_never_become_events (node harness). state.json bumped to v4 so a stale mod gets the install-mod warning. Needs install-mod with 0 A.D. closed.
