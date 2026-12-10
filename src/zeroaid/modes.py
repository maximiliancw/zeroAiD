"""The three advisor modes: prompt text and tip pace, nothing else.

A mode changes only these two things, so the voice switch the design spec asks for later
(`match_mode`) needs nothing beyond picking a different spec.
"""

from dataclasses import dataclass
from typing import Literal

Mode = Literal["advisor", "coach", "teacher"]


@dataclass(frozen=True)
class ModeSpec:
    tip_interval: float  # game seconds between proactive tips
    answer_rule: str  # the closing rule of the system prompt
    tip_request: str  # what a proactive tip must be


MODES: dict[str, ModeSpec] = {
    "advisor": ModeSpec(
        tip_interval=180.0,
        answer_rule="Answer in at most three short sentences of plain spoken English, without"
        " lists or markdown.",
        tip_request="Give one tip for the next few minutes, or reply with exactly NONE if nothing"
        " important needs saying. Prefer NONE. Do not repeat alerts already given.",
    ),
    "coach": ModeSpec(
        tip_interval=90.0,
        answer_rule="Answer in at most three short sentences of plain spoken English, without"
        " lists or markdown. Always name the next concrete step.",
        tip_request="Give the next step toward the goal in one tip, or reply with exactly NONE"
        " only if the player is already doing it. Do not repeat alerts already given.",
    ),
    "teacher": ModeSpec(
        tip_interval=180.0,
        answer_rule="Answer in at most four short sentences of plain spoken English, without"
        " lists or markdown. Explain why it matters, not just what to do.",
        tip_request="Give one tip for the next few minutes and say why it matters, or reply with"
        " exactly NONE if nothing important needs saying. Do not repeat alerts already given.",
    ),
}


def spec(mode: str) -> ModeSpec:
    """The mode's spec; an unknown mode is a config error, not a surprise on the first call."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    return MODES[mode]
