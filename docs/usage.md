# Playing with the advisor

## What happens in a match

You do not start anything by hand. Once `zeroaid install` has run, the advisor starts when a single-player match begins and exits a minute after it ends. (On Windows it starts at login and waits.)

During a match:

1. **Civ brief.** Right after the start, you hear a short summary of your civilization's bonuses and technologies, and what they mean for how to play. Turn it off with `civ_brief = false`.
2. **Alerts.** Fixed rules watch your game and speak the moment something needs attention. They never wait for the language model.
3. **Tips.** Every few minutes the model gets a report of your game and gives one tip, or stays silent if nothing important needs saying. A tip also waits if an alert just spoke, and is skipped if your situation has not changed since the last one. Only one tip is requested at a time, and a tip that arrives more than 90 game seconds after the report it was based on is dropped, because the game has moved on.
4. **Questions.** Hold the talk key, ask, and release. The answer is spoken and shown in chat.

Everything the advisor says also appears in the game's chat, one sentence per line, so you can read it back. The mod shows `zeroAiD is disabled in multiplayer.` in a multiplayer game, and does nothing else there.

When a match ends, the advisor writes a [review](#reviews).

## Ask a question

Hold the talk key, speak, and release it. Recording stops after 15 seconds if the release gets lost. A very short press is ignored. A second press within a second of the last one starts once that second has passed.

The default talk key is `Shift+S`, S as in speech. The camera does not scroll while you hold it. The mod's own config file sets the default; a `hotkey.zeroaid.talk` line in your `user.cfg` overrides it.

To use another key, add a line to the game's `user.cfg`, with the game closed:

```ini
hotkey.zeroaid.talk = "F9"
```

The value is one of the game's key names, for example `"F9"`, `"Shift+S"` or `"Ctrl+T"`, named by their position on a US keyboard. Every single letter key is already bound by the game, so pick a free one. The `user.cfg` is in:

| OS | Path |
| --- | --- |
| macOS | `~/Library/Application Support/0ad/config/user.cfg` |
| Windows | `%APPDATA%\0ad\config\user.cfg` (unverified) |
| Linux | `$XDG_CONFIG_HOME/0ad/config/user.cfg`, default `~/.config/0ad/config/user.cfg` (unverified) |

`zeroaid check` prints the path it uses. If `game_dir` is set in your config, the macOS path follows it.

You can ask about your game ("What should I build next?", "Why is my wood income low?"). The advisor answers from what you can see and says so when it cannot see something.

macOS asks for microphone access the first time you hold the key. Without a microphone, the advisor tells you so and keeps running. With `voice = false` there is no talk key. See [text-only mode](configuration.md#text-only-mode).

## The three modes

Set `mode` in your config. The modes differ in how often tips come and how the model answers.

| Mode | Tips every | Style |
| --- | --- | --- |
| `advisor` (default) | 180 game seconds | Short and sparing. Answers in at most three sentences. Prefers silence to a weak tip. |
| `coach` | 90 game seconds | Always names the next concrete step. Answers in at most three sentences. Only stays silent if you are already doing it. |
| `teacher` | 180 game seconds | Explains why it matters, not just what to do. Answers in at most four sentences. |

`tip_interval` overrides the pace of any mode. Alerts are the same in all three.

## What the advisor warns about

Alerts are rules, not the model. Each has a cooldown so it does not nag. Cooldowns count game seconds and can be changed under `[alerts]` (see [Configuration](configuration.md#alerts)).

| Alert | When it fires |
| --- | --- |
| Attack | One of your units or buildings was hit. One alert per cooldown, naming the most-hit target. |
| Army | A group of at least `army_min_units` enemy soldiers that you can see is within `army_max_dist` of your buildings. It tells you to gather soldiers at the civic center and ring the bell. One per enemy. |
| Housing | You are within `housing_margin` of the population cap and fewer than two houses are being built. Silent once the cap is the match's population maximum, where houses would not help. |
| Pace | After 10:00, your population cap is below the size Petra would have reached by its town phase, and no house is being built. Petra's figure is for a map with plenty of wood: on a wood-poor map it is about a quarter lower. |
| Idle workers | At least `idle_min` workers stand idle. It speaks again sooner if the count grows, and backs off while the same count stays. Silent during and just after a fight. |
| Idle civic center | Between 1:00 and the town phase, the civic center trains nothing although you have room under the cap, at least 50 food and no idle workers. The rule retires for the match once your population has reached Petra's town-phase size. |
| Banked resources | A resource stays above `float_threshold` for `float_seconds`. It names the biggest pile and, if it can, something to spend it on. |
| Phase | You can afford the next phase, and your army is ready for the wave that the advance invites. |
| Income | Your income over the last minute fell by `income_drop` or more compared with the two minutes before, so it needs three minutes of play before it can fire. It names the resource that fell most. Silent during and just after a fight. |

Alerts speak before answers, and answers before tips. A new alert cuts off a tip that is playing, never an answer. After an alert, a tip waits 30 game seconds, and a tip that arrives within 20 seconds of an alert is dropped, so the two do not repeat each other.

## Commands

| Command | What it does |
| --- | --- |
| `zeroaid init` | Asks for your endpoints and writes the config file at the default path, or at `--config`. `--defaults` writes the commented template without asking, as does a run without a terminal. Refuses to overwrite a file. |
| `zeroaid status` | Shows whether the advisor service is registered, whether the advisor is running, whether the hub is registered and reachable, and the last log lines. `--port <n>` checks a hub on another port. |
| `zeroaid review` | Prints the review of the last finished match. |
| `zeroaid check` | Tests the mod install, the game config, and each endpoint. See [Troubleshooting](troubleshooting.md#zeroaid-check). |
| `zeroaid run` | Runs the advisor in a terminal. The service does this for you. Add `--exit-when-idle` to exit after 60 seconds without a match. |
| `zeroaid install` / `uninstall` | Set up or remove the mod and the services. See [Install](install.md). |
| `zeroaid install-mod` | Copy only the mod into the game folder. |
| `zeroaid hub` | Open the [analytics hub](hub.md). |

`--config <file>` goes before the command and works with all of them. See [Several configs](configuration.md#several-configs). `zeroaid --version` (or `-v`) prints the installed version.

## Reviews

A review is a short Markdown file written when a match ends. It covers:

- peak population, and how many workers you had at the end and at best,
- Petra's pace at the match's difficulty, and when its attacks come,
- your population at 5:00 and 10:00, against the median of your own earlier matches once there are at least two,
- your biggest population loss within three minutes (a raid), if it was 10 units or more,
- when you reached Petra's town-phase mark (as a span between two samples, because samples are 30 game seconds apart), or that you never did,
- when each phase began (a phase change is sampled when it happens),
- if the game saved a replay, command discipline: commands per minute, share of stacked orders, how many units you trained one at a time, army commands, the longest stretch without a work order (a gather order, a click near a resource, or the back-to-work button), and how fast you went back to work after an army move.

Run `zeroaid review` to read the latest one. The [hub](hub.md) shows all of them with charts.

## Where things live

Beside your config file (see [Configuration](configuration.md#where-the-file-lives)):

| What | Where |
| --- | --- |
| Reviews | `reviews/<match>.md` |
| Samples a review is built from (every 30 game seconds, plus each phase change) | `reviews/<match>.jsonl` |
| Command stats of a match | `reviews/<match>.commands.json` |
| Every tip, answer and civ brief, with timings | `advisor.jsonl` |

The match id is a timestamp, so a later match sorts after an earlier one.

The service log is described in [Troubleshooting](troubleshooting.md#where-to-look).
