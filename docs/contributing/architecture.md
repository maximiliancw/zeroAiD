# Architecture

zeroAiD has two halves that never talk to each other directly. They exchange small JSON files.

- **The mod** is JavaScript that runs inside 0 A.D. It writes a snapshot of what the player can see and shows the advisor's lines in the game chat. It holds no logic beyond that.
- **The program** is Python that runs outside the game. It reads the snapshots, decides what to say and writes it back. All advisor logic lives here.

The game's mod API (see the [0 A.D. source](https://gitea.wildfiregames.com/0ad/0ad)) has no network, socket or process access. Files in the game's `moddata` folder are the only channel, which is why the design is file-based. The exact files are in [The mod and its files](mod.md).

## Data flow

```mermaid
flowchart LR
    subgraph game [0 A.D. with the zeroaid mod]
        snap[Snapshot every 2 s]
        chat[Chat]
        key[Talk key]
    end
    snap -->|state.json| bridge
    key -->|talk.json| voice
    subgraph program [zeroaid program]
        bridge[Bridge] --> alerts[Alerts]
        bridge --> digest[Digest]
        digest --> advisor[Advisor, LLM]
        voice[Voice: STT] --> advisor
        advisor --> tts[Voice: TTS]
        alerts --> out[Output]
        advisor --> out
    end
    out -->|advice.json| chat
    alerts --> tts
```

In words:

1. The mod writes `state.json` every 2 seconds of real time.
2. The bridge reads it and keeps a history of recent snapshots.
3. The alert rules run over the history. They need no LLM and answer at once.
4. The digest turns the history into a compact Markdown report. It opens with a block that stays the same for the whole match (Petra's profile, the player's shortcuts), so a server can reuse its cache of that prefix, and then gives the game report at the current time. Recent events are limited to the last 120 game seconds. The advisor sends the report to the LLM to answer a question or to give a proactive tip. Only one tip is in flight at a time, and a tip that arrives more than 90 game seconds after its report is dropped.
5. Everything the program says goes to `advice.json`, which the mod shows as chat lines, and to the speech queue.
6. While the player holds the talk key, the mod writes `talk.json`. The program records the microphone, transcribes it, asks the advisor and speaks the answer.

## Modules

All modules are under `src/zeroaid/`.

| File | Responsibility |
|---|---|
| `cli.py` | The `zeroaid` subcommands and the match loop (`Runner`) that ties the rest together |
| `config.py` | TOML config, endpoint settings (the API key goes only to `https` or loopback URLs), alert thresholds, and the per-OS game and exchange folders |
| `bridge.py` | Reads `state.json`, keeps the snapshot history, writes `advice.json`, reads `talk.json` |
| `alerts.py` | Rule-based alerts over the snapshot history, each with a cooldown in game seconds |
| `digest.py` | Renders the history as the compact Markdown report the LLM sees |
| `advisor.py` | The LLM calls: streamed answers to questions, proactive tips, the opening civ brief (with its own system prompt), and the `advisor.jsonl` log (never rotated: the hub reads all of it) |
| `modes.py` | The three advisor modes: prompt text and tip pace |
| `voice.py` | Push-to-talk recording, speech-to-text, text-to-speech and the priority speech queue |
| `pace.py` | Petra's rules, ported from the game's AI, used as the yardstick for "am I as fast as Petra" |
| `review.py` | Post-match review: samples on a fixed 30 game second grid, plus one at each phase change, and a Markdown summary |
| `commands.py` | Command statistics from the match's replay file |
| `service.py` | Login service per OS, enabling the mod in the game's `user.cfg`, the single-instance lock (a `zeroaid.lock` file beside the config) |
| `hub/history.py` | Hub data layer: loads the files the advisor wrote into one record per match |
| `hub/insights.py` | Hub rules that turn the matches into a short list of findings |
| `hub/app.py` | Streamlit entry point of the analytics hub |
| `hub/views/` | One module per hub page: dashboard, insights, matches, match, advisor |
| `mod/zeroaid/` | The mod itself, shipped as package data |

The hub only reads what the advisor wrote to disk. It never writes into that folder and never calls an endpoint. The pages only display; every number comes from `hub/history.py` or `hub/insights.py`, which are tested without Streamlit.

## Fair play

The advisor sees only what the player sees. This rule has no exceptions.

- The mod includes an enemy unit in the snapshot only if the game reports its visibility as `visible` for the viewed player. Units in fog (`fogged`) or never seen (`hidden`) are dropped inside the mod and never leave the game.
- Own counts and resources are the player's own information.
- In multiplayer the mod does nothing except print one local chat line. It writes no files and binds no key.

When you add a field to the snapshot, ask whether the player could read the same value on screen. If not, it does not belong there.

## Design rules

These came out of real matches and earlier research on LLM agents in strategy games. Keep them when you change the code.

- **The LLM stays out of the game loop.** Nothing the game needs waits for a model. A slow or failing endpoint costs you the advisor's answers, never the alerts.
- **Urgent events are rule-based.** Attacks, housing, idle workers and the like come from deterministic rules with cooldowns, not from a model.
- **The digest is compact Markdown grounded in computed facts.** Python computes costs, affordability, income and pace. The model is told to use only those facts and to name only options listed in the digest. It is not asked to calculate.
- **Plain text only.** No structured output and no tool calls, so small local servers work too.
- **Petra is the benchmark.** The digest and the review compare the player's pace to what Petra, the game's own AI, would have at the same difficulty. Every number in `pace.py` cites its source line in the game's AI.
- **Fail soft.** A torn file, an unreadable response or a missing optional field skips that item. It never stops the advisor.

## Modes

A mode changes the prompt text and the tip interval. There is no separate code path. The mode is set in the config.

| Mode | Tips | Answers |
|---|---|---|
| `advisor` (default) | Every 180 game seconds, prefers silence | At most three sentences, concrete |
| `coach` | Every 90 game seconds, always the next step | At most three sentences, names the next step |
| `teacher` | Every 180 game seconds | At most four sentences, explains why |

`tip_interval` in the config overrides the mode's pace. See [Configuration](../configuration.md).
