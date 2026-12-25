# zeroAiD strategic advisor design

Turns the advisor from a "what is going on" narrator into a strategic advisor: concrete,
affordable, enemy-aware recommendations against a running plan, in a mode the player picks.

## Context

The first real match with v1 showed:

- Answers said "I cannot see building costs" and could not say what to spend resources on.
- The resource alert said "spend it" without naming anything to spend on.
- Advice reacted to the current snapshot only; there was no goal over time.
- The model never learned the enemy army: the mod exports enemies only as threat groups near
  own buildings.

## Goals

1. **Concrete and affordable:** every recommendation names a building, unit or technology
   from the player's options that the player can pay for now, or says what to gather for it.
2. **Enemy-aware:** advice uses the enemy units the player has seen, never units under fog.
3. **Plan-driven:** the advisor keeps a short running plan and judges progress against it.
4. **Modes:** coach, advisor and teacher, chosen in the config or by voice in the match.
   Default: advisor.

## Non-goals

- Information the player has not seen. Fog fairness from the v1 design stays absolute.
- Extra LLM round trips per answer (no tool calling) and retrieval over guides or wikis.
- An offline replay evaluation. Quality is judged in real matches; each part has a unit test.
- Per-civ cost modifiers from technologies (same simplification as the v1 phase cost).

## Design

### 1. Mod export (snapshot v2)

The mod stays a thin, fog-fair exporter; all logic lives in Python.

- `options.build` and `options.train` change from name lists to objects mapping the generic
  name to its cost, e.g. `{"Barracks": {"wood": 200, "stone": 100}}`. Costs come from the
  `GetTemplateData` call the mod already makes for names, refreshed under the existing rule
  (phase change or new building type). Only resources with a non-zero cost are listed.
- New field `seen` (not implemented in v1): counts of enemy units visible right now anywhere on the map, by player and
  class, e.g. `{"2": {"Cavalry": 12, "Infantry": 30}}`. Built in the existing enemy loop
  before the distance filter, with the same `visibility === "visible"` check. Threat groups
  stay unchanged.
- `v` becomes `2`. Python accepts v1 snapshots: options without costs, no `seen`.

### 2. Enemy memory and game report

- **Enemy memory (not implemented in v1; the mod exports no `seen` field and Python keeps no memory):** per enemy player and class, the largest count seen and the game time last
  seen. Reset on a new match. The report shows e.g. "player 2: up to 12 Cavalry, last seen
  1:30 ago". Nothing is inferred about fogged units.
- **Options with costs:** each option is listed with its cost and either `affordable` or what
  is missing, e.g. `need 120 stone`. Python computes affordability.
- **Plan block:** the current plan (section 3); omitted while no plan exists.
- **Concrete resource alert:** the hoarding alert names the most expensive affordable option
  whose cost uses the floating resource, e.g. "7300 wood sits idle. A Fortress would use it."
  Without costs (v1 snapshot) it keeps today's wording.
- **Prompt rule:** recommend only options marked affordable, or say what to gather. If the
  report grows too large, Python lists the top options per category only.

### 3. Plan and modes

**Plan.** The tip call (the high-effort request) ends its reply with one fixed line:

    PLAN: <goal> | by <m:ss> | <step>; <step>; <step>

- At most three steps. Python stores the line per match as plain text and adds it to every
  report as a `## Plan` block (omitted before the first tip). Answers read the plan but never
  change it. A `NONE` tip still carries the line.
- What the player says, e.g. "let's go for rams", reaches the next tip through the recent
  conversation, and that tip revises the plan.
- Tips judge progress against the plan, e.g. "we are behind: city phase is two minutes off".
- The line format was chosen over `response_format` JSON (never tried): it works with
  thinking enabled and with any OpenAI-style server, and nothing in Python needs the fields.

**Modes.** Config: `mode = "advisor"` (default) and `ask_mode = true`. With `ask_mode`, the
advisor asks at match start: "Which mode, Your Highness: coach, advisor or teacher?"

- The player's first utterance, and later any utterance containing "coach mode", "advisor mode"
  or "teacher mode", is keyword-matched without an LLM call. The switch is confirmed by voice
  and in chat. An utterance that matches no mode is handled as a normal question.
- A mode changes only prompt text and the tip interval; there is no separate code path.

| Mode | Tips | Answers |
|---|---|---|
| advisor | every 180 s, prefer no tip | at most three sentences, concrete |
| coach | every 90 s, always a step toward the plan | at most three sentences, pushes the next plan step |
| teacher | every 180 s | at most four sentences, explains the reason |

### 4. Economy growth

Lets the advisor notice when the economy slows, e.g. "our income has fallen to 410 per minute;
wood fell most". Own economy only, no extra LLM call.

- **Mod export:** new optional field `gathered`, the game's cumulative gathered totals per
  resource (`me.statistics.resourcesGathered` from the simulation state the mod already reads:
  `GetBasicStatistics` in the game's `GuiInterface.js`). `v` stays `2`; a snapshot without
  `gathered` has no economy KPI.
- **Income:** Python computes gathered per minute per resource between two snapshots of the
  history: the last 60 s ("recent") against the 120 s before ("prior").
- **Report:** one line after Resources, once 180 s of history with `gathered` exist, e.g.
  `Income per minute (last 1:00 vs prior 2:00): food 210 (-40), wood 150 (-90), stone 0,
  metal 50 (+10); total 410 (-31%)`.
- **Slowdown alert:** rule-based, key `income`. Fires when 180 s of history with `gathered`
  exist (so never before 3:00, nor in the first 3 minutes after an advisor restart), recent
  total income is at least 25% below prior, and that holds on two consecutive snapshots. Names
  the resource whose income fell most. Silent while threats are visible and for 60 s after an
  attack event: fights drain income, and the report still shows the drop. Cooldown 180 s.
  Thresholds live in `AlertConfig` (`income_drop`, `income_cooldown`, `income_quiet`); the
  quiet window after a fight also holds the idle-worker alert.
- **Totals:** only `food`, `wood`, `stone`, `metal` count. The game's `vegetarianFood` is a
  subset of food and is ignored.
- **History length:** the bridge keeps twice the income windows (360 game seconds) of snapshots instead of 100
  snapshots. The mod writes every 2 s of real time, so a fixed count would not cover the 180 s
  window at slow game speeds.

## Error handling

- A tip reply without a usable `PLAN:` line: keep the previous plan, log the raw reply, speak
  the tip text if present. A plan failure never stops the advisor.
- v1 snapshot: no cost or enemy blocks; the report says costs are unknown.
- Unrecognized mode word: treated as a question.

## Testing

One runnable check per part, offline, from recorded snapshots:

1. Mod export: a v2 snapshot recorded with `zeroaid record` as a fixture; fog fairness stays
   covered by the existing debug-flag check.
2. Enemy memory (not implemented in v1): largest count and last-seen time across snapshots; reset on a new match.
3. Report: `affordable` versus `need X`; concrete resource alert; v1 fallback.
4. Plan: a `PLAN:` line updates the plan; a reply without one keeps it.
5. Modes: keyword matching and tip interval per mode.
6. Economy growth: steady income stays silent; a 25%+ drop fires once and respects the
   cooldown; a drop during a fight stays silent; snapshots without `gathered` change nothing.

## Delivery

Five merge requests, each playable on its own:

1. **Costs:** option costs in the mod, affordability in the report, concrete resource alert.
   **1b. Economy growth:** `gathered` in the mod, income line in the report, slowdown alert.
2. **Enemy memory (not implemented in v1):** `seen` in the mod, memory in Python, report block.
3. **Plan:** structured tip reply, plan in the report.
4. **Modes:** config, spoken choice at match start, prompt and interval per mode.

A real match follows each merge request before the next one starts.
