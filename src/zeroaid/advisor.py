"""LLM calls: spoken answers to questions and occasional proactive tips."""

import json
import logging
import re
import time
from collections import deque
from collections.abc import Iterator
from pathlib import Path

from openai.types.chat import ChatCompletionMessageParam

from zeroaid.config import Endpoint, Mode
from zeroaid.digest import mmss

log = logging.getLogger(__name__)

SYSTEM = """You are the royal advisor of a player in the real-time strategy game 0 A.D. \
Speak to the player as "Your Highness". Be brief and concrete.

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
- The recent conversation is what the player and you said a moment ago; trust it over the \
report when the report lags behind.
- Give one recommendation and its reason in one clause."""

# The closing rule and the tip request per mode: a mode changes prompt text and tip pace only.
ANSWER_RULE = {
    "advisor": "Answer in at most three short sentences of plain spoken English, without lists"
    " or markdown.",
    "coach": "Answer in at most three short sentences of plain spoken English, without lists"
    " or markdown. Always name the next concrete step.",
    "teacher": "Answer in at most four short sentences of plain spoken English, without lists"
    " or markdown. Explain why it matters, not just what to do.",
}

TIP_REQUEST = {
    "advisor": "Give one tip for the next few minutes, or reply with exactly NONE if nothing"
    " important needs saying. Prefer NONE. Do not repeat alerts already given.",
    "coach": "Give the next step toward the goal in one tip, or reply with exactly NONE only if"
    " the player is already doing it. Do not repeat alerts already given.",
    "teacher": "Give one tip for the next few minutes and say why it matters, or reply with"
    " exactly NONE if nothing important needs saying. Do not repeat alerts already given.",
}
BRIEF_REQUEST = (
    "The match has just begun. Brief the player on the civilization above: name each bonus in "
    "plain words and say what it means for how to play. Use only the bonuses listed, and give "
    "this one brief instead of a recommendation."
)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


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
        if mode not in ANSWER_RULE:  # a voice switch will set this from a string match
            raise ValueError(f"unknown mode {mode!r}")
        self.model = endpoint.model
        self.mode = mode
        self.reasoning = endpoint.reasoning
        self.answer_extra, self.tip_extra = (
            thinking(endpoint.answer_effort),
            thinking(endpoint.tip_effort),
        )
        self.client = client or endpoint.client(timeout)
        # A tip arrives in one piece after the model has finished thinking, so it needs more
        # time than a streamed answer, whose first sentence comes within seconds.
        self.tip_client = client or (
            self.client if tip_timeout is None else endpoint.client(tip_timeout)
        )
        self.log_path = log_path
        self.recent: deque[str] = deque(maxlen=8)  # ponytail: last 8 lines, summarize if longer

    def _messages(self, digest: str, request: str) -> list[ChatCompletionMessageParam]:
        return [
            {"role": "system", "content": f"{SYSTEM}\n{ANSWER_RULE[self.mode]}"},
            {"role": "user", "content": f"{digest}\n\n{self._recent()}{request}"},
        ]

    def _recent(self) -> str:
        if not self.recent:
            return ""
        return "Recent conversation:\n" + "\n".join(self.recent) + "\n\n"

    def answer(self, question: str, digest: str, game_time: float) -> Iterator[str]:
        """Yield the answer sentence by sentence as it streams in."""
        start = time.monotonic()
        stream = self.client.chat.completions.create(
            model=self.model,
            messages=self._messages(digest, f"The player asks: {question}"),
            stream=True,
            extra_body=self.answer_extra,
        )
        raw, shown, spoken = "", "", []
        for chunk in stream:
            if not chunk.choices:
                continue
            raw += chunk.choices[0].delta.content or ""
            # Hold while a think block is open, configured for reasoning or not: a leaked block
            # would otherwise be spoken, and the answer after it cut short.
            if (" thinking" in raw and "</think>" not in raw) or (
                self.reasoning and "</think>" not in raw
            ):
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
        self.recent.extend([f"[{mmss(game_time)}] Player: {question}", f"You: {' '.join(spoken)}"])
        self._log("answer", game_time, start, question=question, text=" ".join(spoken))

    def tip(self, digest: str, game_time: float) -> str | None:
        start = time.monotonic()
        text, usage = self._complete(digest, TIP_REQUEST[self.mode])
        # ponytail: a tip starting with "None" is dropped; use a structured reply if seen.
        tip = None if not text or text.upper().startswith("NONE") else text
        if tip:
            self.recent.append(f"[{mmss(game_time)}] You (tip): {tip}")
        self._log("tip", game_time, start, text=tip, none=tip is None, **usage)
        return tip

    def brief(self, civ: str, bonuses: list[dict], game_time: float) -> str:
        """Spoken opening brief on the civilization, from the game's own bonus texts."""
        start = time.monotonic()
        facts = "\n".join(f"- {b['name']}: {b['description']}" for b in bonuses)
        text, usage = self._complete(f"# Civilization: {civ}\n{facts}", BRIEF_REQUEST)
        if text:
            self.recent.append(f"[{mmss(game_time)}] You (brief): {text}")
        self._log("brief", game_time, start, text=text, **usage)
        return text

    def _complete(self, digest: str, request: str) -> tuple[str, dict]:
        """One non-streamed request with tip effort: (visible text, token counts)."""
        response = self.tip_client.chat.completions.create(
            model=self.model, messages=self._messages(digest, request), extra_body=self.tip_extra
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
