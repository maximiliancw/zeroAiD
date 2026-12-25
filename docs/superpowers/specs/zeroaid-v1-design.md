# zeroAiD v1 design

An LLM advisor for 0 A.D. single-player matches: instant rule-based alerts, spoken answers to push-to-talk questions, and occasional proactive strategy tips. Inspired by the event-driven advisors of Age of Empires and Anno.

## Goals

- Community release: installed once with `uv tool install zeroaid` and `zeroaid install`, after which the advisor starts by itself when a match starts and exits after it; works with any OpenAI-compatible endpoint (cloud or local), usable on 16 GB machines.
- Platforms: macOS (tested), Windows and Linux (community-tested). One Python program, no OS-specific code paths beyond config paths and the login-service registration.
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
  - Read `advice.json` if present; show each line with an unseen `seq` via `addChatMessage({type: "system", text: zeroAiDChatLine(kind, text)})`: a coloured label per kind (`Alert:`, `Tip:`, `Advisor:` for answers) and the escaped text; the program posts every line one sentence per chat line.
  - Fog fairness: enemy entities are included only if visible to the viewed player (`GetEntityState(ent).visibility === "visible"`; `"fogged"` and `"hidden"` are dropped). Full-map entity lists are filtered inside the mod and never exported.
  - Own counts come from `GetSimState().players[p].classCounts`; houses under construction from own entity states with `foundation`; idle workers from `FindIdleUnits` with `g_WorkerTypes`.
  - Each snapshot records `buildMs`, the time the mod spent building it.
  - Push-to-talk: unless the player has set `hotkey.zeroaid.talk` themselves, the mod binds it to `"Quote"` for the session only (`Engine.ConfigDB_CreateValue("user", ...)`, not saved) and calls `Engine.ReloadHotkeys()`. `Quote` is the key right of `L` on a US keyboard and `Ä` on a German one; every letter key is already bound by 0 A.D. `Engine.SetGlobalHotkey("zeroaid.talk", "Press" | "Release", ...)` writes `talk.json`. No binding in multiplayer.

### File contract (version 1)

`advice.json` and `talk.json` carry `"v": 1`; `state.json` carries `"v": 3` (the program also reads v1 and v2: v2 added option costs and `gathered`, v3 the `oneOff` options). The program writes via temp file + rename.

`state.json` (mod → program):

```json
{"v":3,"seq":412,"time":431.2,"match":1763250000000,"player":1,"civ":"athen",
 "phase":"town","res":{"food":420,"wood":95,"stone":300,"metal":120},
 "gathered":{"food":2400,"wood":1800,"stone":300,"metal":120,"vegetarianFood":600},
 "pop":48,"popCap":50,"popMax":300,"idle":{"workers":3,"military":0},"idleTrainers":{"CivCentre":1},
 "own":{"units":{"Infantry":20,"Cavalry":4,"Civilian":24},"buildings":{"House":7,"Barracks":1}},
 "foundations":{"House":1},"researching":["phase_city_athen"],
 "options":{"build":{"House":{"wood":150},"Barracks":{"wood":200,"stone":100}},"train":{"Hoplite":{"food":50,"wood":50}},"oneOff":["Wonder"]},
 "nextPhase":{"name":"city","cost":{"stone":750,"metal":750},"ready":false,"needs":"Requires three Town Structures."},
 "threats":[{"owner":2,"count":14,"classes":{"Cavalry":10,"Infantry":4},"near":"CivCentre","dist":40}],
 "enemies":[{"player":2,"ai":"petra","difficulty":3,"behavior":"random"}],
 "events":[{"seq":7,"time":430.0,"type":"attack","target":"House","attacker":2}],
 "adviceSeq":16,"buildMs":4}
```

- `match` is the wall-clock timestamp (ms) taken when the session scripts load; a new value resets program state.
- `options` is refreshed on phase change, on new building types and when started research changes: `build` from `GetAllBuildableEntities` over own builders, `train` from own entities' `trainer.entities`, both as generic names via `GetTemplateData`, each mapped to its non-zero cost; `oneOff` names the options the player can own only once (heroes, wonders). `researching` lists started technologies (`GetStartedResearch`). `nextPhase` is the next phase technology offered by own buildings, with its resource cost. `adviceSeq` is the last advice line shown; `buildMs` the snapshot cost. With `zeroaid.debug` set, the mod adds `dropped: {fogged, hidden}` counts of enemy units it filtered out.
- `gathered` is the game's cumulative gathered totals (`statistics.resourcesGathered`); `idleTrainers` counts own finished structures with an empty production queue, by class. `civBonuses`, `civTechs` and `hotkeys` carry the civilization's bonus texts, its technologies and the player's key labels for the opening brief and for tips that name a shortcut.
- `threats` groups currently visible enemy units within 150 m of an own finished structure by owner and by the class of the nearest structure (`near`, with `dist` to it), so one army can arrive as several groups; the program merges the groups per owner before it tests the army size.
- `events` keeps the last 20; an `attack` event carries the `attacker`'s owner id, and the program ignores attacks by owner 0 (Gaia, e.g. wild animals biting a hunter).
- `enemies` lists the enemy bots from the match setup (`g_InitAttributes.settings.PlayerData`): bot id, difficulty 0 (sandbox) to 5 (very hard; the game stores it as a string, so "3" and 3 both read) and behavior. The program models Petra's pace from the hardest one; without the field it assumes a medium Petra.

`advice.json` (program → mod): `{"v":1,"session":1763250012.5,"match":1763250000000,"lines":[{"seq":17,"kind":"alert","text":"..."}]}`; `kind` is `alert`, `answer` or `tip`. The mod shows only lines whose `match` equals its own, and restarts its seen-`seq` counter when `session` (the program start time) changes, so a restarted program is heard and lines from an earlier match never reappear. The program keeps the last 10 lines.

`talk.json` (mod → program): `{"v":1,"match":1763250000000,"seq":3,"down":true}`, written on every press and release of the talk key. The program polls it every 50 ms, records while `down` is true and the `match` is current, and stops after 15 s even without a release.

### Program (`src/zeroaid/`)

| Module | Responsibility |
|---|---|
| `cli.py` | the `zeroaid` subcommands (`zeroaid --help`) and the match loop |
| `service.py` | Login-service files per OS, enabling the mod in the game's `user.cfg`, single-instance lock |
| `config.py` | TOML config (pydantic, unknown keys rejected): LLM, STT, TTS endpoints (`base_url`, `model`, `api_key_env`, `api_key_keychain` read once per item with a 10 s timeout, `reasoning`), voice on/off, mode, tip interval, alert thresholds; OS-specific 0 A.D. user data path |
| `bridge.py` | Poll `state.json`, keep the last N snapshots, write `advice.json` atomically, detect stale/paused game and match changes |
| `alerts.py` | Rule functions over snapshot history, each with a cooldown; templated text with 2–3 variants |
| `digest.py` | Snapshot history → compact Markdown (current state, 3-minute trends, recent alerts, options) |
| `advisor.py` | OpenAI SDK chat calls for questions and proactive tips; streaming answers split into sentences |
| `voice.py` | push-to-talk recording driven by `talk.json`, `sounddevice` capture/playback, OpenAI-compatible `/v1/audio/transcriptions` and `/v1/audio/speech` (or DeepSeek's speech tools with `api = "deepseek"`), priority speech queue |
| `modes.py` | The three advisor modes: prompt text and tip pace |
| `pace.py` | Petra's own rules, ported from the game's AI, as the yardstick in the report |
| `review.py` | Post-match review: samples per 30 game seconds and a Markdown review beside the config |
| `commands.py` | Command-chain statistics from the match's replay `commands.txt` |
| `hub/` | The analytics hub over those files (see `zeroaid-hub-design.md`) |

### Alert rules (defaults, configurable)

| Rule | Trigger | Cooldown |
|---|---|---|
| Under attack | fresh `attack` event (not by attacker 0, Gaia); one alert naming the most-hit target class | 30 s |
| Enemy army sighted | visible enemy units within 60 m of a building, summed per owner across threat groups, ≥5 units | 60 s per owner |
| Housing | `popCap − pop ≤ 2` below the population maximum and fewer than 2 houses under construction | 120 s |
| Idle workers | ≥3 idle in 2 consecutive snapshots, silent for 60 s after a fight; speaks at once when the count grew by ≥5 (or half), otherwise backs off | 180 s, doubling while the count stands |
| Floating resources | any resource > 1000 for 30 s; names the priciest affordable option that spends it | 300 s |
| Phase ready | next phase affordable, not being researched, and the army can meet the wave it invites | 120 s |
| Income drop | income over the last 60 s at least 25% below the 120 s before, in 2 consecutive snapshots, silent for 60 s after a fight | 180 s |
| Idle civic centre | empty queue in 2 consecutive snapshots, before the town phase, with food for a woman | 180 s |
| Housing cap vs. Petra | from 10 min, `popCap` below Petra's town-phase population and no house under construction | 600 s |

### Advisor behaviour

- System prompt: terse royal advisor persona ("Sire"), short 0 A.D. primer (phases, economy loop, counters), rules:
  - use only facts in the digest;
  - name only units, buildings and technologies from `options`;
  - say so when something is unknown or under fog of war;
  - one recommendation with a one-clause reason.
- Question: digest + transcribed question → at most 3 sentences, streamed to TTS per sentence.
- Proactive tip: every 3 game minutes (configurable), skipped if the digest has not changed meaningfully or an alert covers it; the model answers one tip or `NONE` and is told to prefer `NONE`. Only a bare `NONE` (markdown around it is fine) is silence; a reply that merely starts with it, such as "NONE, all well", is spoken.
- Plain text only: no structured output or tool calls, for compatibility with small local servers.
- README recommends models (a small fast cloud model; local ≤8B-class for 16 GB machines); nothing is hard-coded.

### Voice

- Hold the in-game talk key (default `Quote`, i.e. `Ä` on German keyboards; rebind with `hotkey.zeroaid.talk` in the game's `user.cfg`) to record; release to transcribe. Clips under 0.3 s are discarded. The microphone is open only while recording.
- Speech priority: alert > answer > tip. A new alert interrupts a playing tip, never an answer. Tips are dropped if an alert was spoken in the last 20 s.
- `voice = false` runs chat-only: alerts and tips in chat, no questions.
- macOS asks for microphone permission the first time the advisor records (verified for a LaunchAgent-started process). No keyboard permission is needed, because the key is read by the game.

### Installation and auto-start

`zeroaid install` (run from a persistent `uv tool install`; it refuses to register an ephemeral `uvx` environment):

1. Copies the mod to `<game>/mods/zeroaid`.
2. Adds `zeroaid` to `mod.enabledmods` in `<game>/config/user.cfg` (after a one-time backup to `user.cfg.zeroaid-backup`; adds the line `mod.enabledmods = "mod public zeroaid"` if absent). Refuses while 0 A.D. is running.
3. Registers an on-demand service that runs `zeroaid run --exit-when-idle`, started by the first write of `state.json` (i.e. when a single-player match with the mod begins) and exiting after 60 s without a `state.json` write (match over, back in the menu, game closed; while paused the mod rewrites the last snapshot every few seconds to keep it alive):
   - macOS: `~/Library/LaunchAgents/io.github.maximiliancw.zeroaid.plist` running the launcher `~/Library/Application Support/zeroaid/zeroAiD` (macOS names background items after the program file, so users see "zeroAiD"), with `WatchPaths` on `state.json` (verified: no start at load, starts on a write, no duplicate while running, starts again after exit), loaded with `launchctl bootstrap`; log `~/Library/Logs/zeroaid.log`.
   - Linux: `~/.config/systemd/user/zeroaid.path` (`PathModified=` on `state.json`) activating `zeroaid.service`; `systemctl --user enable --now zeroaid.path`; log via journald (unverified).
   - Windows: no built-in file trigger for user programs, so `zeroAiD.cmd` in the Startup folder runs `zeroaid run` from login, minimised, idling between matches; output in the minimised console window.
   Re-running `install` reloads the service definition (e.g. after config changes; on Windows a re-login is needed).

`zeroaid uninstall` stops and removes the service, removes `zeroaid` from `mod.enabledmods` and deletes the mod folder; the advisor config stays. `zeroaid status` reports whether the service is registered and whether the advisor is running now (it is idle between matches except on Windows), and prints the last log lines.

## Error handling

| Situation | Behaviour |
|---|---|
| Program not running | Mod keeps writing `state.json` (one small write every 2 s); nothing else changes |
| Unreadable or wrong-version `advice.json` | Mod ignores it and logs one warning |
| `state.json` missing or stale > 10 s | Program reports "waiting for a match" until the first snapshot, then "no game updates for 10 s: paused, in a menu, or closed" (the mod writes only while the simulation runs) |
| LLM/STT/TTS error or timeout (LLM 15 s, audio 10 s) | Logged at most once per minute; alerts still go to chat; "advisor unavailable" spoken once |
| Multiplayer | Mod exports nothing and shows one local chat line |
| Bad config | Unknown keys and invalid values are rejected; `zeroaid check` prints `FAIL` for an invalid file, otherwise tests each endpoint and the mods folder, reporting pass/fail per item |
| Second `zeroaid run` while one is active | Exits with "zeroaid is already running" (a held localhost port is the lock) |
| `zeroaid install` while 0 A.D. runs | Refuses, because the game may overwrite `user.cfg` |
| Talk key held but release lost | Recording stops after 15 s |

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
- Manual checklist (macOS; ticket `zer-wgc3`):
  1. With the endpoints up and `uv tool install --editable .` done, `zeroaid check` from a plain shell: all `PASS`.
  2. 0 A.D. closed, `zeroaid install`, then `zeroaid status`: registered, idle; the login item is named "zeroAiD".
  3. Open 0 A.D. normally, start a skirmish against Petra: `status` shows running within seconds, alerts appear in chat without starting anything else. Quit to the menu: `status` shows idle again a minute later; another match wakes it.
  4. Hold `Ä` and ask a question: macOS asks for the microphone once, then a spoken answer and one chat line. Also in fullscreen.
  5. Type a word containing `ä` into the chat: no recording, no reply.
  6. `zeroaid run` in a terminal: refused, already running.
  7. Stop the LLM server mid-match and ask again: the unavailable notice once, then the cannot-answer reply; alerts keep coming.
  8. Host a LAN game: the multiplayer disable message appears, nothing is exported.
  9. `zeroaid uninstall`: `status` says not registered; `mod.enabledmods` in `user.cfg` no longer lists `zeroaid`.
- CI: lint, type check and pytest on every push, added once the public GitHub remote exists (separate work item).

## Resolved points (checked against 0.28.0 game scripts)

- Multiplayer detection: `g_IsNetworked` (`gui/session/session.js`).
- Visibility: `GetEntityState` sets `visibility` via `GetLosVisibility` (`simulation/components/GuiInterface.js`).
- Options: `GetAllBuildableEntities`, `trainer.entities`, `GetTemplateData(...).name.generic`.
- Houses under construction: entity states with `foundation`.
- In-game hotkey: a mod can bind `hotkey.zeroaid.talk` at runtime and receives `Press` and `Release` (verified in a live match with `Ä`).
- Still to verify manually: push-to-talk in fullscreen and while typing in chat; snapshot cost (`buildMs`) in a late-game match.
