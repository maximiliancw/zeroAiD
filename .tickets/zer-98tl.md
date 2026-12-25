---
id: zer-98tl
status: closed
deps: []
links: []
created: 2026-12-25T19:58:41Z
type: task
priority: 3
assignee: maximiliancw
---
# Ponytail audit: over-engineering backlog from the pre-v1 review



Unverified low findings from workflow wf_e20f15a3-619 (6 finders, skeptics only ran on medium and high). Each needs a quick check before fixing.

- src/zeroaid/advisor.py:185 (over-engineering) The advisor.jsonl fields `raw` (advisor.py:193) and `stale` (advisor.py:185) have no reader outside tests.
  Fix: If kept for debugging, say so in a comment. Otherwise drop both: remove `stale=True` and the `fields` branch (`fields = {'plan': self.plan} if lines else {...}`) and write `plan=self.plan`. Removes about 3 lines and the local `reply`.
- src/zeroaid/alerts.py:110 (over-engineering) Compatibility shims for the v1 and v2 snapshot formats exist, although the mod and the program ship together in one wheel.
  Fix: Set `STATE_VERSIONS = (3,)`, re-record the fixture with the current mod, and delete the three shims. Removes about 8-10 lines and a branch from each of options(), one_off(), phase alert and digest. If silent mod drift worries you, log 'mod is out of date, run zeroaid install' on a version mismatch instead of supporting old shapes.
- src/zeroaid/alerts.py:157 (over-engineering) Alert.key is read only by tests. Production uses only Alert.text.
  Fix: Fine to keep as an assertion surface. If simplifying, return `list[tuple[str, str]]` or yield texts and let tests read `_last`. Saves one dataclass (about 4 lines). Not worth doing unless the dataclass grows.
- src/zeroaid/cli.py:48 (over-engineering) The `zeroaid record` subcommand duplicates the --record option of scripts/acceptance.py. It is an undocumented developer tool that ships in the user CLI.
  Fix: Delete the subcommand and keep the acceptance --record. Removes about 17 lines from cli.py plus the `time` and `exchange_dir` import paths that become unused.
- src/zeroaid/cli.py:110 (over-engineering) Runner.say(speak=True) never receives speak=False. The parameter and its branch are dead.
  Fix: Remove the parameter. Removes 1 parameter and 1 condition term.
- src/zeroaid/cli.py:92 (over-engineering) `cfg.game_dir or game_dir()` is repeated in five places, and Config.exchange_dir() wraps the same fallback while a free function of the same name also exists.
  Fix: Add one `Config.game()` method (or make `game_dir` default non-None after validation) and use it everywhere. Removes about 5 repeated expressions.
- src/zeroaid/config.py:93 (over-engineering) Config.tip_interval is an override whose own comment says it is 'kept because older configs set it', but the README documents it as a current option, so the comment is wrong or the option is dead weight.
  Fix: Decide: either keep it and fix the comment, or drop `tip_interval` and `tip_seconds` and use `MODES[cfg.mode].tip_interval` at cli.py:128 and 150. That removes about 6 lines and one README sentence.
- src/zeroaid/config.py:125 (over-engineering) platform/env/home injection is copy-pasted across six functions and mixed with sys.platform monkeypatching in others. There are two seam styles for the same thing.
  Fix: Keep one style. Either a small `Env(platform, env, home)` value passed around, or plain sys.platform plus monkeypatch in tests. Removes about 15 lines of preamble. Taste-level, but it is the main source of noise in config.py.
- src/zeroaid/config.py:68 (over-engineering) AlertConfig has 16 knobs that no user config in this repo sets. The README refers to them only as 'see config.py', and 5 more tuning values live as module constants in alerts.py instead.
  Fix: Either keep one list of tunables in one place, or hold the cooldowns as module constants and expose only the few people change. Not a deletion for its own sake: the saving is the Config model plus 16 `c.` attribute reads, about 20 lines, if you drop the model entirely. Rank this as taste unless the knobs are truly never used.
- src/zeroaid/digest.py:105 (over-engineering) digest.render takes a `keys` parameter, but both callers just pass history[-1].get('hotkeys'). render already holds history[-1] as `s`.
  Fix: Read `s.get('hotkeys')` inside render and drop the parameter. Removes 1 parameter and 2 call-site arguments, about 4 lines.
- src/zeroaid/hub/history.py:266 (over-engineering) modes() and untagged() exist to display a one-off migration. Mode was added to the log later, so old records lack it.
  Fix: Drop the Modes section, `modes`, `untagged` and their tests once the untagged records no longer matter. Removes about 20 lines plus tests. If kept, delete only `untagged`.
- src/zeroaid/hub/views/_common.py:45 (over-engineering) The advisor log is parsed twice per refresh. history.load() parses it (history.py:188) and _common.records() parses the whole file again (_common.py:45-48).
  Fix: Have history.load return the whole log alongside the matches, or compute `records` from `matches() + orphans`. Removes the second cached function (about 6 lines) and one file parse per refresh. It also lets views/advisor.py:100-106 use the shared _common.page().
- src/zeroaid/hub/views/advisor.py:100 (over-engineering) Page construction is duplicated. advisor.page() reimplements _common.page(), and match.render's page object is rebuilt in two more places.
  Fix: Make every page `render(found)` (see the records finding), keep one registry of Page objects in app.py/_common and import it for page_link. Removes about 8 lines and the `PAGE` tuple.
- src/zeroaid/mod/zeroaid/gui/session/zeroaid.js:398 (over-engineering) Several exported snapshot fields and events have no production consumer in Python.
  Fix: Optional. Keep the acceptance fields (they are the acceptance check). Drop `defeat`/`won` and the `player` / enemies[].player fields if the report line is not wanted. Removes about 4 JS lines. Mostly dead weight in the snapshot, small in cost.
- src/zeroaid/modes.py:45 (over-engineering) spec() re-validates a mode that pydantic already validated. Mode (a Literal) also repeats the keys of MODES, so a new mode needs two edits.
  Fix: Use `MODES[mode]` directly (drop spec(), 5 lines). Optionally derive `Mode` from the dict keys by loading the config validator from MODES. Removes about 5 lines and one place to forget a new mode.
- src/zeroaid/review.py:160 (over-engineering) The sample fields own, foundations and researching are written to every sample but nothing in production reads them back.
  Fix: Drop the three keys and the test that asserts them. Removes 4 lines of code and one test, and shrinks the sample files. Keep them only if a replay or offline-evaluation feature is actually planned.
- src/zeroaid/service.py:263 (over-engineering) The main service file is found by building the whole service-file list with dummy arguments, while the hub has a dedicated hub_service_file().
  Fix: Add `service_file()` mirroring `hub_service_file()` and use it in both places. Net about +3/-2 lines. The dummy-argument calls go away.
- src/zeroaid/service.py:66 (over-engineering) acquire_lock(port=None) has an unused parameter. The same applies to wav_bytes(pcm, rate=RATE) in voice.py:114.
  Fix: Use the constants directly. Removes 2 parameters and 1 `or` expression.
- src/zeroaid/voice.py:134 (over-engineering) Voice builds an OpenAI client for both stt and tts even when api == 'deepseek', where the clients are never used. The deepseek path also re-runs api_key() on every request.
  Fix: Create the clients lazily (`functools.cached_property`) or only for api == 'openai'. Resolve the key once in __init__ and reuse it. Saves a subprocess per utterance, and the unused client objects disappear.

## Notes

**2026-12-25T22:45:51Z**

Worked all 19 findings. Fixed 15; kept 4 on purpose:
- alerts.py:157 Alert.key: read by tests in test_alerts, test_pace and others; not a small deletion.
- config.py:93 tip_interval: README documents it as a user option; only the comment was wrong, fixed.
- config.py:125 platform/env/home injection: ~15 test call sites inject it; monkeypatch would not be a net deletion.
- config.py:68 AlertConfig knobs: verified no config sets them; left as the one list of tunables (taste).
Also kept enemies[].player in the mod snapshot: the only bot identity in a recording, asserted by test_mod_js.
Beyond the list: STATE_VERSION is now 3 only (bridge, alerts, fixtures hand-converted to v3; skirmish_v2.jsonl renamed skirmish_late.jsonl), the mod's default options shape matches v3, history.load takes the parsed advisor log so the hub parses it once, one PAGES registry in hub/views/_common.py.
Not done (out of scope, possible follow-up): the ~15 defensive .get(..., default) reads in digest/alerts/pace/cli that only existed for pre-v3 snapshots; Config.game_dir as a default_factory instead of Config.game().
