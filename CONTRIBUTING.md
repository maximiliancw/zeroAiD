# Contributing to zeroAiD

Thanks for helping. The full guide is in the [contributor docs](https://maximiliancw.github.io/zeroAiD/contributing/).

- Set up with `uv sync`, `uv run prek install` and `uv tool install --editable .`.
- Before you push, run the gate. All four commands must pass:

  ```sh
  uv run pytest && uv run ruff format --check && uv run ruff check && uv run ty check
  ```

- Write commit messages as [Conventional Commits](https://www.conventionalcommits.org/), for example `fix(mod): drop Gaia attacks`.
- A pull request needs tests for what it changes, a green gate and updated docs.
- Report security problems privately, as described in [SECURITY.md](SECURITY.md), not in a public issue.
- The [code of conduct](CODE_OF_CONDUCT.md) applies to issues, pull requests and discussions here.
