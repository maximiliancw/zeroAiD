# Install

## Requirements

- **0 A.D. 0.28** or newer, from [play0ad.com](https://play0ad.com/download/).
- **[uv](https://docs.astral.sh/uv/)**, which installs the `zeroaid` command and brings its own Python (3.12 or newer).
- **An OpenAI-compatible endpoint** for the language model: a cloud provider, or a local server such as `llama-server`. See [Configuration](configuration.md).
- **A microphone**, if you want to ask questions by voice. Without one, run in [text-only mode](configuration.md#text-only-mode).
- **Speech endpoints** for speech-to-text and text-to-speech, again cloud or local. Not needed in text-only mode.

!!! note "Local models share the machine with the game"
    A model server on the same machine competes with 0 A.D. for memory and the GPU. Models with about 8B parameters or fewer suit a 16 GB machine; a cloud endpoint leaves the whole machine to the game.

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
