"""Rule-based alerts: instant and LLM-free, each with a cooldown in game seconds."""

import math
import random
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from zeroaid.config import AlertConfig

TEMPLATES: dict[str, list[str]] = {
    "attack": [
        "Sire, our {target} is under attack!",
        "Enemies strike at our {target}!",
        "To arms! The {target} is under attack.",
    ],
    "army": [
        "An enemy army approaches our {near}: {count} units, mostly {main}.",
        "Sire, {count} enemy units, mostly {main}, near our {near}.",
        "Enemy forces sighted by our {near}: {count} strong, mostly {main}.",
    ],
    "housing": [
        "We need more houses, Sire. Our people have no room.",
        "Population is nearly at its limit. Build houses.",
        "Housing is almost full. Raise more houses.",
    ],
    "idle": [
        "{n} workers stand idle, Sire.",
        "Some of our people are idle: {n} workers await orders.",
        "{n} idle workers. Put them to work.",
    ],
    "float": [
        "Our {res} piles up unused: {amount} in store.",
        "Sire, we hoard {amount} {res}. Spend it.",
        "{amount} {res} sits idle in our stores.",
    ],
    "phase": [
        "We can now afford to advance to the {phase} phase.",
        "Sire, the {phase} phase is within our means.",
        "Our treasury allows the advance to the {phase} phase.",
    ],
}

EVENT_FRESH = 10.0  # game seconds an event counts as news (snapshots arrive every 2 s)

Candidate = tuple[str, float, str, dict]  # key, cooldown, template, fields


def label(cls: str) -> str:
    """Turn a game class like "FemaleCitizen" into spoken words."""
    if cls == "CivCentre":
        return "civic center"
    return re.sub(r"(?<!^)(?=[A-Z])", " ", cls).lower()


@dataclass(frozen=True)
class Alert:
    key: str
    text: str


class Alerts:
    """Evaluate one match's snapshot history. Create a new instance per match."""

    def __init__(self, cfg: AlertConfig, rng: random.Random | None = None) -> None:
        self.cfg = cfg
        self.rng = rng or random.Random()
        self._last: dict[str, float] = {}
        self._said: dict[str, str] = {}
        self._above: dict[str, float] = {}
        self._event_seq = 0

    def evaluate(self, history: Sequence[dict]) -> list[Alert]:
        now = history[-1]["time"]
        alerts = []
        for key, cooldown, template, fields in list(self._candidates(history)):
            if now - self._last.get(key, -math.inf) < cooldown:
                continue
            self._last[key] = now
            alerts.append(Alert(key, self._say(template, fields)))
        return alerts

    def _say(self, template: str, fields: dict) -> str:
        variants = [t for t in TEMPLATES[template] if t != self._said.get(template)]
        text = self.rng.choice(variants)
        self._said[template] = text
        return text.format(**fields)

    def _candidates(self, history: Sequence[dict]) -> Iterator[Candidate]:
        c, snap = self.cfg, history[-1]
        now, res = snap["time"], snap.get("res", {})

        events = [e for e in snap.get("events", []) if e.get("seq", 0) > self._event_seq]
        self._event_seq = max([self._event_seq, *(e["seq"] for e in events)])
        # Older events are history (e.g. after a program restart), not news.
        recent = [e for e in events if now - e.get("time", now) <= EVENT_FRESH]
        attacked = {e.get("target", "Unit") for e in recent if e.get("type") == "attack"}
        for target in sorted(attacked):
            yield f"attack:{target}", c.attack_cooldown, "attack", {"target": label(target)}

        for t in snap.get("threats", []):
            if t["count"] >= c.army_min_units and t["dist"] <= c.army_max_dist:
                main = max(t["classes"], key=t["classes"].get)
                fields = {"count": t["count"], "main": label(main), "near": label(t["near"])}
                yield f"army:{t['owner']}:{t['near']}", c.army_cooldown, "army", fields

        pop, cap = snap.get("pop", 0), snap.get("popCap", 0)
        if (
            0 < cap < snap.get("popMax", math.inf)
            and cap - pop <= c.housing_margin
            and snap.get("foundations", {}).get("House", 0) < 2
        ):
            yield "housing", c.housing_cooldown, "housing", {}

        if len(history) >= 2 and all(
            s.get("idle", {}).get("workers", 0) >= c.idle_min for s in (history[-2], history[-1])
        ):
            yield "idle", c.idle_cooldown, "idle", {"n": snap["idle"]["workers"]}

        floating = []
        for name, amount in res.items():
            if amount <= c.float_threshold:
                self._above.pop(name, None)
            elif now - self._above.setdefault(name, now) >= c.float_seconds:
                floating.append((amount, name))
        if floating:  # one shared cooldown: name only the biggest pile
            amount, name = max(floating)
            yield "float", c.float_cooldown, "float", {"res": name, "amount": round(amount)}

        nxt = snap.get("nextPhase")
        if (
            nxt
            and not any(r.startswith("phase_") for r in snap.get("researching", []))
            and all(res.get(k, 0) >= v for k, v in nxt["cost"].items())
        ):
            yield "phase", c.phase_cooldown, "phase", {"phase": nxt["name"]}
