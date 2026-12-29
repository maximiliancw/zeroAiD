"""LLM calls: spoken answers to questions and occasional proactive tips."""

import json
import logging
import re
import time
from collections import deque
from collections.abc import Callable, Iterator
from pathlib import Path

from openai import omit
from openai.types.chat import ChatCompletionMessageParam

from zeroaid.config import Endpoint
from zeroaid.digest import mmss
from zeroaid.modes import MODES, Mode

log = logging.getLogger(__name__)


PERSONA = (
    "You are the royal advisor of a player in the real-time strategy game 0 A.D. Speak to the"
    ' player as "Your Highness". Be brief and concrete.'
)
SYSTEM = (
    PERSONA
    + """

Game basics: matches go through the village, town and city phases; each advance unlocks \
buildings, units and technologies. Workers gather food, wood, stone and metal. Houses raise the \
population limit. Idle workers waste time. Rough counters: spearmen beat cavalry, cavalry beats \
ranged infantry, ranged infantry beats spearmen; siege engines and elephants break buildings.

Rules:
- Use only facts from the game report. If the report does not show something, say you cannot see it.
- Name only buildings and units listed under Options.
- An option with a cost may be recommended only if marked affordable; otherwise say which \
resource to gather for it. Options without a cost are always fine.
- Buildings under construction already count: do not advise building them again.
- Petra attacks whether or not we have aged, in the waves the report's Petra lines give for \
this difficulty. Never advise holding back soldiers, a barracks or a batch of units to save \
resources for a phase advance. Never recommend the phase while the report marks it "not yet \
allowed": then name what it still requires, soldiers included.
- The aim is a player as good as Petra, then better. The report's "Petra in our place would \
already have" line lists what Petra's own rules would have built by now at this difficulty: \
prefer a tip that closes one of those gaps, and name the rule it follows. When we match its \
build, teach what beats it: its waves walk to our nearest undefended building and never retreat, \
so soldiers gathered at that building, not spread out, win the fight.
- The recent conversation is what the player and you said a moment ago; trust it over the \
report when the report lags behind. Advice you already gave there and that still stands is a \
repeat: open by saying so and what the delay has cost, not with the same words again.
- A tip, or an answer to what the player should do, gives one recommendation and its reason in \
one sentence; when it is about idle units, a raid, or units left standing after a fight, name \
the shortcut that fixes it in that same sentence, taken from the Shortcuts list. A factual \
question gets the fact, with no recommendation the player did not ask for. Never invent a key."""
)

BRIEF_SYSTEM = (
    PERSONA + " Use only the bonuses and technologies you are given. Speak in at most five short"
    " sentences of plain spoken English, without lists or markdown."
)

BRIEF_REQUEST = (
    "The match has just begun. Brief the player on the civilization above: name the bonuses and "
    "technologies that change how this civ plays, in plain words, and say what each means for "
    "how to play. Use only the bonuses and technologies listed, and prefer a technology's "
    "concrete effect over a bonus's prose. Pick the ones that matter, do not list them all."
)
PLAN_REQUEST = (
    " Judge our progress against the plan above, if any, then end your reply with one line"
    " `PLAN: <goal> | by <m:ss> | <step>; <step>; <step>` (at most three steps): the current plan"
    " revised by the report and the recent conversation, or repeated if it still holds. A goal"
    " outlives a tip: keep it and its deadline until it is reached, missed, or the situation"
    " changed, and set a deadline at least five minutes ahead. The goal is a state we can reach"
    " and check, such as a count, a building or a phase, never an ongoing duty like holding a"
    " wall. A NONE reply ends with the PLAN line too."
)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
# The marker line with the markdown a model wraps it in (`PLAN: ...`, **PLAN:** ...).
# `_` is a word character: `\b` would fail after a leading `__`, so look behind instead. It
# starts a line or a sentence: a "PLAN:" inside a sentence is prose, not the marker.
PLAN_LINE = re.compile(r"(?:^|(?<=[.!?]))[ \t*`#>_]*(?<![A-Za-z0-9])PLAN:(.*)$", re.MULTILINE)
RECENT_CHARS = 600  # per remembered exchange, so one rambling answer cannot fill the prompt
NONE_REPLY = re.compile(r"[\W_]*NONE[\W_]*", re.IGNORECASE)


def visible(text: str) -> str:
    """Drop reasoning: everything up to the last </think> (the opening tag may live in the
    prompt template), and an unfinished <think> block."""
    if (closed := text.rfind("</think>")) != -1:
        text = text[closed + len("</think>") :]
    start = text.find("<think>")
    return (text if start == -1 else text[:start]).lstrip()


def thinking(effort: str | None) -> dict:
    """DeepSeek's thinking switch as extra request fields."""
    if effort is None:
        return {}
    if effort == "off":
        return {"thinking": {"type": "disabled"}}
    return {"thinking": {"type": "enabled"}, "reasoning_effort": effort}


class Advisor:
    def __init__(
        self,
        endpoint: Endpoint,
        timeout: float,
        log_path: Path,
        client=None,
        tip_timeout: float | None = None,
        mode: Mode = "advisor",
    ) -> None:
        self.model = endpoint.model
        self.mode = mode
        self.spec = MODES[mode]
        self.reasoning = endpoint.reasoning
        self.answer_extra, self.tip_extra = (
            thinking(endpoint.answer_effort),
            thinking(endpoint.tip_effort),
        )
        self.client = client or endpoint.client(timeout)
        # Only a configured cap goes on the wire: None would still be sent as an explicit null.
        self.max_tokens = omit if endpoint.max_tokens is None else endpoint.max_tokens
        # A tip arrives in one piece after the model has finished thinking, so it needs more
        # time than a streamed answer, whose first sentence comes within seconds.
        self.tip_timeout = tip_timeout  # None: the client's own timeout
        self.log_path = log_path
        # One entry per exchange or tip. ponytail: last 8 entries, summarize if longer
        self.recent: deque[str] = deque(maxlen=8)
        self.plan: str | None = None  # "goal | by m:ss | steps", the tip reply's PLAN line
        self._match = 0  # bumped by reset(): a tip still in flight must not write the old plan

    def reset(self) -> None:
        """Forget the match: the conversation and the plan."""
        self._match += 1
        self.recent.clear()
        self.plan = None

    def _messages(self, digest: str, request: str) -> list[ChatCompletionMessageParam]:
        plan = f"## Plan\n{self.plan}\n" if self.plan else ""
        return [
            {"role": "system", "content": f"{SYSTEM}\n{self.spec.answer_rule}"},
            {
                "role": "user",
                "content": f"{digest}\n{plan}\n{self._recent()}{request}",
            },
        ]

    def _recent(self) -> str:
        if not self.recent:
            return ""
        return "Recent conversation:\n" + "\n".join(self.recent) + "\n\n"

    def _remember(self, entry: str, match: int) -> None:
        """Keep an entry for the next prompts, unless the match it belongs to is over."""
        if match == self._match:
            self.recent.append(entry[:RECENT_CHARS])

    def answer(self, question: str, digest: str, game_time: float) -> Iterator[str]:
        """Yield the answer sentence by sentence as it streams in."""
        start, match = time.monotonic(), self._match
        stream = self.client.chat.completions.create(
            model=self.model,
            messages=self._messages(digest, f"The player asks: {question}"),
            stream=True,
            max_tokens=self.max_tokens,
            extra_body=self.answer_extra,
        )
        raw, shown, spoken = "", "", []
        for chunk in stream:
            if not chunk.choices:
                continue
            raw += chunk.choices[0].delta.content or ""
            # Hold while a think block is open, configured for reasoning or not: a leaked block
            # would otherwise be spoken, and the answer after it cut short.
            if "</think>" not in raw and ("<think>" in raw or self.reasoning):
                continue
            text = visible(raw)
            if not text.startswith(shown):
                shown = ""  # a think block swallowed the text already spoken
            pending = text[len(shown) :]
            ends = list(SENTENCE_END.finditer(pending))
            if not ends:
                continue
            cut = ends[-1].end()
            for sentence in SENTENCE_END.split(pending[:cut].strip()):
                spoken.append(sentence)
                yield sentence
            shown = text[: len(shown) + cut]
        if rest := visible(raw)[len(shown) :].strip():
            spoken.append(rest)
            yield rest
        self._remember(f"[{mmss(game_time)}] Player: {question}\nYou: {' '.join(spoken)}", match)
        self._log("answer", game_time, start, question=question, text=" ".join(spoken))

    def tip(
        self, digest: str, game_time: float, wanted: Callable[[], bool] = lambda: True
    ) -> str | None:
        start, match = time.monotonic(), self._match
        text, usage = self._complete(self._messages(digest, self.spec.tip_request + PLAN_REQUEST))
        # The PLAN line is parsed instead of response_format JSON: it works with thinking on
        # and with any OpenAI-style server. A reply without it keeps the previous plan.
        lines = PLAN_LINE.findall(text)
        text = PLAN_LINE.sub("", text).strip()
        if match != self._match:  # the match ended while we thought: nothing of this is news
            self._log("tip", game_time, start, text=None, none=True, **usage)
            return None
        if not wanted():  # the caller has moved on: neither spoken nor remembered nor logged
            return None
        if lines and (plan := lines[-1].strip().strip("*`_ ")):
            self.plan = plan
        # ponytail: only a bare NONE (markdown is fine) is silence; "NONE, all well" is spoken.
        tip = None if not text or NONE_REPLY.fullmatch(text) else text
        if tip:
            self._remember(f"[{mmss(game_time)}] You (tip): {tip}", match)
        self._log("tip", game_time, start, text=tip, none=tip is None, plan=self.plan, **usage)
        return tip

    def brief(self, civ: str, bonuses: list[dict], techs: list[dict], game_time: float) -> str:
        """Spoken opening brief on the civilization, from the game's own bonus texts and the
        civ's own technologies."""
        start, match = time.monotonic(), self._match
        facts = "\n".join(
            [f"- Bonus {b.get('name')}: {b.get('description')}" for b in bonuses]
            + [f"- Technology {t.get('name')}: {t.get('tooltip')}" for t in techs]
        )
        text, usage = self._complete(
            [
                {"role": "system", "content": BRIEF_SYSTEM},
                {"role": "user", "content": f"# Civilization: {civ}\n{facts}\n\n{BRIEF_REQUEST}"},
            ]
        )
        if text:
            self._remember(f"[{mmss(game_time)}] You (brief): {text}", match)
        self._log("brief", game_time, start, text=text, **usage)
        return text

    def _complete(self, messages: list[ChatCompletionMessageParam]) -> tuple[str, dict]:
        """One non-streamed request with tip effort: (visible text, token counts)."""
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            max_tokens=self.max_tokens,
            extra_body=self.tip_extra,
            timeout=self.tip_timeout,
        )
        usage = getattr(response, "usage", None)
        tokens = {
            "tokens_in": getattr(usage, "prompt_tokens", None),
            "tokens_out": getattr(usage, "completion_tokens", None),
        }
        return visible(response.choices[0].message.content or "").strip(), tokens

    def _log(self, kind: str, game_time: float, start: float, **fields) -> None:
        latency = round(time.monotonic() - start, 2)
        log.info("%s at %s took %.2f s", kind, mmss(game_time), latency)
        record = {"at": time.time(), "game_time": round(game_time, 1), "kind": kind}
        record |= {"latency_s": latency, "mode": self.mode, **fields}
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
