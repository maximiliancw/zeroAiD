# zeroAiD v1 design

An LLM advisor for 0 A.D. single-player matches: instant rule-based alerts, spoken answers to push-to-talk questions, and occasional proactive strategy tips. Inspired by the event-driven advisors of Age of Empires and Anno.

## Goals

- Community release: installable with `uvx zeroaid`, works with any OpenAI-compatible endpoint (cloud or local), usable on 16 GB machines.
- Platforms: macOS (tested), Windows and Linux (community-tested). One Python program, no OS-specific code paths beyond config paths and hotkey permissions.
- Fair play: the advisor sees only what the player sees, and is disabled in multiplayer.
- English only in v1.

## Non-goals (v1)

Typed questions in chat, spatial/map reasoning beyond "enemies near your base", memory across matches, German or other languages, standalone binaries, multiplayer, full-map "coach" mode.

## Background and evidence

Feasibility was checked against 0 A.D. 0.28.0 (native arm64 build) on macOS:

- GUI mod scripts placed in `gui/session/` are auto-loaded by `session.xml` (`<script directory="gui/session/"/>`).
- Mod JS has no network, socket or process API. File access is limited to the VFS; `Engine.WriteJSONFile("moddata/...")` writes to `<userdata>/mods/user/moddata/`, and `Engine.ReadJSONFile` / `Engine.FileExists` can read it back.
- Round trip verified in a live autostart skirmish: a mod writing `state.json` every 2 s via `registerSimulationUpdateHandler`, an external script rewriting `advice.json` every 5 s. The mod picked up every update (15/15) within one cycle; no VFS caching issue.
- Chat text must go through `escapeText()`; `[...]` is parsed as markup otherwise.
- Single-player pauses when the window loses focus (`pauseonfocusloss`), which stops snapshots.
- The GUI already receives `attack`, `phase`, `defeat`, `tribute` and other notifications (`gui/session/messages.js`, `g_NotificationsTypes`).
- `--rl-interface` is unsuitable: it starts and steps its own match and returns full-map state.
- Prior art (LLM agents in StarCraft II, Civilization V): keep the LLM out of the game loop, use rule-based alerts for urgent events, feed a compact Markdown digest, ground advice in computed facts.

Sources: <https://arxiv.org/abs/2312.11865>, <https://arxiv.org/abs/2512.18564>, <https://arxiv.org/pdf/2506.03610>, <https://wildfiregames.com/forum/topic/124638-status-of-cheat-mods/>.

## Architecture

```
0 A.D. + mod "zeroaid" (JS)                       zeroaid program (Python)
  every 2 s ──► moddata/zeroaid/state.json ──►  watcher → alerts ──────────┐
                                                        → digest → advisor ─┤
  chat lines ◄── moddata/zeroaid/advice.json ◄──────────────────────────────┤
                                                 voice: push-to-talk → STT  │
                                                        speech queue ◄──────┘ → TTS
```

The mod is a thin, fog-fair exporter and chat display. All logic lives in the Python program. The LLM never blocks the game; alerts never wait for the LLM.

### Mod (`src/zeroaid/mod/zeroaid/`, shipped as package data)

- `mod.json`: name `zeroaid`, dependency `0ad>=0.28.0`.
- `gui/session/zeroaid.js` (target ~150 lines):
  - On session start: if the game is networked (`g_IsNetworked`), show one local chat line "zeroAiD is disabled in multiplayer" and do nothing else.
  - Every 2 s of wall-clock time inside a simulation update handler: build and write `state.json`.
  - Wrap the GUI notification handlers for `attack`, `phase`, `defeat`, `won`, `tribute` to append events (rolling window of the last 20).
  - Read `advice.json` if present; show each line with an unseen `seq` via `addChatMessage({type: "system", text: "Advisor: " + escapeText(text)})`.
  - Fog fairness: enemy entities are included only if visible to the viewed player (`GetEntityState(ent).visibility === "visible"`; `"fogged"` and `"hidden"` are dropped). Full-map entity lists are filtered inside the mod and never exported.
  - Own counts come from `GetSimState().players[p].classCounts`; houses under construction from own entity states with `foundation`; idle workers from `FindIdleUnits` with `g_WorkerTypes`.
  - Each snapshot records `buildMs`, the time the mod spent building it.

### File contract (version 1)

Both files carry `"v": 1`. The program writes via temp file + rename.

`state.json` (mod → program):

```json
{"v":1,"seq":412,"time":431.2,"match":1763250000000,"player":1,"civ":"athen",
 "phase":"town","res":{"food":420,"wood":95,"stone":300,"metal":120},
 "pop":48,"popCap":50,"popMax":300,"idle":{"workers":3,"military":0},
 "own":{"units":{"Infantry":20,"Cavalry":4,"FemaleCitizen":24},"buildings":{"House":7,"Barracks":1}},
 "foundations":{"House":1},"researching":["phase_city_athen"],
 "options":{"build":["House","Barracks"],"train":["Hoplite"]},
 "nextPhase":{"name":"city","cost":{"stone":750,"metal":750}},
 "threats":[{"owner":2,"count":14,"classes":{"Cavalry":10,"Infantry":4},"near":"CivCentre","dist":40}],
 "events":[{"seq":7,"time":430.0,"type":"attack","target":"House","attacker":2}],
 "adviceSeq":16,"buildMs":4}
```

- `match` is the wall-clock timestamp (ms) taken when the session scripts load; a new value resets program state.
- `options` is refreshed on phase change and on new building types: `build` from `GetAllBuildableEntities` over own builders, `train` from own entities' `trainer.entities`, both as generic names via `GetTemplateData`. `researching` lists started technologies (`GetStartedResearch`). `nextPhase` is the next phase technology offered by own buildings, with its resource cost. `adviceSeq` is the last advice line shown; `buildMs` the snapshot cost. With `zeroaid.debug` set, the mod adds `dropped: {fogged, hidden}` counts of enemy units it filtered out.
- `threats` groups currently visible enemy units by the nearest own building.

`advice.json` (program → mod): `{"v":1,"session":1763250012.5,"match":1763250000000,"lines":[{"seq":17,"kind":"alert","text":"..."}]}`; `kind` is `alert`, `answer` or `tip`. The mod shows only lines whose `match` equals its own, and restarts its seen-`seq` counter when `session` (the program start time) changes, so a restarted program is heard and lines from an earlier match never reappear. The program keeps the last 10 lines.

### Program (`src/zeroaid/`)

| Module | Responsibility |
|---|---|
| `cli.py` | `zeroaid run`, `zeroaid install-mod`, `zeroaid check`, `zeroaid record` |
| `config.py` | TOML config (pydantic): LLM, STT, TTS endpoints (`base_url`, `model`, `api_key`), hotkey, voice on/off, tip interval, alert thresholds; OS-specific 0 A.D. user data path |
| `bridge.py` | Poll `state.json`, keep the last N snapshots, write `advice.json` atomically, detect stale/paused game and match changes |
| `alerts.py` | Rule functions over snapshot history, each with a cooldown; templated text with 2–3 variants |
| `digest.py` | Snapshot history → compact Markdown (current state, 3-minute trends, recent alerts, options) |
| `advisor.py` | OpenAI SDK chat calls for questions and proactive tips; streaming answers split into sentences |
| `voice.py` | `pynput` push-to-talk, `sounddevice` capture/playback, OpenAI-compatible `/v1/audio/transcriptions` and `/v1/audio/speech`, priority speech queue |

### Alert rules (defaults, configurable)

| Rule | Trigger | Cooldown |
|---|---|---|
| Under attack | `attack` event, grouped per target class | 30 s |
| Enemy army sighted | new threat group of ≥5 units within 60 m of a building | 60 s |
| Housing | `popCap − pop ≤ 2` and fewer than 2 houses under construction (if cheaply exportable) | 45 s |
| Idle workers | ≥3 idle in 2 consecutive snapshots | 60 s |
| Floating resources | any resource > 1000 for 30 s | 120 s |
| Phase ready | next phase affordable and not being researched | 120 s |

### Advisor behaviour

- System prompt: terse royal advisor persona ("Sire"), short 0 A.D. primer (phases, economy loop, counters), rules:
  - use only facts in the digest;
  - name only units, buildings and technologies from `options`;
  - say so when something is unknown or under fog of war;
  - one recommendation with a one-clause reason.
- Question: digest + transcribed question → at most 3 sentences, streamed to TTS per sentence.
- Proactive tip: every 3 game minutes (configurable), skipped if the digest has not changed meaningfully or an alert covers it; the model answers one tip or `NONE` and is told to prefer `NONE`.
- Plain text only: no structured output or tool calls, for compatibility with small local servers.
- README recommends models (a small fast cloud model; local ≤8B-class for 16 GB machines); nothing is hard-coded.

### Voice

- Hold the hotkey (default `F8`) to record; release to transcribe. Clips under 0.3 s are discarded.
- Speech priority: alert > answer > tip. A new alert interrupts a playing tip, never an answer. Tips are dropped if an alert was spoken in the last 20 s.
- `voice = false` runs chat-only: alerts and tips in chat, no questions.
- macOS: the hosting terminal/app needs Input Monitoring permission; `zeroaid check` detects a missing permission and prints the settings path.

## Error handling

| Situation | Behaviour |
|---|---|
| Program not running | Mod keeps writing `state.json` (one small write every 2 s); nothing else changes |
| Unreadable or wrong-version `advice.json` | Mod ignores it and logs one warning |
| `state.json` missing or stale > 10 s | Program reports "waiting for a match" until the first snapshot, then "no game updates for 10 s: paused, in a menu, or closed" (the mod writes only while the simulation runs) |
| LLM/STT/TTS error or timeout (LLM 15 s, audio 10 s) | Logged at most once per minute; alerts still go to chat; "advisor unavailable" spoken once |
| Multiplayer | Mod exports nothing and shows one local chat line |
| Bad config | `zeroaid check` tests each endpoint and the mods folder, reporting pass/fail per item |

## Observability

Each LLM call logs one line: match time, call type, latency, tokens in/out, `NONE` or not. Questions and answers are appended to a local JSONL file that never leaves the machine.

## Testing and acceptance

- `uv run pytest`: alert rules, cooldowns, digest rendering and tip `NONE` handling against recorded `state.json` sequences in `tests/fixtures/` (captured with `zeroaid record` from real matches), with a stub LLM client. No network in tests.
- `uv run ruff check` and `uv run ty check` pass.
- Local acceptance script (cannot run in CI) launches an autostart skirmish against the built-in AI with the mod enabled and checks:
  1. `state.json` `seq` increases while the match runs;
  2. fog fairness: with the mod's debug flag set (`zeroaid.debug` config key), each threat group also lists the per-entity visibility values it was built from, and every value is "visible";
  3. a line written to `advice.json` is acknowledged;
  4. the game's `interestinglog.html` contains no `ERROR` lines from the mod;
  5. the median `buildMs` stays below 20 ms.
- Manual checklist: push-to-talk works while the game is fullscreen on macOS; multiplayer disable message appears in a hosted LAN game.
- CI: lint, type check and pytest on every push, added once the public GitHub remote exists (separate work item).

## Repository layout

```
src/zeroaid/        cli.py, config.py, bridge.py, alerts.py, digest.py, advisor.py, voice.py
src/zeroaid/mod/zeroaid/  mod.json, gui/session/zeroaid.js
scripts/            acceptance.py (local only, launches the game)
tests/              test_alerts.py, test_digest.py, fixtures/
```

## Resolved points (checked against 0.28.0 game scripts)

- Multiplayer detection: `g_IsNetworked` (`gui/session/session.js`).
- Visibility: `GetEntityState` sets `visibility` via `GetLosVisibility` (`simulation/components/GuiInterface.js`).
- Options: `GetAllBuildableEntities`, `trainer.entities`, `GetTemplateData(...).name.generic`.
- Houses under construction: entity states with `foundation`.
- Still to verify manually: push-to-talk with a fullscreen game on macOS; snapshot cost (`buildMs`) in a late-game match.
