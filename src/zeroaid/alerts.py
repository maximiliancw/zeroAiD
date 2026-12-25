"""Rule-based alerts: instant and LLM-free, each with a cooldown in game seconds."""

import math
import random
import re
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from zeroaid import pace
from zeroaid.config import AlertConfig

TEMPLATES: dict[str, list[str]] = {
    "attack": [
        "Your Highness, our {target} is under attack!",
        "Enemies strike at our {target}!",
        "To arms! The {target} is under attack.",
    ],
    # Soldiers spread out gathering die to a rush one by one, so the sighting itself says what
    # to do: a tip would come 30 s later, after the first losses.
    "army": [
        "An enemy army approaches our {near}: {count} units, mostly {main}. Gather the soldiers"
        " at the civic center and ring the bell.",
        "Your Highness, {count} enemy units, mostly {main}, near our {near}. Pull the soldiers"
        " together at the civic center and ring the bell.",
        "Enemy forces sighted by our {near}: {count} strong, mostly {main}. Soldiers to the"
        " civic center, and ring the bell.",
    ],
    "housing": [
        "We need more houses, Your Highness. Our people have no room.",
        "Population is nearly at its limit. Build houses.",
        "Housing is almost full. Raise more houses.",
    ],
    "idle": [
        "{n} workers stand idle, Your Highness.",
        "Some of our people are idle: {n} workers await orders.",
        "{n} idle workers. Put them to work.",
    ],
    "float_use": [
        "{amount} {res} sits idle, Your Highness. Spend it on {option}.",
        "We hoard {amount} {res}. We can afford {option}.",
        "Your Highness, {amount} {res} lies unused. Consider {option}.",
    ],
    "float": [
        "Our {res} piles up unused: {amount} in store.",
        "Your Highness, we hoard {amount} {res}. Spend it.",
        "{amount} {res} sits idle in our stores.",
    ],
    "phase": [
        "We can now afford to advance to the {phase} phase.",
        "Your Highness, the {phase} phase is within our means.",
        "Our treasury allows the advance to the {phase} phase.",
    ],
    "income": [
        "Your Highness, our income has fallen to {total} per minute. Our {res} fell most.",
        "Our economy slows: {total} per minute now, and {res} fell most.",
        "Income is down to {total} per minute, Your Highness. Look to our {res} gatherers.",
    ],
    "trainer": [
        "The civic centre stands idle, Your Highness. Train women: one every eight seconds is"
        " how we grow.",
        "Nothing trains at our civic centre. Queue women and keep it busy.",
        "Our civic centre is silent, Your Highness. Set it to train women again.",
    ],
    "pace": [
        "Our houses hold {cap} souls, Your Highness. Petra grows to {town} before it ages.",
        "We are capped at {cap}. Petra reaches {town} before its town phase. Build houses.",
        "{cap} souls is all our houses hold, and Petra will have {town}. Raise houses now.",
    ],
}

EVENT_FRESH = 10.0  # game seconds an event counts as news (snapshots arrive every 2 s)
RESOURCES = ("food", "wood", "stone", "metal")  # the game's vegetarianFood is part of food
IDLE_WORSEN_STEP = 5  # workers, or half the last count when that is more: a smaller change waits
INCOME_RECENT = 60.0  # game seconds
INCOME_PRIOR = 120.0  # game seconds before the recent window
PACE_AFTER = 600.0  # game seconds before a low cap is a loss rather than the opening
# A female citizen costs 50 food and trains in 8 s (template_unit_support_female_citizen.xml).
TRAIN_FOOD = 50
TRAINER_AFTER = 60.0  # game seconds: before that the first queue of the match is still being set


def _lately(history: Sequence[dict], key) -> bool:
    """True when the last two snapshots both satisfy key: one reading is noise."""
    return len(history) >= 2 and all(key(s) for s in (history[-2], history[-1]))


def _gathered_at(history: Sequence[dict], t: float) -> dict | None:
    """The latest snapshot at or before game time t that carries gathered totals."""
    return next((h for h in reversed(history) if h["time"] <= t and "gathered" in h), None)


def income(history: Sequence[dict], start: float, end: float = 0.0) -> dict[str, float] | None:
    """Gathered per minute per resource from now-start to now-end; None without the data."""
    now = history[-1]["time"]
    a, b = _gathered_at(history, now - start), _gathered_at(history, now - end)
    if a is None or b is None or b["time"] <= a["time"]:
        return None
    minutes = (b["time"] - a["time"]) / 60
    return {r: (b["gathered"].get(r, 0) - a["gathered"].get(r, 0)) / minutes for r in RESOURCES}


def income_windows(history: Sequence[dict]) -> tuple[dict[str, float], dict[str, float]] | None:
    """(recent, prior) income, or None until both windows have data."""
    recent = income(history, INCOME_RECENT)
    prior = income(history, INCOME_RECENT + INCOME_PRIOR, INCOME_RECENT)
    return (recent, prior) if recent is not None and prior is not None else None


def options(snap: dict) -> dict[str, dict[str, dict[str, int]]]:
    """Build and train options as {name: cost}; v1 snapshots list names without costs."""
    raw = snap.get("options") or {}
    return {
        kind: v if isinstance(v := raw.get(kind, {}), dict) else {name: {} for name in v}
        for kind in ("build", "train")
    }


def shortfall(cost: dict[str, int], res: dict[str, float]) -> dict[str, int]:
    """What is missing to pay cost; empty when affordable."""
    return {r: math.ceil(n - res.get(r, 0)) for r, n in cost.items() if res.get(r, 0) < n}


def one_off(snap: dict) -> set[str]:
    """Options the player can own only once (heroes, wonders); v2 snapshots carry none."""
    return set((snap.get("options") or {}).get("oneOff") or ())


def spend_option(snap: dict, res: str) -> str | None:
    """The priciest affordable option that spends res, for a concrete resource alert."""
    have, once = snap.get("res", {}), one_off(snap)
    fits = [
        (sum(cost.values()), name)
        for kind in options(snap).values()
        for name, cost in kind.items()
        if res in cost and not shortfall(cost, have) and name not in once
    ]
    return max(fits)[1] if fits else None


Candidate = tuple[str, float, str, dict]  # key, cooldown (0 bypasses it), template, fields


def label(cls: str) -> str:
    """Turn a game class like "FemaleCitizen" into spoken words."""
    if cls == "CivCentre":
        return "civic center"
    return re.sub(r"(?<!^)(?=[A-Z])", " ", cls).lower()


def target_label(cls: str) -> str:
    """Name what an attack hit: "Other" is a unit or building outside the watched classes."""
    return "position" if cls == "Other" else label(cls)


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
        self._fight = -math.inf  # game time of the last attack event or visible threat
        self._dropping = False  # the previous snapshot already showed the drop
        self._idle_n = 0  # workers named in the last idle alert
        self._idle_repeats = 0  # cooldown-path repeats of the same idle count
        self._grown = False  # the opening is over: town phase reached or Petra's town-phase pop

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
        text = self.rng.choice(variants or TEMPLATES[template])  # a lone variant must not fail
        self._said[template] = text
        return text.format(**fields)

    def _candidates(self, history: Sequence[dict]) -> Iterator[Candidate]:
        c, snap = self.cfg, history[-1]
        now, res = snap["time"], snap.get("res", {})

        events = [e for e in snap.get("events", []) if e.get("seq", 0) > self._event_seq]
        self._event_seq = max([self._event_seq, *(e["seq"] for e in events)])
        # Older events are history (e.g. after a program restart), not news.
        recent = [e for e in events if now - e.get("time", now) <= EVENT_FRESH]
        # Gaia (owner 0, wild animals) biting a hunter is no enemy strike.
        hits = Counter(
            e.get("target", "Unit")
            for e in recent
            if e.get("type") == "attack" and e.get("attacker") != 0
        )
        # One siege hits walls, fields and soldiers alike: one alert per cooldown, not per class.
        if hits:
            main = max(sorted(hits), key=hits.__getitem__)  # the most-hit class, ties alphabetical
            yield "attack", c.attack_cooldown, "attack", {"target": target_label(main)}

        # The mod groups by owner and nearest structure class, so one army arrives in pieces.
        armies: dict[int, dict] = {}
        for t in snap.get("threats", []):
            if t["dist"] > c.army_max_dist:
                continue
            a = armies.setdefault(t["owner"], {**t, "count": 0, "classes": Counter()})
            a["count"] += t["count"]
            a["classes"].update(t["classes"])
            if t["dist"] < a["dist"]:  # the nearest piece names the army's place
                a["near"], a["dist"] = t["near"], t["dist"]
        for t in armies.values():
            if t["count"] >= c.army_min_units:
                main = max(t["classes"], key=t["classes"].get)
                fields = {"count": t["count"], "main": label(main), "near": label(t["near"])}
                yield f"army:{t['owner']}", c.army_cooldown, "army", fields

        if hits or snap.get("threats"):
            self._fight = now
        # Workers scatter and gathering stops in a raid: the economy nags hold their tongue in
        # and just after a fight, then what is still wrong is news again.
        quiet = now - self._fight >= c.income_quiet

        pop, cap = snap.get("pop", 0), snap.get("popCap", 0)
        house_coming = snap.get("foundations", {}).get("House", 0)
        housing = (
            0 < cap < snap.get("popMax", math.inf)
            and cap - pop <= c.housing_margin
            and house_coming < 2
        )
        if housing:
            yield "housing", c.housing_cooldown, "housing", {}

        petra = pace.Petra.from_snapshot(snap)
        town = petra.town_pop
        idle_n = snap.get("idle", {}).get("workers", 0)
        idle_lately = _lately(history, lambda s: s.get("idle", {}).get("workers", 0) >= c.idle_min)
        workers_idle = quiet and idle_lately
        # An idle civic centre is where a slow economy starts: Petra never leaves its own idle.
        # Housing and idle workers have their own nags; once the town phase is reached or
        # Petra's town-phase population was ever met, the opening is over and growth is no
        # longer the lesson, even after losses pull the population back down.
        self._grown = self._grown or pop >= town or snap.get("phase") in ("town", "city")
        cc_idle = _lately(history, lambda s: s.get("idleTrainers", {}).get("CivCentre"))
        if (
            cc_idle
            and now >= TRAINER_AFTER
            and not self._grown
            and pop < cap
            and res.get("food", 0) >= TRAIN_FOOD
            and not idle_lately  # scattered by a raid still counts: the idle nag is just muted
        ):
            yield "trainer", c.idle_cooldown, "trainer", {}

        # The absolute version of the housing alert: the cap itself, against Petra's pace.
        # It may speak in the same tick as the relative nag: one says "build houses", the other
        # says how far behind the pace that cap leaves us.
        if now >= PACE_AFTER and 0 < cap < town and not house_coming:
            yield "pace", c.pace_cooldown, "pace", {"cap": cap, "town": town}

        if workers_idle:
            n = idle_n
            # The same nag every minute is noise: speak up at once only when it got worse,
            # and back off while the same count keeps standing there.
            cooldown = c.idle_cooldown * 2 ** min(self._idle_repeats, 2)
            if n - self._idle_n >= max(IDLE_WORSEN_STEP, self._idle_n // 2):
                self._idle_repeats = 0
                self._idle_n = n
                yield "idle", 0, "idle", {"n": n}
            elif now - self._last.get("idle", -math.inf) >= cooldown:
                self._idle_repeats += 1
                self._idle_n = n
                yield "idle", 0, "idle", {"n": n}
        else:
            # Resolved: a recurrence restarts the ladder but keeps the clock and the last count,
            # so a number that flickers around the threshold cannot nag every minute.
            self._idle_repeats = 0

        floating = []
        for name, amount in res.items():
            if amount <= c.float_threshold:
                self._above.pop(name, None)
            elif now - self._above.setdefault(name, now) >= c.float_seconds:
                floating.append((amount, name))
        if floating:  # one shared cooldown: name only the biggest pile
            amount, name = max(floating)
            fields = {"res": name, "amount": round(amount)}
            if option := spend_option(snap, name):
                yield "float", c.float_cooldown, "float_use", fields | {"option": option}
            else:
                yield "float", c.float_cooldown, "float", fields

        nxt = snap.get("nextPhase")
        if (
            nxt
            and nxt.get("ready", True)  # older mods report resources only
            and not pace.phasing(snap)
            and not shortfall(nxt["cost"], res)
            # The advance is only news when the army can already meet the wave it invites:
            # this alert speaks first and silences the advisor for 30 s, so it must not be the
            # one telling the player to spend the army's wood on a phase.
            and not petra.army_short(snap)
        ):
            yield "phase", c.phase_cooldown, "phase", {"phase": nxt["name"]}

        rate, before = income_windows(history) or ({}, {})
        total, prior = sum(rate.values()), sum(before.values())
        drop = prior > 0 and total <= (1 - c.income_drop) * prior
        if drop and self._dropping and quiet:
            fell = min(RESOURCES, key=lambda r: rate[r] - before[r])
            yield "income", c.income_cooldown, "income", {"total": round(total), "res": fell}
        self._dropping = drop
