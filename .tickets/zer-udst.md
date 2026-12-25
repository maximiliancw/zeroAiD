---
id: zer-udst
status: open
deps: []
links: []
created: 2026-12-25T19:58:41Z
type: task
priority: 3
assignee: maximiliancw
---
# Robustness, correctness and prompt backlog from the pre-v1 review



Unverified low findings from workflow wf_e20f15a3-619 (6 finders, skeptics only ran on medium and high). Each needs a quick check before fixing.

- README.md:92 (tests-and-docs) README's config section omits keys that exist, and the strategic spec is out of step with the code.
  Fix: Document the keys and files, and clamp the advice size or test the overflow.
- src/zeroaid/advisor.py:229 (robustness) Logs grow without bound: advisor.jsonl, the launchd log, and INFO-level library logging.
  Fix: Use RotatingFileHandler or size-capped appends, and set httpx/openai loggers to WARNING.
- src/zeroaid/advisor.py:154 (robustness) A literal ' thinking' in an ordinary reply holds back all speech until the stream ends.
  Fix: Match the actual '<think>' tag, not the word.
- src/zeroaid/advisor.py:67 (llm-prompting) PLAN_LINE uses \b with no line-start anchor, so the word 'PLAN:' in the middle of a tip's own prose is cut out of the spoken text and treated as the plan.
  Fix: Anchor with (?m)^\s*[*`#\s]*PLAN:.
- src/zeroaid/advisor.py:113 (llm-prompting) The recent window counts lines, not exchanges, and a question and its answer are two lines. Rotation can leave an orphaned 'You:' line without its question. Entries are not length-bounded, and a stale in-flight answer or brief can write into the next match.
  Fix: Store exchanges as one entry, cap per-entry characters, and compare self._match before appending in answer() and brief().
- src/zeroaid/advisor.py:50 (llm-prompting) BRIEF_REQUEST contradicts the system prompt. The brief is one reply, but the system prompt (appended answer_rule) limits it to at most three sentences, requires 'name only buildings and units listed under Options' and 'one recommendation'.
  Fix: Use a separate system prompt for the brief, without the Options and recommendation rules and with its own length limit.
- src/zeroaid/advisor.py:46 (llm-prompting) SYSTEM says 'Give one recommendation' for every answer, so a factual question gets an unrequested recommendation. Also the 'repeat' rule asks for extra sentences that the length rule does not allow.
  Fix: Scope the recommendation rule to tips and to 'what should I do' questions.
- src/zeroaid/advisor.py:154 (llm-prompting) The streaming hold trigger ' thinking' matches ordinary speech, and with reasoning=True the stream is held to the end whenever the server returns clean content.
  Fix: Trigger on '<think' only, and let reasoning=True release the hold once non-empty content arrives from a server that keeps reasoning out of band.
- src/zeroaid/alerts.py:72 (correctness) EVENT_FRESH = 10 game seconds assumes a snapshot every 2 game seconds, but snapshots are every 2 real seconds (zeroaid.js:480), and _event_seq (line 199) is advanced past the dropped events.
  Fix: Scale the freshness window by the snapshot gap (now minus the previous snapshot's time) or measure freshness in seq or snapshots, not game seconds.
- src/zeroaid/bridge.py:65 (robustness) Bridge.poll() does arithmetic on the snapshot's time outside any try. A null or non-numeric time raises TypeError after the snapshot is already appended to history, so every later poll raises too.
  Fix: Validate that snap['time'] is a number before appending, or return None for it.
- src/zeroaid/bridge.py:87 (robustness) The constant-length guarantee for advice.json breaks once the JSON exceeds 16 KiB, because ljust never truncates, and the game then reads a size-changing file.
  Fix: Truncate line text or drop old lines until len(json) <= ADVICE_SIZE.
- src/zeroaid/bridge.py:106 (robustness) talk.json is consumed before it is checked against the match. A press seen before the first snapshot is dropped for good, and a leftover 'down' from the same match restarts recording.
  Fix: Set _talk_mtime only after the event is accepted. Ignore talk events older than process start.
- src/zeroaid/bridge.py:65 (security) state.json is only checked for being a dict with a valid 'v'. A wrongly typed field raises out of poll(), and the main loop calls poll() outside its try block.
  Fix: Validate the types of time, seq and match in poll and return None on a mismatch. Wrap poll() and review.finish() in the loop's existing try/except.
- src/zeroaid/bridge.py:96 (security) talk.json is unauthenticated, and it can switch on the microphone. Whatever can write it can trigger a recording that is sent to the cloud speech-to-text endpoint.
  Fix: Bound how often a recording can start and ignore talk.json when the game is not focused. Show an audible or visible cue when recording starts. Consider a nonce the game writes to state.json that talk.json must echo. Document the trust assumption.
- src/zeroaid/bridge.py:112 (tests-and-docs) The `_talk_seq` dedupe is not reset when the match changes, so a new match's first talk press can be ignored.
  Fix: Reset `_talk_seq` and `_talk_mtime` in `poll` when the match changes.
- src/zeroaid/cli.py:269 (robustness) pool.shutdown(wait=True) after idle exit can block with no upper bound. The lock stays held and the speech for a finished answer is dropped.
  Fix: Use shutdown(wait=False, cancel_futures=True) or a bounded wait. Set an overall request deadline.
- src/zeroaid/cli.py:123 (robustness) Work still running when a new match starts is not tied to the match. Old answers, briefs and the line being synthesized are posted into the new match's chat.
  Fix: Capture the match id when the request is made and drop output if it changed.
- src/zeroaid/cli.py:100 (llm-prompting) 'Alerts already given' has no timestamps and is never aged out, and tips are told not to repeat them. The Runner keeps the last 12 alerts for the whole match.
  Fix: Store (game_time, text) and show only alerts from the last few minutes, with their time.
- src/zeroaid/cli.py:99 (llm-prompting) Tips are submitted to a 2-worker pool with no in-flight guard and carry a report rendered at submission time, so a queued or slow tip arrives stale, and two tips can overwrite each other's plan out of order.
  Fix: Skip submitting a tip while one is in flight, and drop a tip older than N game seconds when it completes.
- src/zeroaid/cli.py:182 (tests-and-docs) An empty LLM answer produces silence, with no reply and no error, unless the advisor was already failing. This is untested.
  Fix: Treat `spoken is False` as a failure to announce, and test it.
- src/zeroaid/cli.py:50 (tests-and-docs) Several CLI error and edge paths have no test.
  Fix: Add small tests for these exits.
- src/zeroaid/commands.py:158 (correctness) Only 'gather' counts as going back to work, so 'back-to-work', 'gather-near-position' and 'returnresource' orders are ignored in longest_gather_gap and rearm.
  Fix: Treat back-to-work, gather-near-position and returnresource as work orders, or state that only manual gather orders are measured.
- src/zeroaid/commands.py:112 (security) A malformed commands.txt or replay start header raises exceptions that stats_for does not catch, because it only handles OSError and ValueError.
  Fix: Catch Exception around parse/analyse in stats_for, and require _start() to return a dict. Skip commands whose fields have the wrong type.
- src/zeroaid/config.py:14 (security) Every endpoint defaults api_key_env to OPENAI_API_KEY, so that key is sent as a bearer token to whatever base_url is configured. Nothing enforces https.
  Fix: Default api_key_env to None, so no key is sent unless one is named. Warn when base_url is non-https and not loopback.
- src/zeroaid/digest.py:153 (llm-prompting) 'Recent events' shows the last five events with no age limit. An old attack stays listed as recent for the rest of the match.
  Fix: Keep only events within the last 60 to 120 game seconds.
- src/zeroaid/digest.py:84 (llm-prompting) Static text is repeated in every request and placed after the variable report, defeating any prefix cache. The advisor.jsonl log also grows without limit.
  Fix: Put the static sections (Shortcuts, Petra summary) into the system message or at the top of the user message, so the prefix is identical between calls. Rotate or cap advisor.jsonl.
- src/zeroaid/digest.py:56 (tests-and-docs) Smaller spec promises are unimplemented or untested: no 'costs unknown' statement, no cap on the options list, no answer token counts, and some event rendering untested.
  Fix: Align the spec or the code, and add a test for each branch.
- src/zeroaid/hub/views/match.py:78 (security) The LLM's PLAN text is rendered with st.markdown (match.py:78, advisor.py:86, built in _common.py:87). Markdown images and links in it are rendered by the browser.
  Fix: Show plans with st.text, or escape them with st.markdown(..., unsafe_allow_html=False) after removing '![' and link syntax. Alternatively, strip URLs from the PLAN line before logging.
- src/zeroaid/pace.py:210 (correctness) expansion_units uses ceil() on a threshold Petra tests with a strict '>' on a real number (headquarters.js:1545-1547, numUnits > 65 + 10*(1-aggressive)).
  Fix: Use math.floor(65 + 10*(1 - mean)) as the threshold.
- src/zeroaid/pace.py:173 (correctness) town_pop ignores Petra's wood-poor-map rule (startingStrategy.js:491, popPhase2 *= 0.75 when startingWood < 6000), and the tower time (line 39, 300-302) is a constant 360 s although Petra scales it by personality.
  Fix: Treat the wood-poor rule as unknown and state 'about', or read the map's wood from the snapshot. Use a per-behavior tower time.
- src/zeroaid/review.py:149 (correctness) Samples are one per 30 game s only at the next snapshot at or after the grid point, and phase and threshold-crossing times are reported as the sample time, not the event time.
  Fix: Record the phase and events from the snapshot's events list, or sample on a fixed grid (next += SAMPLE_EVERY) and label times as approximate.
- src/zeroaid/review.py:195 (correctness) _recover treats the running match's own .jsonl as an orphan, and cli.py:241 finishes the review on every 10 s stall (pause), so partial reviews are written mid-match.
  Fix: Skip the current snapshot's match in _recover, and only finish on a match change or an exit, not on a stale status.
- src/zeroaid/review.py:196 (robustness) Every stale transition, including a plain pause longer than 10 s, writes the match review mid-match, and that partial review is then never recovered.
  Fix: Render the final review only when the match really ended, or let _recover re-render when the jsonl is newer than the .md.
- src/zeroaid/service.py:66 (robustness) The single-instance lock is a fixed TCP port: any other process on port 47816, including another user's, makes the advisor refuse to start, and `zeroaid status` misreports it.
  Fix: Use a lock file with flock/msvcrt, or check that the holder is zeroaid.
- src/zeroaid/service.py:66 (security) The hub and the advisor lock use fixed localhost ports with no identity check. The hub has no authentication.
  Fix: Use a lock file with flock instead of a TCP port, and treat the hub's port check as 'something is there' only. If shared machines matter, put a token in front of the hub.
- src/zeroaid/service.py:21 (tests-and-docs) On Windows, `zeroaid uninstall` may kill its own process before removing the files. The test pins the kill command and cannot catch this. This is unverified.
  Fix: Exclude the current PID (`/FI "PID ne <pid>"`) and test the argv.
- src/zeroaid/zeroaid.js:377 (correctness) idleTrainers counts every structure with an empty queue, but in 0.28 houses, docks, markets and barracks all have a trainer, so the digest lists them as 'idle buildings' permanently.
  Fix: Count only the classes the advisor can act on (CivCentre, and Barracks/Stable/Range when wanted), or drop House and Market.
- src/zeroaid/zeroaid.js:328 (correctness) Threat detection counts every visible enemy Unit within 150 m of any own structure (women, traders, ships, scouts), not only military.
  Fix: Restrict threats to military classes (Infantry, Cavalry, Champion, Siege, Elephant, Hero), or exclude Civilian, Trader and Worker-only units.
- src/zeroaid/zeroaid.js:392 (correctness) idle.workers uses g_WorkerTypes = ['Civilian','Trader','FishingBoat','Citizen'], and 'Citizen' includes citizen soldiers, so a standing army counts as idle workers.
  Fix: Count idle workers with ['Civilian','Trader','FishingBoat'] and add idle citizen soldiers only to the military count.
- tests/test_digest.py:46 (tests-and-docs) Several tests can pass without checking behaviour.
  Fix: Assert specific alert keys on the recorded run, split the `or`, and assert the retry in the locked-file test.
- tests/test_mod_js.py:18 (tests-and-docs) The whole mod test module is skipped silently without node, and nothing runs the suite automatically. In the sandbox, three tests fail on port binding.
  Fix: Fail loudly in CI when node is missing. Use an ephemeral port for the lock tests.
