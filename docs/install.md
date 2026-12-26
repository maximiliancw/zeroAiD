# Install

## Requirements

- **0 A.D. 0.28** (the mod needs 0.28.0 or newer).
- **[uv](https://docs.astral.sh/uv/)**, which installs the `zeroaid` command and brings its own Python (3.12 or newer).
- **An OpenAI-compatible endpoint** for the language model: a cloud provider, or a local server such as `llama-server`. See [Configuration](configuration.md).
- **A microphone**, if you want to ask questions by voice. Without one, run in [text-only mode](configuration.md#text-only-mode).
- **Speech endpoints** for speech-to-text and text-to-speech, again cloud or local. Not needed in text-only mode.

!!! note
    Models with about 8B parameters or fewer suit a 16 GB machine.

## Install zeroAiD

1. Install uv, then install the program:

    ```sh
    uv tool install zeroaid
    ```

    The advisor needs a permanent install. `zeroaid install` refuses to run from a throwaway `uvx` environment.

2. Create the config file and fill in your endpoints. `zeroaid --help` shows its path, and [Configuration](configuration.md) has examples. Then test it:

    ```sh
    zeroaid check
    ```

    Every line should say `PASS`. If one says `FAIL`, see [Troubleshooting](troubleshooting.md). (Before you run `zeroaid install`, the mod lines of the check fail: that is expected.)

3. Close 0 A.D., then run:

    ```sh
    zeroaid install
    ```

    This does four things:

    - copies the mod into the game's `mods` folder,
    - enables it in the game's `user.cfg` (the first change keeps a backup, `user.cfg.zeroaid-backup`, next to it),
    - registers the advisor to start with your matches,
    - starts the service.

    It appears as "zeroAiD" in your system's background items.

4. Open 0 A.D. as usual and start a single-player match. The advisor starts by itself. Hold the talk key to ask a question; see [Playing with the advisor](usage.md).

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
    - Windows is community-tested, and the paths for the game folder and `user.cfg` are not verified. Run `zeroaid check` and read the paths it prints.

=== "Linux"

    - The advisor is a systemd user unit pair, `zeroaid.path` and `zeroaid.service` in `$XDG_CONFIG_HOME/systemd/user` (default `~/.config/systemd/user`). The path unit starts the service when `state.json` changes.
    - The config lives in `$XDG_CONFIG_HOME/zeroaid/config.toml` (default `~/.config/zeroaid/config.toml`). The game's data lives in `$XDG_DATA_HOME/0ad` (default `~/.local/share/0ad`).
    - Read the log with `journalctl --user -u zeroaid -n 20`.
    - Linux is community-tested, and the path of the game's `user.cfg` is not verified. Run `zeroaid check` and read the paths it prints.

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
