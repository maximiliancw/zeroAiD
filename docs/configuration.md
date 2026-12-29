# Configuration

zeroAiD reads one TOML file. `zeroaid init` asks for your endpoints and writes the file at the path below, with every key explained in a comment. `zeroaid init --defaults` writes the commented template to fill in by hand. DeepSeek's speech tools (`api = "deepseek"`, see [below](#reasoning-models-and-deepseek)) are a manual edit.

## Where the file lives

| OS | Default path |
| --- | --- |
| macOS | `~/Library/Application Support/zeroaid/config.toml` |
| Windows | `%APPDATA%\zeroaid\config.toml` |
| Linux | `$XDG_CONFIG_HOME/zeroaid/config.toml` (default `~/.config/zeroaid/config.toml`) |

`zeroaid --help` prints the path for your machine. Your reviews (`reviews/`) and the advisor log (`advisor.jsonl`) are kept in the same folder. The single-instance lock file, `zeroaid.lock`, always sits in this default folder, even when `--config` points elsewhere: there is one advisor per machine.

After you change the file, run `zeroaid check` to test it. The advisor reads the config when it starts, so a change applies from the next match. To restart a running advisor, close the game and run `zeroaid install` again (on Windows, log out and in).

## Example: cloud

The API key comes from the environment variable `OPENAI_API_KEY`.

```toml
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
```

## Example: local

For example `llama-server` for the model and `mlx-audio` (macOS) or `speaches` for speech.

```toml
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
```

## Text-only mode

If you do not want to talk to the advisor, set `voice = false` at the top of the file and leave out `[stt]` and `[tts]`. Alerts and tips then appear only in the game's chat, and you cannot ask questions.

```toml
voice = false

[llm]
base_url = "http://localhost:8080/v1"
model = "<local model name>"
```

With `voice = true` (the default), both `[stt]` and `[tts]` are required.

## All keys

An unknown key is an error, not ignored. That includes a typo and a key under the wrong table header. `zeroaid check` prints `FAIL` and the offending key, and `zeroaid run` refuses to start.

### Top level

Put these before the first `[table]` header.

| Key | Default | Meaning |
| --- | --- | --- |
| `voice` | `true` | Speak alerts and tips, and listen for questions. Needs `[stt]` and `[tts]`. |
| `mode` | `"advisor"` | `"advisor"`, `"coach"` or `"teacher"`. See [the three modes](usage.md#the-three-modes). |
| `tip_interval` | mode's pace | Game seconds between tips. Overrides the mode: 180 for advisor and teacher, 90 for coach. |
| `civ_brief` | `true` | Speak a summary of your civilization's bonuses at the start of a match. |
| `llm_timeout` | `15` | Seconds to wait for a spoken answer to start. |
| `tip_timeout` | `40` | Seconds to wait for a tip or the civ brief. They arrive in one piece, after the model has finished thinking. |
| `audio_timeout` | `10` | Seconds to wait for speech-to-text or text-to-speech. |
| `game_dir` | OS default | The folder where 0 A.D. keeps its user data (the one that holds `mods/`). Set it if the game lives elsewhere. |
| `llm` | required | The language model endpoint. |
| `stt` | none | The speech-to-text endpoint. |
| `tts` | none | The text-to-speech endpoint. |
| `alerts` | defaults | Alert thresholds and cooldowns. |

The default game folder is `~/Library/Application Support/0ad` on macOS, `~/Documents/My Games/0ad` on Windows and `$XDG_DATA_HOME/0ad` (default `~/.local/share/0ad`) on Linux. The Windows path is unverified.

### `[llm]`, `[stt]` and `[tts]` (endpoints)

All three share these keys.

| Key | Default | Meaning |
| --- | --- | --- |
| `base_url` | required | The API's base URL, for example `https://api.openai.com/v1`. |
| `model` | none | The model name. Required, except when `api = "deepseek"`. |
| `api` | `"openai"` | `"openai"` or `"deepseek"`. For `[stt]` and `[tts]` only: `"deepseek"` uses DeepSeek's own speech tools, which are not OpenAI-compatible. |
| `api_key_env` | `"OPENAI_API_KEY"` | The environment variable that holds the API key. |
| `api_key_keychain` | none | A macOS keychain service name. Wins over `api_key_env`. |
| `reasoning` | `false` | `[llm]` only. The server leaves `<think>` blocks in the reply: hold speech until the model has finished thinking. |
| `max_tokens` | unset | `[llm]` only. Caps a reply; unset sends nothing and the server's default applies. DeepSeek and local servers count thinking tokens against it, and a high-effort tip thinks for about 1800 tokens before it writes, so stay above 4096 or tips arrive empty. |
| `answer_effort` | none | `[llm]` only. Thinking effort for spoken answers: `"off"`, `"low"`, `"high"` or `"max"`. Unset sends nothing. |
| `tip_effort` | none | `[llm]` only. The same, for tips and the civ brief. |

### `[tts]` (additional keys)

| Key | Default | Meaning |
| --- | --- | --- |
| `voice` | `"female"` | `"male"`, `"female"`, or the speech server's own voice name. |
| `alert_voice` | none | A second voice for alerts, so they stand out from tips. Same values as `voice`. |

`"male"` and `"female"` map to `onyx` and `nova` with `api = "openai"`, and to `tide` and `stella` with `api = "deepseek"`.

### `[alerts]`

Cooldowns are in game seconds. What each alert means is explained in [Playing with the advisor](usage.md#what-the-advisor-warns-about).

| Key | Default | Meaning |
| --- | --- | --- |
| `attack_cooldown` | `30` | Minimum time between attack alerts. |
| `army_min_units` | `5` | An enemy group must have at least this many units to count as an army. |
| `army_max_dist` | `60` | An enemy group counts as near when it is within this distance of one of your buildings, in game distance units. |
| `army_cooldown` | `60` | Minimum time between army alerts for the same enemy. |
| `housing_margin` | `2` | Warn when the population is within this many units of the cap. |
| `housing_cooldown` | `120` | Minimum time between housing alerts. |
| `pace_cooldown` | `600` | Minimum time between alerts that your population cap is below Petra's pace. |
| `idle_min` | `3` | Warn when at least this many workers are idle. |
| `idle_cooldown` | `180` | Base time between idle-worker alerts, and between idle civic center alerts. A count that stays the same is repeated less often. |
| `float_threshold` | `1000` | A resource above this amount counts as banked. |
| `float_seconds` | `30` | How long it must stay above the threshold before an alert. |
| `float_cooldown` | `300` | Minimum time between banked-resource alerts. |
| `phase_cooldown` | `120` | Minimum time between "you can afford the next phase" alerts. |
| `income_drop` | `0.25` | Warn when income falls by this fraction (0.25 is 25 %). |
| `income_cooldown` | `180` | Minimum time between income alerts. |
| `income_quiet` | `60` | Seconds after a fight during which the income and idle-worker alerts stay silent. |

## API keys

Every endpoint reads its key from the environment variable named by `api_key_env` (default `OPENAI_API_KEY`). Give different endpoints different variables if they use different keys:

```toml
[llm]
base_url = "https://api.deepseek.com"
model = "<model>"
api_key_env = "DEEPSEEK_API_KEY"
```

zeroAiD sends the key only to an `https` URL or to `localhost` (or another loopback address). For any other `http` URL it sends `none` and logs one warning for that endpoint, so a key never crosses the network in clear text. A keychain entry for such an endpoint is not read.

A local server usually ignores the key. If the variable is unset, zeroAiD sends `none`.

!!! note
    The advisor starts from a background service, not from your terminal. A variable that you only set in a shell profile may not reach it. If the endpoint rejects the key only when the service runs, use the keychain (macOS) or set the variable system-wide.

### macOS keychain

On macOS, an endpoint can read its key from the keychain instead:

```toml
[llm]
base_url = "https://api.openai.com/v1"
model = "<model>"
api_key_keychain = "zeroaid-openai"
```

Create the entry once. `security` prompts for the key, so it does not end up in your shell history:

```sh
security add-generic-password -s zeroaid-openai -w
```

zeroAiD reads each keychain entry once and remembers it until it exits. A read that takes longer than 10 seconds fails, so a locked keychain cannot hang the advisor. Allow access when macOS asks.

## Reasoning models and DeepSeek

**Reasoning models.** Some models, such as Qwen3 in thinking mode or DeepSeek-R1 distills, leave `<think>` blocks in the reply. Add `reasoning = true` under `[llm]`. Answers are then spoken only after the model has finished thinking. Thinking takes time, so you may want to raise `llm_timeout`.

**DeepSeek.** DeepSeek thinks by default, at high effort. Choose the effort per request kind with `answer_effort` and `tip_effort` under `[llm]`: `"off"`, `"low"`, `"high"` or `"max"`. A good start is `"low"` for spoken answers, which you wait for, and `"high"` for tips, which nobody waits for. Leave both out for other providers.

DeepSeek's speech tools are not OpenAI-compatible. Set `api = "deepseek"` under `[stt]` and `[tts]`. `model` is not needed there.

```toml
[llm]
base_url = "https://api.deepseek.com"
model = "<model>"
api_key_env = "DEEPSEEK_API_KEY"
answer_effort = "low"
tip_effort = "high"

[stt]
base_url = "<DeepSeek speech base URL>"
api = "deepseek"
api_key_env = "DEEPSEEK_API_KEY"

[tts]
base_url = "<DeepSeek speech base URL>"
api = "deepseek"
api_key_env = "DEEPSEEK_API_KEY"
voice = "female"
```

## Several configs

`--config <file>` makes a command use that file instead of the default:

```sh
zeroaid --config ~/zeroaid-local.toml check
zeroaid --config ~/zeroaid-local.toml run
```

The reviews, the advisor log and the hub all live beside the config file in use, so a second config keeps its own history. The lock file does not move: two configs cannot run two advisors at once.

!!! warning
    The login service that `zeroaid install` registers always uses the default config. `--config` applies to the commands you run yourself, including `zeroaid hub`. To use a second config during matches, run `zeroaid --config <file> run` in a terminal before the match starts. The service then finds the advisor already running and stays out of the way.
