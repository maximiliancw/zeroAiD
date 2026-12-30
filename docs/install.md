# Install

## Requirements

- **0 A.D. 0.28** or newer, from [play0ad.com](https://play0ad.com/download/).
- **[uv](https://docs.astral.sh/uv/)**, which installs the `zeroaid` command and brings its own Python (3.12 or newer).
- **A language model** behind an OpenAI-compatible API: a cloud provider, or a local server such as `llama-server`. See [Providers and cost](#providers-and-cost) below.
- **A microphone**, if you want to ask questions by voice. Without one, run in [text-only mode](configuration.md#text-only-mode).
- **Speech services** for speech-to-text and text-to-speech, again cloud or local. Not needed in text-only mode.

## Providers and cost

zeroAiD talks to three endpoints: the language model (`[llm]`), speech-to-text (`[stt]`) and text-to-speech (`[tts]`). Each can come from a different provider.

**Tested: DeepSeek.** The [DeepSeek API](https://platform.deepseek.com/) covers all three with one account and one key, and it is the setup zeroAiD is developed and tested with. [Configuration](configuration.md#reasoning-models-and-deepseek) has the complete example.

**Other cloud providers.** Any OpenAI-compatible chat, transcription and speech endpoint works, including OpenAI itself. They are not tested; if one does not, [open an issue](https://github.com/maximiliancw/zeroAiD/issues).

**On your own machine.** [Local servers](configuration.md#example-local) cost nothing per match but share the machine with the game. Models with about 8B parameters or fewer suit a 16 GB machine; a cloud endpoint leaves the whole machine to the game.

### What a match costs

!!! example "One player's bill, not a price list"
    Everything in this section is a single example: the maintainer's DeepSeek bill for 1 to 30 December 2026.

The setup: macOS with voice on, `deepseek-flash` as the model (`answer_effort = "low"`, `tip_effort = "high"`), DeepSeek speech-to-text and text-to-speech, and the advisor mode (a tip every three game minutes). The period covers about 32 hours of play on 18 days, including short test runs, with a median match of 31 minutes.

| Endpoint | Usage in the month | Cost |
| --- | --- | --- |
| Text-to-speech | 3,721 requests, 325,000 characters | 7.31 USD |
| Language model | 697 requests, 1.2 M input tokens (17 % cache hits), 0.74 M output tokens including thinking | 0.64 USD |
| Speech-to-text | 2 requests | < 0.01 USD |
| **Total** | **about 32 hours of play** | **7.95 USD** |

That is about 0.25 USD per hour of play, or about 0.12 USD for a 30-minute match. Speech is 92 % of it: a spoken line costs more than the thinking behind it. Of the spoken text, alerts made up about 60 %, tips and civilization briefs the rest. A tip costs about half a cent (around 1,900 tokens in, 1,100 out, 200 characters spoken; one tip in seven stays silent), a civilization brief about one cent. In [text-only mode](configuration.md#text-only-mode) only the model remains, about 0.02 USD per hour.

Spoken questions are not measured here: the month had 2 speech-to-text requests, and the advisor log holds no token counts for spoken answers. The month was also a development month with test runs and `zeroaid check` calls in it, prices are DeepSeek's of December 2026 including its off-peak discount, and how many alerts you hear depends on how you play.

What the advisor sends: a question is one speech-to-text, one model and one text-to-speech request. A tip and the civilization brief are one model and one text-to-speech request each. An alert is one text-to-speech request; its text comes from fixed rules. The review is computed from the match data and sends nothing. `zeroaid check` sends one short request to each endpoint.

## Install zeroAiD

Everything below is typed into a terminal: Terminal on macOS (in Applications, Utilities), Windows Terminal or PowerShell on Windows, your usual terminal on Linux.

1. Install uv by following [its instructions](https://docs.astral.sh/uv/getting-started/installation/), then install the program:

    ```sh
    uv tool install zeroaid
    ```

    The advisor needs a permanent install. `zeroaid install` refuses to run from a throwaway `uvx` environment.

2. Create the config file:

    ```sh
    zeroaid init
    ```

    It asks where your language model runs (OpenAI, or a local server such as `llama-server`), for the model names, for the name of the environment variable that holds your API key (on macOS also a keychain item), and whether you want to talk to the advisor. Enter accepts the suggested value. A model name you do not know yet can be left empty and filled in later. The file it writes explains every key in a comment; `zeroaid init --defaults` writes that commented template without asking, to fill in by hand. [Configuration](configuration.md) has complete examples for a cloud provider and for local servers.

3. Give the advisor your API key. A cloud provider shows it in your account settings, usually under "API keys". zeroAiD reads the key from the environment variable named in the config, `OPENAI_API_KEY` by default. The advisor starts from a background service, so the variable must be set for your user account, not only in one terminal window:

    - **macOS.** Put the key in the keychain instead; the service can read it there. See [API keys](configuration.md#macos-keychain).
    - **Windows.** `setx OPENAI_API_KEY "<your key>"`, then log out and in so the advisor sees it.
    - **Linux.** Write `OPENAI_API_KEY=<your key>` into `~/.config/environment.d/zeroaid.conf`, which systemd user services read, then log out and in.

    A local server usually needs no key.

4. Close 0 A.D., then run:

    ```sh
    zeroaid install
    ```

    This does four things:

    - copies the mod into the game's `mods` folder,
    - enables it in the game's `user.cfg` (the first change keeps a backup, `user.cfg.zeroaid-backup`, next to it),
    - registers the advisor to start with your matches,
    - starts the service.

    It appears as "zeroAiD" in your system's background items.

5. Test the setup:

    ```sh
    zeroaid check
    ```

    Every line should say `PASS`. If one says `FAIL`, see [Troubleshooting](troubleshooting.md). The check sends one short request to each endpoint, which a cloud provider bills like any other call.

6. Open 0 A.D. as usual and start a single-player match. The advisor starts by itself. Hold the talk key to ask a question; see [Playing with the advisor](usage.md).

!!! warning "Close the game first"
    `zeroaid install` and `zeroaid uninstall` refuse to run while 0 A.D. is open, because the game may overwrite its config on exit.

## Per-OS notes

=== "macOS"

    - The first time you hold the talk key, macOS asks for microphone access. Allow it for zeroAiD.
    - The advisor is a launchd agent. It starts when the mod writes `state.json` and exits a minute after the match ends.
    - API keys can live in the macOS keychain instead of an environment variable. See [API keys](configuration.md#api-keys).
    - Files: the agent is `~/Library/LaunchAgents/io.github.maximiliancw.zeroaid.plist`, the launcher is `~/Library/Application Support/zeroaid/zeroAiD`, and the log is `~/Library/Logs/zeroaid.log`.

=== "Windows"

    - Windows has no way to start a program when a file changes. `zeroaid install` puts `zeroAiD.cmd` in your Startup folder (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`). The advisor therefore starts at login, in a minimised console window, and waits for a match. It does not exit when idle.
    - After you change the config, log out and in again so the advisor restarts.
    - Environment variables for API keys must be set for your user account, not just in one terminal.
    - Windows is untested, and the paths for the game folder and `user.cfg` are not verified. Run `zeroaid check` and read the paths it prints. Reports are welcome.

=== "Linux"

    - The advisor is a systemd user unit pair, `zeroaid.path` and `zeroaid.service` in `$XDG_CONFIG_HOME/systemd/user` (default `~/.config/systemd/user`). The path unit starts the service when `state.json` changes.
    - The game's data lives in `$XDG_DATA_HOME/0ad` (default `~/.local/share/0ad`).
    - Read the log with `journalctl --user -u zeroaid -n 20`.
    - Linux is untested, and the path of the game's `user.cfg` is not verified. Run `zeroaid check` and read the paths it prints. Reports are welcome.

## Upgrade

```sh
uv tool upgrade zeroaid
zeroaid install
```

Run `zeroaid install` again with the game closed: it refreshes the mod in the game folder and restarts the service. A new version of the program with an old mod shows up as a `state.json` version warning. See [Troubleshooting](troubleshooting.md#statejson-version-warning).

## Uninstall

With the game closed:

```sh
zeroaid uninstall
uv tool uninstall zeroaid
```

`zeroaid uninstall` removes the advisor and hub services, the mod, and its entry in the game's config. On Windows it also stops a running advisor, but not the `zeroaid uninstall` command itself. Your advisor config, reviews and `advisor.jsonl` stay where they are. Delete the config folder yourself if you want them gone.
