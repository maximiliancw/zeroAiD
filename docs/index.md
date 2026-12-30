# zeroAiD

zeroAiD is an advisor for single-player [0 A.D.](https://play0ad.com) matches. It warns you the moment something needs attention, answers questions you ask out loud, and now and then offers a strategy tip.

It needs a language model and speech services. The tested setup is the DeepSeek API, which covers all three with one key; any OpenAI-compatible API or a server on your own machine works too. See [Providers and cost](install.md#providers-and-cost).

zeroAiD is an unofficial fan project. It is not affiliated with, endorsed by or signed by Wildfire Games, the makers of 0 A.D. Their [forum](https://wildfiregames.com/forum/) is the place for questions about the game itself.

!!! warning "Work in progress"
    zeroAiD is tested on macOS with 0 A.D. 0.28.0. Windows and Linux are untested: the code is there, but nobody has run it yet. Reports are welcome; [open an issue](https://github.com/maximiliancw/zeroAiD/issues) with what you saw.

## What it does

- **Alerts.** Fixed rules, no language model, so they are instant: an attack on your base, an enemy army nearby, a full population cap, idle workers, banked resources, a falling income. See [What the advisor warns about](usage.md#what-the-advisor-warns-about).
- **Answers.** Hold the talk key, ask a question, and hear the answer. The answer also appears in the game's chat.
- **Tips.** Every few minutes the model looks at your game and gives one tip, or stays silent if nothing important needs saying.
- **Civilization brief.** At the start of a match it tells you what is special about your civilization.
- **Review.** When a match ends, zeroAiD writes a short review of your pace. The [analytics hub](hub.md) shows your trends across matches.

The advisor compares you with Petra, the game's built-in AI. It knows how fast Petra grows at your match's difficulty and what Petra would have built by now in your place. The tips teach you to match the bot first, then beat it.

## How it works

zeroAiD has two parts: a small mod inside the game and a program, `zeroaid`, that runs next to it.

```mermaid
flowchart TB
    game["0 A.D. with the zeroaid mod"]
    state[("state.json")]
    prog["zeroaid program"]
    rules["Alert rules"]
    llm["Language model"]
    speech["Speech-to-text and text-to-speech"]
    advice[("advice.json")]
    talk[("talk.json")]

    game -->|"what you can see, every 2 s"| state
    state --> prog
    prog --> rules
    prog <-->|"questions and tips"| llm
    prog <-->|"voice"| speech
    prog -->|"alerts, answers, tips"| advice
    advice -->|"shown in chat"| game
    game -->|"talk key down or up"| talk
    talk --> prog
```

The mod writes what you can see to a file every two seconds. The program reads it, raises alerts by fixed rules, and asks the language model for answers and tips. It writes its lines to a second file, and the mod shows them in the game's chat. When you hold the talk key, the mod tells the program to record from your microphone.

The program starts by itself when a single-player match begins and exits a minute after it ends. Nothing runs in between. (On Windows it starts at login and waits.)

## Fair play

zeroAiD only sees what you see. The mod leaves out everything the fog of war hides, and it does nothing in multiplayer. Read [Privacy and fair play](privacy.md) for details.

## Where to go next

1. [Install](install.md): requirements, providers and cost, step-by-step setup.
2. [Configuration](configuration.md): endpoints, API keys, every config key.
3. [Playing with the advisor](usage.md): the talk key, the three modes, alerts, reviews.
4. [Analytics hub](hub.md): trends across your matches in a local web app.
5. [Troubleshooting](troubleshooting.md): `zeroaid check` and common failures.
6. [Privacy and fair play](privacy.md): what leaves your machine.

Want to work on zeroAiD itself? See [Contributing](contributing/index.md).
