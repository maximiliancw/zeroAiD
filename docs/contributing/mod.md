# The mod and its files

The mod and the program share three JSON files. This page is the contract between them. If you change a field on either side, read [Changing the contract](#changing-the-contract) first.

## Where the files live

The mod writes through the game's `Engine.WriteJSONFile("moddata/zeroaid/...")`, which lands in the `mods/user/moddata/zeroaid/` folder under the game's user data folder. `exchange_dir()` in `config.py` builds the path:

| OS | Folder |
|---|---|
| macOS | `~/Library/Application Support/0ad/mods/user/moddata/zeroaid/` |
| Linux | `$XDG_DATA_HOME/0ad/mods/user/moddata/zeroaid/` (default `~/.local/share/0ad/...`) |
| Windows | `Documents\My Games\0ad\mods\user\moddata\zeroaid\` |

Only the macOS path has been verified. The `game_dir` config key overrides the game folder.

| File | Writer | Reader | Version |
|---|---|---|---|
| `state.json` | mod | program | `v: 4` |
| `advice.json` | program | mod | `v: 1` |
| `talk.json` | mod | program | `v: 1` |

## How the mod is loaded

`zeroaid` is an ordinary 0 A.D. mod. `mod.json` names it and depends on `0ad>=0.28.0`. The game's `session.xml` loads every script in `gui/session/`, so `gui/session/zeroaid.js` runs at the start of each match with no registration.

The player enables the mod once in the game's mod selection (or `zeroaid install` adds it to `mod.enabledmods` in `user.cfg`). `zeroaid install-mod` copies the packaged mod from `src/zeroaid/mod/zeroaid/` to `<game folder>/mods/zeroaid`.

## state.json: mod to program

The mod builds the snapshot in `zeroAiDSnapshot()` every 2 seconds of real time. The program reads it in `Bridge.poll()`, which ignores a snapshot whose `time`, `seq` or `match` is not a number. Example, shortened:

```json
{"v":4,"seq":412,"time":431.2,"match":1763250000000,"player":1,"civ":"athen",
 "phase":"town","res":{"food":420,"wood":95,"stone":300,"metal":120},
 "pop":48,"popCap":50,"popMax":300,"idle":{"workers":3,"military":0},
 "threats":[{"owner":2,"count":14,"classes":{"Cavalry":10,"Infantry":4},"near":"CivCentre","dist":40}],
 "events":[{"seq":7,"time":430.0,"type":"attack","target":"House","attacker":2}],
 "adviceSeq":16,"buildMs":4}
```

| Field | Meaning |
|---|---|
| `v` | Snapshot version. The program accepts only `STATE_VERSION` from `bridge.py` |
| `seq` | Counts up per snapshot. A repeated `seq` is a paused-game heartbeat, not news |
| `time` | Game time in seconds |
| `match` | Wall-clock timestamp in ms taken when the session scripts load. A new value resets the program's state |
| `player`, `civ`, `phase` | The viewed player, the civilization code and the phase (`village`, `town`, `city`) |
| `civBonuses`, `civTechs` | The civilization's bonus texts and technologies, read from the game's data, for the opening brief |
| `hotkeys` | The player's own key labels for a few actions, so a tip names the right key on any layout |
| `res` | Current resources: food, wood, stone, metal |
| `gathered` | The game's cumulative gathered totals per resource. The program computes income from two snapshots. `vegetarianFood` is a subset of food and is ignored |
| `pop`, `popCap`, `popMax` | Population, current cap, population maximum |
| `idle` | Idle `workers` and `military` units |
| `idleTrainers` | Finished civic centres, barracks, stables and ranges with an empty production queue, by class. Other structures that train, such as houses and markets, sit idle by design and are not counted |
| `own` | Own `units` and `buildings` counted by class |
| `foundations` | Own structures under construction, by class |
| `researching` | Technologies being researched |
| `options` | What the player can build and train, each as a generic English name with its non-zero cost, plus `oneOff` names that can be owned only once (heroes, wonders). Refreshed on a phase change, a new building type or changed research |
| `nextPhase` | The next phase technology: name, cost, whether the game allows it now (`ready`) and what is missing (`needs`) |
| `threats` | Visible enemy military units (the game's `g_MilitaryTypes`, so no women, traders or fishing boats) within 150 m of an own finished structure, one group per enemy owner: `count`, `classes`, the nearest structure class (`near`) and `dist` to it |
| `enemies` | The enemy bots from the match setup: `player`, `ai`, `difficulty` (0 sandbox to 5 very hard) and `behavior`. The program models Petra's pace from the hardest one |
| `events` | The last 20 `attack`, `phase` and `tribute` events with their own `seq` and `time`. Attacks by Gaia (owner 0, such as a wolf biting a hunter) are dropped in the mod |
| `adviceSeq` | The last `advice.json` line the mod has shown. The acceptance script uses it |
| `buildMs` | Milliseconds the mod spent building this snapshot |

With the config key `zeroaid.debug` set to `true`, the mod adds `dropped` (counts of fogged and hidden enemy units it filtered out) and a `visibility` list on each threat group. The [acceptance script](testing.md#the-acceptance-script) uses both to check fair play.

Optional fields may be missing. The program treats a missing field as "no data", not as an error.

## advice.json: program to mod

```json
{"v":1,"session":1763250012.5,"match":1763250000000,
 "lines":[{"seq":17,"kind":"alert","text":"..."}]}
```

| Field | Meaning |
|---|---|
| `session` | The program's start time. When it changes, the mod restarts its seen-`seq` counter, so a restarted program is heard |
| `match` | The match the lines belong to. The mod shows lines only when it equals its own `match` |
| `lines` | The last 10 lines, each with a rising `seq`, a `kind` and `text` |

`kind` is one of:

| Kind | Source | Chat label |
|---|---|---|
| `alert` | A rule in `alerts.py` | `Alert:` in orange |
| `tip` | A proactive tip | `Tip:` in blue |
| `answer` | The reply to a spoken question | `Advisor:` in grey |

An unknown kind is shown like an answer. The program joins the sentences of a line with newlines, and the mod posts each as its own chat line. The mod passes all text through `escapeText()`, because the game parses `[...]` in chat as markup.

### Why the file has a constant size

The game sizes its read buffer from a file stat and then reads that many bytes. If the file grows or shrinks between the two calls, the read is torn. In one recorded session 56 of 167 writes were read torn, and an atomic rename does not help. So `Bridge.post()` pads the JSON with spaces to a fixed `ADVICE_SIZE` (16 KiB) before it writes the file. JSON ignores trailing spaces, and the length never changes. The writer uses `ensure_ascii` so the byte length equals the character length. When the lines do not fit in 16 KiB, the oldest lines are dropped until they do. A single line that is larger on its own is dropped with a warning.

The other direction is simpler: the program retries on the next poll when it reads `state.json` mid-write.

## talk.json: mod to program

```json
{"v":1,"match":1763250000000,"seq":3,"down":true}
```

The mod writes it on every press and release of the talk key. The program polls it every 50 ms and records while `down` is true and `match` is current. It stops after 15 seconds even if the release is lost.

The program ignores a `talk.json` that was already there when it started, because a stuck `down` is not a new press. A press that arrives before the first snapshot is kept until the match is known. The mod restarts `seq` with each match, so the program forgets the last `seq` when the match changes. A new recording starts at most once per second (`TALK_MIN_GAP`), because whatever can write the file can open the microphone.

### The hotkey

The talk key is the hotkey `hotkey.zeroaid.talk`. 0 A.D. stores hotkeys as scancodes, so a key name means the same physical key on every layout. The mod binds `Shift+S`. No single key works: those with the same legend on every layout are either bound by the game or unreliable (F1 and F4 are media keys on Mac laptops, Caps Lock toggles, Insert, Home and End are missing on laptops), and punctuation keys change their legend with the layout. The game binds no `Shift` + letter combination, and its hotkey resolver fires only the most specific match, so while `Shift+S` is held neither the bare `Shift` modifier hotkeys nor the `S` camera scroll fire.

The default lives in `config/zeroaid.cfg` inside the mod. The game loads `config/<mod>.cfg` from every enabled mod into its mod config layer, below `user.cfg`, so a player's own `hotkey.zeroaid.talk` line wins and the default is never written to disk. Version 0.1.0 set the value from JavaScript into the user namespace instead. The game writes that whole namespace to `user.cfg` whenever the options or hotkeys page saves, which leaked `hotkey.zeroaid.talk = "Quote"` into players' files; `zeroaid install` removes that line. `Engine.SetGlobalHotkey` then reports `Press` and `Release`. The program needs no keyboard permission, because the game reads the key.

## Silence in multiplayer

At load the mod checks `g_IsNetworked`. In a networked game it registers one handler that prints "zeroAiD is disabled in multiplayer." as a local chat line and then removes itself. It does not wrap the notification handlers, bind the hotkey or write any file. The mod also writes nothing while the viewed player is an observer (`g_ViewedPlayer < 1`).

## Pause and heartbeat

The simulation stops while the game is paused, and so do snapshots. A timer rewrites the last snapshot, with the same `seq`, so the on-demand program knows the match is still open and does not exit. The program ignores a repeated `seq` for the history but counts it as a sign of life.

## Changing the contract

The two halves ship together, so a change to the shape of a file needs a matching change on both sides.

1. Edit the mod (`stateVersion` in `zeroaid.js`) and the program (`STATE_VERSION` in `bridge.py`) in the same pull request and bump both. The program ignores a snapshot with another version and logs one warning that tells the user to run `zeroaid install-mod`. For `advice.json` and `talk.json` the same applies to `version` in `zeroaid.js` and `VERSION` in `bridge.py`.
2. Adding an optional field that the program tolerates missing does not need a bump. Removing a field, renaming one or changing its meaning does.
3. Update `tests/snapshots.py`, which builds current-version snapshots for the unit tests.
4. Record fresh fixtures from a real match, because the replay tests read them:

    ```sh
    uv run python scripts/acceptance.py --record tests/fixtures/skirmish.jsonl
    ```

    See [Testing](testing.md#recorded-fixtures).
5. Update the table above and any user page that names the changed field.
6. Run `zeroaid install-mod` with the game closed, play a short match against Petra and check the chat.
