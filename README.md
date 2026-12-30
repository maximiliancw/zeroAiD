# zeroAiD

[![CI](https://github.com/maximiliancw/zeroAiD/actions/workflows/ci.yml/badge.svg)](https://github.com/maximiliancw/zeroAiD/actions/workflows/ci.yml)
[![Docs](https://github.com/maximiliancw/zeroAiD/actions/workflows/docs.yml/badge.svg)](https://maximiliancw.github.io/zeroAiD/)
[![PyPI](https://img.shields.io/pypi/v/zeroaid)](https://pypi.org/project/zeroaid/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A voice advisor for single-player [0 A.D.](https://play0ad.com) matches. It watches what you can see, warns you the moment something needs attention, answers the questions you ask out loud, and reviews your game afterwards.

> "We need more houses, Your Highness. Our people have no room."
>
> "An enemy army approaches our civic center: 12 units, mostly infantry. Gather the soldiers at the civic center and ring the bell."
>
> "Your Highness, our income has fallen to 410 per minute. Our wood fell most."

> **Work in progress.** Tested on macOS with 0 A.D. 0.28.0 and the DeepSeek API. Windows and Linux are untested; reports are welcome.

## What you get

- **Alerts** the instant they matter: an attack on your base, an army nearby, a full population cap, idle workers, banked resources, a falling income. They come from fixed rules, not from a model, so nothing is slow or made up.
- **Answers.** Hold `Shift+S`, ask ("Why is my wood income low?"), release. The answer is spoken and shown in the game's chat.
- **Tips.** Every few minutes one strategy tip, measured against Petra, the game's own AI at your difficulty. Or silence, if nothing needs saying.
- **A civilization brief** at the start of the match.
- **A review** after each match, and a local [analytics hub](https://maximiliancw.github.io/zeroAiD/hub/) that charts your matches over time.

## What you need

- **0 A.D. 0.28** or newer, and a microphone. Without a microphone there is a [text-only mode](https://maximiliancw.github.io/zeroAiD/configuration/#text-only-mode).
- **A language model and speech services.** The tested setup is the [DeepSeek API](https://platform.deepseek.com/), which covers all three (chat, speech-to-text, text-to-speech) with one key. Any OpenAI-compatible API works too, as does a server on your own machine. [Providers and cost](https://maximiliancw.github.io/zeroAiD/install/#providers-and-cost) has a worked cost example.
- **[uv](https://docs.astral.sh/uv/getting-started/installation/)**, which installs the `zeroaid` command and brings its own Python.

## Quick start

1. `uv tool install zeroaid`
2. `zeroaid init`, and answer its questions. It writes a commented config file and prints its path.
3. Make your API key available to the advisor. The [install guide](https://maximiliancw.github.io/zeroAiD/install/) shows how for each OS.
4. Close 0 A.D., then `zeroaid install`.
5. `zeroaid check`. Every line should say `PASS`. It sends one short request to each endpoint, which a cloud provider bills.
6. Start a single-player match. Hold `Shift+S` and ask a question.

To remove it, with the game closed: `zeroaid uninstall`, then `uv tool uninstall zeroaid`.

## Documentation

- [Install](https://maximiliancw.github.io/zeroAiD/install/): requirements, step by step, per-OS notes, providers and cost.
- [Configuration](https://maximiliancw.github.io/zeroAiD/configuration/): complete examples for DeepSeek, other cloud APIs and local servers, every key.
- [Playing with the advisor](https://maximiliancw.github.io/zeroAiD/usage/): the talk key, the three modes, what it warns about, reviews.
- [Analytics hub](https://maximiliancw.github.io/zeroAiD/hub/), [Troubleshooting](https://maximiliancw.github.io/zeroAiD/troubleshooting/), [Privacy and fair play](https://maximiliancw.github.io/zeroAiD/privacy/).
- [Changelog](CHANGELOG.md): what each release changed.

## Fair play

zeroAiD sees only what you see: the mod leaves out everything the fog of war hides, and it does nothing in multiplayer. It is an unofficial fan project, not affiliated with or endorsed by Wildfire Games. Mods are discussed in the [Game Modification](https://wildfiregames.com/forum/forum/18-game-modification/) section of the 0 A.D. forum.

## Development

```sh
uv run pytest && uv run ruff format --check && uv run ruff check && uv run ty check
```

See the [contributing docs](https://maximiliancw.github.io/zeroAiD/contributing/) for the architecture, the mod and the test setup.

## License

[MIT](LICENSE)
