# zeroAiD hub design

**Goal:** A local Streamlit app, the "hub", that turns what the advisor already writes to disk
(match samples, reviews, command stats, the advisor log) into an analytics and learning hub.
Zero setup: `zeroaid hub` opens it in the browser; `zeroaid hub --install` keeps it running
as a login service. Nothing is uploaded; the app never calls the LLM.

**Architecture:** Two pure-Python modules do all the work and carry all the tests
(`hub/history.py` loads and derives, `hub/insights.py` judges). The Streamlit pages only
display. The CLI starts Streamlit as a subprocess with the config path in the environment.
The service machinery in `service.py` grows a second, keep-alive service for the hub.

**Tech stack:** Python 3.14, `streamlit` as the optional extra `zeroaid[hub]` (brings `pandas`
and `altair`; `zeroaid hub` names the install command when it is missing), `pytest`,
`streamlit.testing.v1.AppTest`, `ruff`, `ty`.

## Data on disk (read-only for the hub)

Beside the config file (`config_path().parent`):

- `reviews/<match>.jsonl`: one sample per 30 game s with `time, pop, popCap, workers, phase,
  civ, popMax, enemies?` (`review.Review.add`). `<match>` is the match start in ms since epoch.
- `reviews/<match>.md`: the review (`review.render`).
- `reviews/<match>.commands.json`: `commands.Stats` as JSON (`commands.save`); missing when no
  replay matched.
- `advisor.jsonl`: one record per LLM call: `at` (wall time s), `game_time`, `kind`
  (`tip|answer|brief`), `latency_s`, `text`, `mode?`, `plan?`, `question?` (answers),
  `none?` (tips: no tip given), `tokens_in?`, `tokens_out?`. No match id: a record belongs to
  the match whose start (`id / 1000`) is the latest one at or before `at`.

## Global constraints

- The hub reads; it never writes into the data folder and never calls an endpoint.
- Every number on a page comes from `history.py` or `insights.py`, which are tested without
  Streamlit. Pages hold no arithmetic beyond formatting.
- Any file may be torn, foreign or missing: skip the bad line or file, never crash a page.
  No matches at all is a first-class state with a friendly message on every page.
- Reuse what exists: `review.read_samples`, `review.pop_at`, `review.biggest_loss`, `commands.Stats`,
  `commands.history`, `pace.Petra.from_snapshot`, `digest.mmss`. Make a private helper public
  (rename, update callers) rather than copying it.
- Charts use Altair throughout: the trend lines need the match number on the axis and the date
  in the tooltip, the bar charts need a sort, which Streamlit's built-ins cannot do.

## Data layer (`src/zeroaid/hub/history.py`)

```python
@dataclass(frozen=True)
class Match:
    id: int                         # ms timestamp of the match start
    samples: list[dict]             # sorted by time; never empty
    review: str | None              # the .md text
    stats: commands.Stats | None
    advice: list[dict]              # advisor records of this match, by `at`

    # derived (properties)
    started: datetime               # local time from id
    civ: str
    duration: float                 # last sample's game time, s
    phase: str                      # final phase
    peak_pop: int
    peak_workers: int
    pop_5: int | None               # review.pop_at(samples, 300)
    pop_10: int | None
    town_at: float | None           # first sample in town phase (None if never / started there)
    city_at: float | None
    loss: tuple[int, float, float] | None   # units lost, from, to (review.biggest_loss)
    petra: pace.Petra               # from the first sample (enemies) -> difficulty, behavior
    resigned: bool                  # stats.by_type has "resign"
    tips: int                       # advice kind == "tip" and not none
    questions: int                  # advice kind == "answer"
```

- `advice_log(path: Path | None) -> list[dict]`: the advisor log by time, parsed once.
- `load(folder: Path, records: list[dict]) -> list[Match]`: newest first; a match needs
  at least one sample; the review, stats and advice are optional.
- `rows(matches) -> list[dict]`: flat rows (`started` a `datetime`) for the matches table
  (`id, started, civ, duration, phase, peak_pop, peak_workers, pop_5, pop_10, town_at,
  city_at, loss, difficulty, behavior, resigned, tips, questions, apm, stacked,
  single_trains, longest_gather_gap, rearm`).
- `totals(matches) -> dict`: matches, hours played, median pop_5/pop_10, median town_at,
  tips, questions, median latency, tokens.

Tests (`tests/test_history.py`, fixture writer `tests/hubdata.py`): load with 3 matches and
an advisor log; advice joined to the right match (and a record before the first match is
dropped); a torn sample line and a foreign file are skipped; a match without stats or review;
an empty folder and a missing advisor log give `[]` and an empty totals dict; `resigned`;
`town_at` is None when the match started in town phase; `rows` keys are stable.

## Insights (`src/zeroaid/hub/insights.py`)

```python
@dataclass(frozen=True)
class Insight:
    title: str
    kind: Literal["good", "watch", "act"]
    evidence: str      # the numbers, in one or two sentences
    advice: str        # what to do next match
```

`insights(matches) -> list[Insight]`, most actionable first. Each rule is a function
`(matches) -> Insight | None`; a rule needs at least `MIN_MATCHES = 3` with the data it reads.
Rules:

1. **Opening pace**: median `pop_5`/`pop_10` of the last 5 vs the earlier ones (trend) and
   against `petra.town_pop` at the usual difficulty (how far from Petra's town mark at 10:00).
2. **Town phase**: median `town_at`; share of matches that never reached town.
3. **Raids**: when the biggest losses cluster (median `loss` time) and how big; advice names
   the minute to have an army by, and the Petra rush size (`petra.attack_summary()`).
4. **Command discipline**: single-unit trains share, stacked %, longest gather gap, rearm
   median against the player's own median and fixed thresholds.
5. **Advisor themes**: the most repeated tip topics (keyword buckets: housing, barracks,
   wood, food, idle, phase, army, market/trade), as "what the advisor keeps repeating".
6. **Civilisations**: which civ gives the best `pop_10` (at least 2 matches each).
7. **Difficulty**: when the median `pop_10` of the last 5 beats Petra's town mark at the
   usual difficulty, suggest the next difficulty.
8. **Rhythm**: matches in the last 7/30 days and the longest streak without a match.

Tests (`tests/test_insights.py`): each rule fires on crafted data with the expected kind and
numbers in `evidence`; stays silent below `MIN_MATCHES`; `insights([])` is `[]`.

## The app (`src/zeroaid/hub/app.py` and `src/zeroaid/hub/views/*.py`)

`app.py` is the Streamlit entry: `st.set_page_config`, data folder from
`ZEROAID_CONFIG` (default `config_path()`), `@st.cache_resource(ttl=30)` around `_common.loaded()` (`history.advice_log`, then `history.load`;
`matches()` and `records()` read it; Match is frozen),
sidebar with the data folder, match count, last match and a Refresh button, then
`st.navigation([...])` with these pages (`PAGES` in `hub/views/_common.py`, one `render(found)` per module under `hub/views/`):

1. **Dashboard**: metrics row from `totals`; trend charts over matches (pop at 5:00 and
   10:00, town phase time, commands/min, stacked %); breakdowns by civ and difficulty;
   advisor usage (tips, questions, median latency, tokens per match).
2. **Insights**: the `insights()` list as cards (kind as icon/colour), each with evidence and
   advice.
3. **Matches**: `st.dataframe(rows)` with sortable columns; filters in the sidebar or above
   (civ multiselect, difficulty multiselect, date range, minimum duration); a text search
   box matching civ, phase, difficulty and the review text; selecting a row shows an "Open this
   match" link (a selection must not navigate away on its own). Column config: durations and
   phase times as decimal minutes so the columns sort as numbers (m:ss in captions and the
   match timeline), dates as local time, percentages. A missing value shows as Streamlit's own
   "None" cell: a text column would show a dash but no longer sort.
4. **Match**: selected match (selectbox fallback, newest first). Population and cap and
   workers over time with phase markers; the review markdown; command stats; the advisor
   timeline of this match (tips, answers with questions, plan changes), with game time.
5. **Advisor**: all Q&A pairs searchable; tip hit rate (`none`); latency and token
   distributions; plan evolution per match; mode split.

Every page handles `matches == []` with one `st.info` and returns.

Tests (`tests/test_hub_app.py`): `AppTest.from_file(app.py, default_timeout=30)` with
`ZEROAID_CONFIG` pointing at a tmp config whose folder holds the fixture data; run each
page (`at.switch_page` or by setting the query param) and assert `not at.exception`, that
key metrics/texts appear, and that the empty state renders the info message.

## CLI and service

- `zeroaid hub [--port N] [--headless] [--install | --uninstall]`:
  - default: start `python -m streamlit run <app.py> --server.address 127.0.0.1
    --server.port N --server.headless true --browser.gatherUsageStats false` with
    `ZEROAID_CONFIG` in the environment, wait for the port, open the browser
    (`webbrowser.open`) unless `--headless`, forward Ctrl-C. Default port `HUB_PORT = 8521`.
  - `--install`: register a keep-alive login service (macOS launchd `RunAtLoad` + `KeepAlive`
    running `zeroAiD hub --headless`; Linux `zeroaid-hub.service` with `Restart=on-failure`;
    Windows Startup `zeroAiD Hub.cmd`), log to `~/Library/Logs/zeroaid-hub.log` on macOS.
    Print the URL. Needs `service.persistent_exe()` like `install`.
  - `--uninstall`: remove it. `zeroaid uninstall` removes it too.
  - `zeroaid status` adds a line for the hub (registered or not, reachable or not).
- `service.py`: factor the file-writing and loading in `install_service` so both services
  share it; add `hub_service_files(exe, port, ...)` mirroring `service_files`.
- README: an "Analytics hub" section (what it shows, `zeroaid hub`, `--install`, privacy).

Tests: `hub` builds the right Streamlit command and environment (monkeypatched
`subprocess.Popen`, no browser); `--install`/`--uninstall` call the service functions;
`hub_service_files` per platform; `status` shows the hub line.

## Edge cases

1. Advice join: a record logged after the last match's end still belongs to that match (the
   advisor runs a minute after the end); a record before the first match is dropped.
2. Samples that start mid-match (advisor restart) must not report `town_at = 0`.
3. `pop_at` returns None past the match end: the table shows blanks, never zeros.
4. `zeroaid status` probes the default hub port only; a hub installed with `--port` shows as
   "not reachable" there.
5. The Advisor page reads the whole advisor log, including records from before the first
   recorded match; the Dashboard and the matches table count only records during a match.
