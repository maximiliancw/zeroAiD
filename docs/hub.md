# Analytics hub

The hub is a local web app that shows your matches over time. It is built from the files the advisor already keeps beside your config: the reviews, the match samples and `advisor.jsonl`. It never calls the language model.

## Install and open

The hub uses [Streamlit](https://streamlit.io), which is an optional extra. The advisor alone stays small. Install with the extra:

```sh
uv tool install "zeroaid[hub]"
```

Then open it:

```sh
zeroaid hub
```

This starts the hub and opens your browser at `http://127.0.0.1:8521`. If the hub is already running, for example as a login service, the command opens that one instead. With `--config` pointing at another config, it refuses instead, because that hub shows another history: give that config its own `--port`.

| Option | Meaning |
| --- | --- |
| `--port <n>` | Listen on another port (default 8521). `zeroaid status --port <n>` checks that hub. |
| `--headless` | Do not open the browser. |
| `--install` | Keep the hub running as a login service. |
| `--uninstall` | Remove that service. |

The hub reads the files beside the config in use, so `zeroaid --config <file> hub` shows the history of that config. The login service always uses the default config.

## Pages

The sidebar shows the data folder, the number of matches, and when the last one started. A Refresh button reloads the data. Without it, the hub rereads the files on your next click or page change once they are more than 30 seconds old; an open page does not update by itself.

**Dashboard.** Headline numbers: matches, hours played, median population at 5:00 and 10:00, median town phase, tips and questions, median advisor latency and tokens. Below them, trends over your matches by date (population at 5:00 and 10:00, town phase, commands per minute, share of stacked commands), breakdowns by civilization and by difficulty, and how much the advisor spoke. A difficulty filter at the top narrows the whole page to the matches against that Petra.

![The dashboard: headline numbers, trends over the matches, breakdowns and advisor usage](img/hub-dashboard.png){ width="800" }

*The dashboard with example data.*

**Insights.** A few rules read your matches and give advice for the next one, most actionable first. Each card is marked Act, Watch or Good and has the numbers behind it and a "Next" line. The yardstick is your own earlier matches. Insights need at least three matches.

**Matches.** Every match in one sortable table: civilization, difficulty, duration, phase times, time spent at the population cap, population at 5:00 and 10:00, peak population, biggest population drop within three minutes, tips, questions, command stats. Filter by civilization, difficulty, date and minimum duration, or search the text; "Reset filters" clears them. Select a row to open it on the Match page.

**Match.** One match in detail: population, cap and workers over time with the phase changes marked, the review, command stats by type, and what the advisor said and when, including plan changes. The match is in the page's URL (`?match=<id>`), so a reload or a bookmark keeps it.

Game time is shown as `mm:ss` where a single value stands alone, and in minutes with one decimal in table columns and chart axes, so they sort and plot as numbers.

**Advisor.** How the advisor performed: the share of tip calls that had something to say, every question and answer (searchable), latency and token histograms, the plans it set, and which modes you used.

Pages are empty until you have recorded a match, and some need command stats, which come from the game's replay of the match.

## Run it at login

```sh
zeroaid hub --install
```

This registers a login service that keeps the hub running, so `http://127.0.0.1:8521` is always there. It needs the same `uv tool install "zeroaid[hub]"` as above. If you pass `--port`, the service uses that port.

Remove it with `zeroaid hub --uninstall`. `zeroaid uninstall` removes it too. `zeroaid status` shows whether the hub is registered and reachable.

The service files are:

| OS | File |
| --- | --- |
| macOS | `~/Library/LaunchAgents/io.github.maximiliancw.zeroaid.hub.plist`, log in `~/Library/Logs/zeroaid-hub.log` |
| Windows | `zeroAiD Hub.cmd` in your Startup folder, in a minimised console window |
| Linux | `zeroaid-hub.service` in `$XDG_CONFIG_HOME/systemd/user`, log with `journalctl --user -u zeroaid-hub` |

## Privacy

The hub listens on `127.0.0.1` only, so nothing outside your machine can reach it. It has no login, so on a machine shared with other people, anyone on that machine can open it. It reads local files, never calls the language model, and turns off Streamlit's usage statistics. What the model wrote, such as plans, is shown as plain text and never interpreted as markup.
