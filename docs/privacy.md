# Privacy and fair play

## What leaves your machine

zeroAiD sends data only to the endpoints you put in your config. There is no telemetry, no account and no update check.

| Endpoint | What it receives |
| --- | --- |
| `[llm]` | A text report of your game as you see it, your recent conversation with the advisor (the last 8 exchanges or tips), and your question if you asked one. |
| `[stt]` | The audio of your question, recorded while you hold the talk key (at most 15 seconds). |
| `[tts]` | The text of what the advisor says, to be spoken. |

The API key is sent only to `https` URLs and loopback addresses such as `localhost`; to any other `http` URL zeroAiD sends the placeholder `none` instead.

If you use a local server for all three, nothing leaves your machine. If you use a cloud provider, that provider's terms apply to what you send. Pick the provider with that in mind.

The microphone is open only while you hold the talk key. The audio is held in memory, sent to `[stt]` and not written to disk.

The analytics hub listens on `127.0.0.1` only and never calls the language model. Its pages load no fonts or scripts from the internet.

## What is stored locally

Beside your config file (see [Configuration](configuration.md#where-the-file-lives)):

- `advisor.jsonl`: one line per tip, answer and civ brief, with the time, the mode, the latency, the token counts, and the question and the text the advisor said. It grows by about a kilobyte per tip or answer and is never rotated, because the hub reads all of it.
- `reviews/`: for each match, the sampled numbers (population, workers, phase every 30 game seconds and at each phase change), the review, and the command stats read from the game's own replay file.

Delete these files whenever you like. They are only read by `zeroaid review` and the hub. The game's own files are touched in two places: `zeroaid install` copies the mod into the game's `mods` folder and adds it to `user.cfg`, keeping a backup of that file next to it.

## Fair play

zeroAiD is meant to give you the help a good player gets from watching the screen, not an advantage from information the game hides.

- **Only what you see.** The mod reports your own state and the enemy units that are visible to you right now. Units hidden in the fog of war or outside your vision are dropped before anything is written. The model's rules tell it to say "I cannot see that" when the report does not show something.
- **Nothing in multiplayer.** In a networked game the mod switches itself off and writes a note in chat. It exports nothing and the program has nothing to advise on. The game's [lobby Terms of Service](https://gitea.wildfiregames.com/0ad/0ad/raw/branch/main/binaries/data/mods/public/gui/prelobby/common/terms/Terms_of_Service.txt) ask players not to "purposefully gain unfair advantages in multiplayer matches", and the community has not settled where assistants fall under that rule, so zeroAiD stays out of multiplayer entirely rather than argue the line.
- **Petra's numbers are public.** The pace and attack waves it compares you against come from the rules of the AI that ships with the game, applied to the match's difficulty and your own state.
- **It does not play for you.** zeroAiD talks. It never issues a command to the game.

## Trust boundary

The mod and the program talk through files in the game folder: `state.json`, `advice.json` and `talk.json`, in `mods/user/moddata/zeroaid`. That folder is writable by your user account. This has two consequences:

- Any program running as you can read what the mod writes there. It is a description of your own game.
- Any program running as you can write those files. A forged `state.json` changes what the advisor says, and the text goes to your language model as part of the report. A forged `advice.json` puts a line in your chat. A forged `talk.json` starts a recording, which goes to your speech-to-text endpoint; recordings are capped in length and start at most once per second. The program checks the file version and shape, but it does not authenticate the writer.

Treat the game folder like any other folder of your account. Do not run untrusted software as the same user, and do not share the folder.

The advisor's text is shown in chat and spoken. A model can be wrong, so do not paste its output into other tools without reading it.

To report a security problem, follow the [security policy](https://github.com/maximiliancw/zeroAiD/security/policy).
