# Testing

Tests run offline. They never call an LLM, a speech endpoint or the real game.

## Layout

All tests are under `tests/`, one file per module, and use `pytest`.

| File | Covers |
|---|---|
| `test_bridge.py` | Reading `state.json` (including wrong-typed fields), match changes, the constant-size `advice.json`, `talk.json` and its rate limit |
| `test_alerts.py` | Each alert rule, its trigger and its cooldown |
| `test_digest.py` | The Markdown report, rendered from recorded snapshots |
| `test_advisor.py` | LLM calls against a stub client: answers, tips, `NONE` handling |
| `test_runner.py` | The match loop in `cli.py`: alerts, tips, errors from the endpoints |
| `test_cli.py` | The subcommands: `init`, `run`, `check`, `install`, `install-mod`, `uninstall`, `status`, `hub`, `review`; the `--version` flag |
| `test_version.py` | `mod.json` and `pyproject.toml` carry the same version |
| `test_config.py` | Config parsing, rejected unknown keys, per-OS folders |
| `test_service.py` | Login service files per OS, `user.cfg` editing, the single-instance lock |
| `test_voice.py` | Push-to-talk, speech endpoints and the speech priority queue |
| `test_pace.py` | Petra's pace rules, checked against recorded snapshots |
| `test_review.py` | The post-match review: the 30 s sample grid, phase samples, recovery of unfinished matches |
| `test_commands.py` | Command statistics from a replay file |
| `test_history.py`, `test_insights.py` | The hub's data layer and insight rules |
| `test_hub_app.py` | The hub's pages, rendered with Streamlit's `AppTest` |
| `test_mod_js.py` | The mod's JavaScript, run under Node (see below) |

Helpers sit next to the tests and are on the import path through `pythonpath = ["tests"]` in `pyproject.toml`:

- `snapshots.py` builds current-version snapshots. `snap(t, **fields)` makes one, `economy(...)` makes a series with a given income.
- `replay.py` writes a miniature `commands.txt`.
- `hubdata.py` writes realistic hub data on disk: matches, reviews, command stats and an advisor log.

## Running tests

```sh
uv run pytest                       # everything
uv run pytest -q tests/test_alerts.py
uv run pytest tests/test_alerts.py -k housing
uv run pytest -x --lf               # stop at the first failure, rerun the last failures
```

The full gate with the linters is on the [Contributing](index.md#the-gate) page.

## Recorded fixtures

`tests/fixtures/skirmish.jsonl` and `skirmish_late.jsonl` are real `state.json` sequences, one snapshot per line, recorded from matches against Petra. `test_digest.py` and `test_pace.py` replay them, so the digest and the pace rules are checked against what the mod actually writes and not against hand-made data. `skirmish.jsonl` is the first minutes of a match. `skirmish_late.jsonl` is a late-game snapshot.

Record a new one with the acceptance script (see below):

```sh
uv run python scripts/acceptance.py --seconds 90 --record tests/fixtures/skirmish.jsonl
```

Record again whenever the snapshot format changes, and check that the tests still pass. Do not edit a recorded file by hand.

## The mod tests

`test_mod_js.py` runs `zeroaid.js` under Node against small stubs of the game's GUI API. The stubs are the `.mjs` harnesses in `tests/fixtures/`, one per area: `mod_threats.mjs`, `mod_options.mjs`, `mod_civtechs.mjs`, `mod_hotkeys.mjs` and `mod_chat.mjs`. Each prints JSON that the test compares with the expected result. `mod_threats.json` holds the golden threat groups.

Without Node on the path the whole file is skipped. CI has Node, so install it locally if you touch the mod. A stub only knows the parts of the game API the mod calls, so when the mod starts to use a new call, add it to the stub.

## The acceptance script

`scripts/acceptance.py` plays a real match. It cannot run in CI.

```sh
uv run python scripts/acceptance.py --seconds 90
```

It needs a 0 A.D. install at the macOS default path (`--binary` points elsewhere) and no other running 0 A.D., because instances share the log file the script reads. It installs the mod, launches an autostart skirmish against Petra with `zeroaid.debug` set, posts one advice line and watches `state.json` for `--seconds`. Then it prints `PASS` or `FAIL` for each check and exits non-zero if any failed:

- snapshots keep coming, with a rising `seq`;
- only visible enemies are exported (the fair-play check);
- the advice line was shown in the game;
- the game log holds no errors and no zeroAiD warnings;
- option names are untranslated English;
- the median `buildMs` is below 20.

Run it after changes to the mod or to the file contract.

## The single-instance lock

The advisor takes a lock file, `zeroaid.lock`, next to the default `config.toml` whatever `--config` says (`fcntl.flock` on macOS and Linux, `msvcrt.locking` on Windows). No test binds a network port. The tests that take the real lock, `test_lock_is_exclusive_until_released` in `test_service.py` and `test_run_exits_when_already_running` and `test_run_writes_the_review_when_interrupted` in `test_cli.py`, point the config folder at a temporary directory, so they run in a sandbox or container without any special setting and never touch your real lock.

## CI

Every action is pinned to a commit, and every job gets only the permissions it needs.

| Workflow | When | What it does |
| --- | --- | --- |
| `ci.yml` | pull requests, `main`, releases | `ruff` and `ty`; `pytest` on Ubuntu (Python 3.12 to 3.14); builds the wheel, installs it and checks that it carries the mod and its data files. macOS is covered by the maintainer's own runs; nobody has run the product on Windows, so CI does not test there. |
| `security.yml` | pull requests, `main`, weekly | `zizmor` audits the workflows, `uv audit` checks the locked dependencies for known vulnerabilities. |
| `docs.yml` | pull requests that touch the docs, `main` | Builds this site in strict mode; deploys it from `main`. |
| `dependabot-automerge.yml` | Dependabot's pull requests | Merges minor and patch updates of the dev tools once the required checks pass. Runtime dependencies and actions wait for a review. |
| `release.yml` | a `v*` tag | See below. |

`CI OK` and `Security OK` are the checks of `ci.yml` and `security.yml` that the branch rules require. The Ubuntu jobs install `libportaudio2`, which the `sounddevice` import needs.

The repository settings that GitHub does not read from files are in `scripts/github-settings.sh`.

## Release

1. Run `uv version --bump minor` (or `patch`), set the same version in `src/zeroaid/mod/zeroaid/mod.json` (`test_version.py` checks that they match), add the release to `CHANGELOG.md`, and merge that change.
2. Tag the merge commit and push the tag, for example `git tag v0.2.0 && git push origin v0.2.0`.
3. Approve the `pypi` deployment on the workflow run.

`release.yml` runs the CI gate, checks that the tag matches the version, publishes to PyPI with trusted publishing and attestations, and creates the GitHub release with generated notes.
