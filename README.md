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
raises alerts by fixed rules, and asks the language model for answers and tips. The mod
does nothing in multiplayer.

## Install

1. Install [uv](https://docs.astral.sh/uv/).
2. `uvx zeroaid install-mod`, then in 0 A.D.: Settings → Mod Selection → zeroaid → Enable →
   Save and Restart.
3. Create the config file (`uvx zeroaid --help` shows its path) as below.
4. `uvx zeroaid check`, then `uvx zeroaid run` and start a single-player match.

macOS asks for microphone access on first use, and the terminal needs Input Monitoring
(System Settings → Privacy & Security) for the push-to-talk key.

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
    voice = "alloy"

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

Text only: set `voice = false` at the top and leave out `[stt]` and `[tts]`.

Other keys: `hotkey` (default `"f8"`), `tip_interval` in game seconds (default 180),
`game_dir` if 0 A.D. keeps its user data elsewhere, and `[alerts]` thresholds
(see `src/zeroaid/config.py`). Each endpoint can name its key variable with `api_key_env`.

Models with about 8B parameters or fewer suit 16 GB machines.

Reasoning models (e.g. Qwen3 in thinking mode, DeepSeek-R1 distills) whose server leaves
`<think>` blocks in the reply: add `reasoning = true` under `[llm]`, so answers are spoken only
after the model has finished thinking.

## Privacy

Questions, answers and timings are logged to `advisor.jsonl` next to the config file and never
leave your machine, except as requests to the endpoints you configure.

## Development

    uv run pytest && uv run ruff check && uv run ty check
    uv run python scripts/acceptance.py   # macOS, launches the game

## License

MIT
