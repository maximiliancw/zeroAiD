# zeroAiD

[![CI](https://github.com/maximiliancw/zeroAiD/actions/workflows/ci.yml/badge.svg)](https://github.com/maximiliancw/zeroAiD/actions/workflows/ci.yml)
[![Docs](https://github.com/maximiliancw/zeroAiD/actions/workflows/docs.yml/badge.svg)](https://maximiliancw.github.io/zeroAiD/)
[![PyPI](https://img.shields.io/pypi/v/zeroaid)](https://pypi.org/project/zeroaid/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A voice advisor for single-player [0 A.D.](https://play0ad.com) matches. Fixed rules warn you the instant something needs attention, with no language model in the loop. Hold a key and ask a question; the answer is spoken and shown in the game's chat. Every few minutes the model offers one strategy tip, or stays quiet.

> "We need more houses, Your Highness. Our people have no room."
>
> "An enemy army approaches our civic center: 12 units, mostly infantry. Gather the soldiers at the civic center and ring the bell."
>
> "Your Highness, our income has fallen to 410 per minute. Our wood fell most."

It works with any OpenAI-compatible API for the language model, speech-to-text and text-to-speech: a cloud provider, or a server on your own machine. After each match it writes a short review, and a local [analytics hub](https://maximiliancw.github.io/zeroAiD/hub/) charts your matches over time.

zeroAiD is an unofficial fan project, not affiliated with or endorsed by Wildfire Games. It sees only what you see and does nothing in multiplayer; see [Privacy and fair play](https://maximiliancw.github.io/zeroAiD/privacy/). Mods are discussed in the [Game Modification](https://wildfiregames.com/forum/forum/18-game-modification/) section of the 0 A.D. forum.

> STATUS: WORK IN PROGRESS. Tested on macOS with 0 A.D. 0.28.0. Windows and Linux are untested; reports welcome.

## Quick start

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then `uv tool install zeroaid`.
2. Run `zeroaid init` and answer its questions: where the model runs, the model names, the name of your API key's variable. It writes a commented config file and prints its path; `--defaults` writes the template to fill in by hand instead. The docs have [complete examples](https://maximiliancw.github.io/zeroAiD/configuration/#example-cloud).
3. Close 0 A.D., then run `zeroaid install`.
4. Run `zeroaid check`. It sends one short request to each endpoint, which a cloud provider bills like any other call.
5. Start a single-player match. Hold the talk key to ask a question: `'` on a US keyboard, `Ä` on a German one (the key right of `L`).

The [install guide](https://maximiliancw.github.io/zeroAiD/install/) covers API keys, local models and the per-OS details.

## Uninstall

With the game closed: `zeroaid uninstall`, then `uv tool uninstall zeroaid`. Your config and match history stay; delete the config folder to remove them.

## Documentation

https://maximiliancw.github.io/zeroAiD/

It covers install, configuration, usage, the analytics hub, troubleshooting, and privacy and fair play.

## Development

```sh
uv run pytest && uv run ruff format --check && uv run ruff check && uv run ty check
```

See the [contributing docs](https://maximiliancw.github.io/zeroAiD/contributing/) for the architecture, the mod and the test setup.

## License

[MIT](LICENSE)
