# Troubleshooting

## `zeroaid check`

Run this first. It tests each part of the setup and prints one line per test. Each endpoint gets one short request, which a cloud provider bills like any other call.

```text
PASS  0 A.D. mods folder: /path/to/0ad/mods
PASS  zeroaid mod installed: zeroaid install-mod
PASS  zeroaid enabled in the game's config: /path/to/user.cfg
PASS  LLM: OK
PASS  text-to-speech: 31244 bytes
PASS  speech-to-text: ''
```

(The detail after each name is for orientation. Yours will differ.) The command exits with an error if any line says `FAIL`.

| Line | What it tests | If it fails |
| --- | --- | --- |
| 0 A.D. mods folder | The game's `mods` folder exists. | The game folder is elsewhere. Set `game_dir` in your config, or start the game once. |
| zeroaid mod installed | `mods/zeroaid/mod.json` exists. | Close the game and run `zeroaid install`. |
| zeroaid enabled in the game's config | `user.cfg` lists the mod. | Run `zeroaid install`. If it still fails, the path in the detail is not where your game keeps `user.cfg`. |
| LLM | A one-line request to `[llm]` works. | See [Endpoint unreachable](#endpoint-unreachable). |
| text-to-speech | `[tts]` can speak a word. | The same. Check `voice`, `model`, `api`. |
| speech-to-text | `[stt]` can transcribe a second of silence. | The same. |
| voice | The speech keys could not be read. | A keychain entry is missing or locked. See [API keys](configuration.md#api-keys). |
| LLM API key, STT API key, TTS API key | Shown only as `FAIL  ... withheld from <url>: use https or a loopback host`: the endpoint is plain `http` and not on your machine, so the key is not sent. | Use an `https` URL or a loopback address such as `localhost`. See [API keys](configuration.md#api-keys). |

A config with an unknown key prints `FAIL  Invalid config <path>` and the offending key.

## Common failures

### The advisor never speaks

1. Run `zeroaid check` and fix every `FAIL`.
2. Make sure the mod is on. In 0 A.D., open Settings, Mod Selection, select `zeroaid`, Enable, then Save and Restart. `zeroaid install` does this for you in `user.cfg`, but a game that was open at the time may have overwritten it.
3. Start a **single-player** match. The mod does nothing in multiplayer, and says so in chat.
4. Run `zeroaid status` during the match (see [Where to look](#where-to-look)).

### The mod is not enabled

`zeroaid check` says `FAIL  zeroaid enabled in the game's config`, or the mod does not show in the game. Close the game and run `zeroaid install`. Or enable it by hand in the game: Settings, Mod Selection, `zeroaid`, Enable, Save and Restart.

### The game must be closed for `zeroaid install`

`zeroaid install` and `zeroaid uninstall` print `Close 0 A.D. first` while the game runs. Quit the game completely, then run the command again. `zeroaid install-mod` only copies files and does not check.

### Endpoint unreachable

- Test the URL yourself, for example `curl <base_url>/models`. The `base_url` must include the API prefix, usually `/v1`.
- For a local server, check that it is running and that nothing blocks the port.
- Check the API key. An endpoint that rejects the key looks the same as one that is down. See [API keys](configuration.md#api-keys).
- A slow model times out. Raise `llm_timeout` (spoken answers), `tip_timeout` (tips, civ brief) or `audio_timeout` (speech).
- During a match, a failed question is answered with "The advisor is unavailable, Your Highness. Alerts continue." Alerts do not use the model, so they keep working.
- A failed transcription is answered with "I could not understand you, Your Highness. Speech recognition is unavailable.": the `[stt]` endpoint did not answer. The same checks apply.

### No microphone permission

If you hear "I cannot hear you" or "I heard nothing", the advisor cannot use the microphone.

- **macOS.** Open System Settings, Privacy and Security, Microphone, and allow zeroAiD (or your terminal, if you run `zeroaid run` by hand). macOS asks the first time you hold the talk key.
- **Windows and Linux.** Check that an input device exists and that the system's microphone privacy setting lets desktop apps use it.

You can run without a microphone in [text-only mode](configuration.md#text-only-mode).

### state.json version warning

If the log says `state.json is not v4: run zeroaid install-mod`, the mod in the game folder does not match the program. This happens after an upgrade. Close the game and run `zeroaid install-mod` (or `zeroaid install`).

### The advisor is already running

`zeroaid is already running (see: zeroaid status).` means another advisor holds the single-instance lock, a file named `zeroaid.lock` in the default config folder (it stays there even with `--config`). The operating system drops the lock when the advisor exits or dies. Normally this is the service, or a copy you started by hand.

- Run `zeroaid status`. If it says `Advisor: running`, nothing is wrong. That advisor serves your match.
- If you started `zeroaid run` by hand, the service finds it running and stays out of the way. That is intended.

### The talk key does nothing

- The default is `Shift+S`. A `hotkey.zeroaid.talk` line in `user.cfg` overrides it: check that it names a valid key, and that the game does not use the same key for something else.
- Version 0.1.0 left `hotkey.zeroaid.talk = "Quote"` in `user.cfg`, which still wins over the new default. Run `zeroaid install` again with the game closed, or delete the line.
- The key only works in a match, and only with `voice = true`.
- Check `zeroaid status`: the advisor must be running.

### I changed the config and nothing changed

The advisor reads the config when it starts. Close the game and run `zeroaid install` again to restart it (on Windows, log out and in). The service always uses the default config path, not one given with `--config`.

## Where to look

**`zeroaid status`** shows whether the advisor service is registered, whether the advisor runs, whether the hub is registered and reachable (`--port <n>` for a hub on another port), and the last 10 lines of the log.

**The service log.** The log is where the advisor prints what it does and why a call failed.

| OS | Advisor | Hub |
| --- | --- | --- |
| macOS | `~/Library/Logs/zeroaid.log` | `~/Library/Logs/zeroaid-hub.log` |
| Linux | `journalctl --user -u zeroaid -n 50` | `journalctl --user -u zeroaid-hub -n 50` |
| Windows | The minimised console window, in the taskbar | The minimised console window titled "zeroaid hub" |

When a macOS service log passes 10 MB, it moves to `<name>.log.1` when the advisor exits, and the next launch begins a new file. The hub log is not rotated; delete it if it grows.

**`advisor.jsonl`** sits beside your config, one line per tip, answer and civ brief, with the game time, the mode, the latency and the token counts. A tip that had nothing to say is logged too. Use it to see whether the model answered, and how long it took. What it stores and how it grows is in [Privacy](privacy.md#what-is-stored-locally).

**Run it by hand.** To see the output live, run `zeroaid run` in a terminal before the match starts. The service then stays out of the way. It prints the connection state ("Waiting for a 0 A.D. match", "Connected to the match", "No game updates for 10 s") and every line it says. A failure in one snapshot, in the review or in a call to the model is logged as a warning (at most once a minute) and does not stop the advisor.

If you still cannot find the cause, [open an issue](https://github.com/maximiliancw/zeroAiD/issues) with the output of `zeroaid check` and the last log lines. Remove API keys and personal paths first.
