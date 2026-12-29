# Contributing

Thanks for helping. This page covers the setup, the checks every change has to pass and what a pull request needs. Read [Architecture](architecture.md) first if you want to know how the pieces fit.

## Set up

You need [uv](https://docs.astral.sh/uv/) and, for the mod tests, Node.js. Python 3.12 or newer is required.

```sh
git clone https://github.com/maximiliancw/zeroAiD
cd zeroAiD
uv sync
uv run prek install
uv tool install --editable .
```

`uv sync` installs the project and the dev tools, `prek` among them. `uv run prek install` registers the commit hook, which runs `ruff check`, `ruff format --check` and `ty check`. `uv tool install --editable .` puts a `zeroaid` command on your path that runs your working copy.

## The gate

Run this before you push. CI runs the same checks.

```sh
uv run pytest && uv run ruff format --check && uv run ruff check && uv run ty check
```

All four have to be green. See [Testing](testing.md) for how to run a subset.

## Working on the mod

The mod lives in `src/zeroaid/mod/`. The game reads the copy in its own mods folder, so a change in the repo has no effect until you install it:

```sh
zeroaid install-mod
```

Close 0 A.D. first. The game loads the mod when a match starts, so start a new match to see the change. The file contract between the mod and the program is described in [The mod and its files](mod.md).

The game's own source, including the GUI scripts the mod hooks into, is on [Wildfire Games' Gitea](https://gitea.wildfiregames.com/0ad/0ad). The GitHub mirror is archived, so do not use it. Modding questions go to the forum's [Game Modification](https://wildfiregames.com/forum/forum/18-game-modification/) section.

## Commits and pull requests

A comment starting with `ponytail:` marks a deliberate shortcut; it names the limit of the shortcut and what to do when that limit is reached. Leave such a comment when you take one, and remove it when you lift it.

Use [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`, with an optional scope, for example `fix(mod): drop Gaia attacks`.

A pull request should:

- do one thing and say what and why in its description;
- come with tests for new behavior or a fixed bug;
- pass the gate above;
- update the documentation when it changes what a user or a contributor sees, such as a config key, a command or the file contract.

Open a draft pull request early if you want feedback on a direction before you finish.

## Security issues

Do not open a public issue for a vulnerability. Follow [SECURITY.md](https://github.com/maximiliancw/zeroAiD/blob/main/SECURITY.md) instead.

## This documentation

The site is built with [Zensical](https://zensical.org/). Preview it locally and build it the way CI does:

```sh
uv run --only-group docs zensical serve
uv run --only-group docs zensical build --clean --strict
```

`--strict` turns warnings such as a broken link into errors. The site config is `zensical.toml`, the pages are under `docs/`.

## CI

The GitHub Actions workflows in `.github/workflows/` run the gate on every pull request and push to `main`, audit the workflows and dependencies, build and publish this site, and release to PyPI from a tag. [Testing](testing.md#ci) lists them with what each one does.
