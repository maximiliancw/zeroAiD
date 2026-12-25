# zeroAiD

An advisor for single-player [0 A.D.](https://play0ad.com) matches. It warns you instantly when
something needs attention, answers spoken questions, and now and then offers a strategy tip.
It works with any OpenAI-compatible API, cloud or self-hosted, for the language model,
speech-to-text and text-to-speech.

> STATUS: WORK IN PROGRESS. Tested on macOS with 0 A.D. 0.28.0; Windows and Linux are
> community-tested.

## How it works

A small 0 A.D. mod writes what you can see (never what the fog of war hides) to a file every
two seconds, and shows the advisor's lines in chat. The `zeroaid` program reads that file,
raises alerts by fixed rules, and asks the language model for answers and tips. The report the
model sees carries Petra's own pace at the match's difficulty and what Petra's rules would have
built by now in the player's place, so the tips teach the player to match the bot, then beat it.
The mod does nothing in multiplayer.

## Analytics hub

`zeroaid hub` opens a local web app (Streamlit) built from the files the advisor already keeps
beside the config. Streamlit is an optional extra: install with `uv tool install "zeroaid[hub]"`
to have it (the advisor alone stays small). The hub shows a dashboard of your trends across
matches, insights with advice for the next match, a filterable table of all matches, a detail
page per match (population over time, the review, command stats, what the advisor said) and a
log of every tip and answer. It runs only on `127.0.0.1` (port 8521, `--port` changes it), reads
those files and never calls the language model.

`zeroaid hub --install` keeps it running as a login service (like the advisor, it needs the
`uv tool install`, here with the `[hub]` extra); `zeroaid hub --uninstall` removes it, and so does
`zeroaid uninstall`. `zeroaid status` shows whether the hub is registered and reachable.

## Install

1. Install [uv](https://docs.astral.sh/uv/), then `uv tool install zeroaid`.
2. Create the config file (`zeroaid --help` shows its path) as below, and run `zeroaid check`.
3. Close 0 A.D., then run `zeroaid install`. It installs and enables the mod and registers the
   advisor (shown as "zeroAiD" in your system's background items). It starts by itself when a
   single-player match begins and exits a minute after it ends; nothing runs in between (on
   Windows it starts at login and waits). Open 0 A.D. as usual and start a match.
4. In a match, hold the talk key to ask a question: the key right of `L` (`'` on US keyboards,
   `Ä` on German ones). Choose another key with `hotkey.zeroaid.talk = "..."` in the game's
   `user.cfg`.

`zeroaid status` shows whether the advisor runs and its last log lines; `zeroaid review`
prints the review of the last finished match (written to `reviews/<match>.md` beside the
config); `zeroaid uninstall` removes the services (advisor and hub), the mod and its entry in
the game's config.
After changing the advisor config, run `zeroaid install` again to restart it (on Windows: log
out and in).

macOS asks for microphone access the first time you hold the talk key.

## Config

Cloud (API key in the environment variable `OPENAI_API_KEY`):

    [llm]
    base_url = "https://api.openai.com/v1"
    model = "<a small, fast chat model>"

    [stt]
    base_url = "https://api.openai.com/v1"
    model = "<a transcription model>"

    [tts]
    base_url = "https://api.openai.com/v1"
    model = "<a speech model>"
    voice = "male"

Local, e.g. `llama-server` for the model and `mlx-audio` (macOS) or `speaches` for speech:

    [llm]
    base_url = "http://localhost:8080/v1"
    model = "<local model name>"

    [stt]
    base_url = "http://localhost:8000/v1"
    model = "<local transcription model>"

    [tts]
    base_url = "http://localhost:8000/v1"
    model = "<local speech model>"
    voice = "<voice name>"

`[tts] voice` is `"male"` or `"female"` (default), or the speech server's own voice name.
`alert_voice`, same values, gives alerts a second voice so they stand out from tips.

Text only: set `voice = false` at the top and leave out `[stt]` and `[tts]`.

Other keys: `mode` (`"advisor"` default, `"coach"` or `"teacher"`); `tip_interval` in game
seconds, overriding the mode's pace (180 for advisor and teacher, 90 for coach);
`civ_brief = false` to skip the spoken summary of your civilization's bonuses at match start;
`llm_timeout` for spoken answers, `tip_timeout` for tips and the civ brief, `audio_timeout` for
speech, all in seconds; `game_dir` if 0 A.D. keeps its user data elsewhere. `[alerts]` takes the
fields of `AlertConfig` (cooldowns, `army_min_units`, `army_max_dist`, `idle_min`,
`float_threshold`, ...). The defaults are those of `Config` and `AlertConfig` in
`src/zeroaid/config.py`.
Each endpoint can name its key variable with `api_key_env`, or on macOS a keychain entry with
`api_key_keychain` (created with `security add-generic-password -s <name> -w`). The keychain is
read once per entry and then remembered, and a read that takes longer than 10 s fails.

An unknown key (a typo, or a key under the wrong table header) is an error, not ignored:
`zeroaid check` prints `FAIL` and the offending key, and `zeroaid run` refuses to start.

`--config <file>` makes every command use that file instead of the default. The reviews
(`reviews/`), the advisor log (`advisor.jsonl`) and the hub all live beside the config file in
use, so a second config keeps its own history.

Models with about 8B parameters or fewer suit 16 GB machines.

Reasoning models (e.g. Qwen3 in thinking mode, DeepSeek-R1 distills) whose server leaves
`<think>` blocks in the reply: add `reasoning = true` under `[llm]`, so answers are spoken only
after the model has finished thinking.

DeepSeek thinks by default, at high effort. Set `answer_effort` and `tip_effort` under `[llm]`
(`"off"`, `"low"`, `"high"` or `"max"`) to choose per request kind, e.g. `"low"` for spoken
answers and `"high"` for tips, which nobody waits for. Leave them out for other providers.
DeepSeek's speech tools are not OpenAI-compatible: set `api = "deepseek"` under `[stt]` and
`[tts]`; `model` is not needed.

## Privacy

Questions, answers and timings are logged to `advisor.jsonl` next to the config file in use and never
leave your machine, except as requests to the endpoints you configure.

## Development

    uv run pytest && uv run ruff format --check && uv run ruff check && uv run ty check
    uv run python scripts/acceptance.py   # macOS, launches the game

`prek install` runs the lint, format and type checks as git hooks. `uv tool install --editable .`
installs the working copy as the `zeroaid` command, which `zeroaid install` registers. After a
change under `src/zeroaid/mod/`, close the game and run `zeroaid install-mod`.
`uv run python scripts/acceptance.py --record <file>` captures the snapshot fixtures in `tests/`.

## License

MIT
