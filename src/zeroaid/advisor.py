"""LLM calls: spoken answers to questions and occasional proactive tips."""

import json
import logging
import re
import time
from collections import deque
from collections.abc import Iterator
from pathlib import Path

from openai.types.chat import ChatCompletionMessageParam

from zeroaid.config import Endpoint
from zeroaid.digest import mmss

log = logging.getLogger(__name__)

SYSTEM = """You are the royal advisor of a player in the real-time strategy game 0 A.D. \
Speak to the player as "Sire". Be brief and concrete.

Game basics: matches go through the village, town and city phases; each advance unlocks \
buildings, units and technologies. Workers gather food, wood, stone and metal. Houses raise the \
population limit. Idle workers waste time. Rough counters: spearmen beat cavalry, cavalry beats \
ranged infantry, ranged infantry beats spearmen; siege engines and elephants break buildings.

Rules:
- Use only facts from the game report. If the report does not show something, say you cannot see it.
- Name only buildings and units listed under Options.
- Buildings under construction already count: do not advise building them again.
- The recent conversation is what the player and you said a moment ago; trust it over the \
report when the report lags behind.
- Give one recommendation and its reason in one clause.
- Answer in at most three short sentences of plain spoken English, without lists or markdown."""

TIP_REQUEST = (
    "Give one tip for the next few minutes, or reply with exactly NONE if nothing important "
    "needs saying. Prefer NONE. Do not repeat alerts already given."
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
    def __init__(self, endpoint: Endpoint, timeout: float, log_path: Path, client=None) -> None:
        self.model = endpoint.model
        self.reasoning = endpoint.reasoning
        self.answer_extra, self.tip_extra = (
            thinking(endpoint.answer_effort),
            thinking(endpoint.tip_effort),
        )
        self.client = client or endpoint.client(timeout)
        self.log_path = log_path
        self.recent: deque[str] = deque(maxlen=8)  # ponytail: last 8 lines, summarize if longer

    def _messages(self, digest: str, request: str) -> list[ChatCompletionMessageParam]:
        return [
            {"role": "system", "content": SYSTEM},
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
        raw, sent, spoken = "", 0, []
        for chunk in stream:
            if not chunk.choices:
                continue
            raw += chunk.choices[0].delta.content or ""
            if self.reasoning and "</think>" not in raw:
                continue
            pending = visible(raw)[sent:]
            ends = list(SENTENCE_END.finditer(pending))
            if not ends:
                continue
            cut = ends[-1].end()
            for sentence in SENTENCE_END.split(pending[:cut].strip()):
                spoken.append(sentence)
                yield sentence
            sent += cut
        if rest := visible(raw)[sent:].strip():
            spoken.append(rest)
            yield rest
        self.recent.extend([f"[{mmss(game_time)}] Player: {question}", f"You: {' '.join(spoken)}"])
        self._log("answer", game_time, start, question=question, text=" ".join(spoken))

    def tip(self, digest: str, game_time: float) -> str | None:
        start = time.monotonic()
        response = self.client.chat.completions.create(
            model=self.model,
            messages=self._messages(digest, TIP_REQUEST),
            extra_body=self.tip_extra,
        )
        text = visible(response.choices[0].message.content or "").strip()
        # ponytail: a tip starting with "None" is dropped; use a structured reply if seen.
        tip = None if not text or text.upper().startswith("NONE") else text
        if tip:
            self.recent.append(f"[{mmss(game_time)}] You (tip): {tip}")
        usage = getattr(response, "usage", None)
        self._log(
            "tip",
            game_time,
            start,
            text=tip,
            none=tip is None,
            tokens_in=getattr(usage, "prompt_tokens", None),
            tokens_out=getattr(usage, "completion_tokens", None),
        )
        return tip

    def _log(self, kind: str, game_time: float, start: float, **fields) -> None:
        latency = round(time.monotonic() - start, 2)
        log.info("%s at %s took %.2f s", kind, mmss(game_time), latency)
        record = {"at": time.time(), "game_time": round(game_time, 1), "kind": kind}
        record |= {"latency_s": latency, **fields}
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
