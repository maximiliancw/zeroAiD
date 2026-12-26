# zeroAiD

An advisor for single-player [0 A.D.](https://play0ad.com) matches. It warns you instantly when something needs attention, answers spoken questions, and now and then offers a strategy tip. It works with any OpenAI-compatible API, cloud or self-hosted, for the language model, speech-to-text and text-to-speech.

> STATUS: WORK IN PROGRESS. Tested on macOS with 0 A.D. 0.28.0; Windows and Linux are community-tested.

## Quick start

1. Install [uv](https://docs.astral.sh/uv/), then `uv tool install zeroaid`.
2. Create the config file (`zeroaid --help` shows its path) from the examples in the docs.
3. Run `zeroaid check`.
4. Close 0 A.D., then run `zeroaid install`.
5. Start a single-player match. Hold the talk key (right of `L`) to ask a question.

## Documentation

https://maximiliancw.github.io/zeroAiD/

It covers install, configuration, usage, the analytics hub, troubleshooting, and privacy and fair play. The mod does nothing in multiplayer and sees only what you see.

## Development

```sh
uv run pytest && uv run ruff format --check && uv run ruff check && uv run ty check
```

See the [contributing docs](https://maximiliancw.github.io/zeroAiD/contributing/) for the architecture, the mod and the test setup.

## License

[MIT](LICENSE)
