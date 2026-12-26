"""Render a match's snapshot history as a compact Markdown report for the LLM."""

from collections.abc import Sequence

from zeroaid import pace
from zeroaid.alerts import (
    INCOME_PRIOR,
    INCOME_RECENT,
    RESOURCES,
    income_windows,
    label,
    one_off,
    options,
    shortfall,
    target_label,
)

TREND_WINDOW = 180.0  # game seconds
EVENT_WINDOW = 120.0  # game seconds an event stays in the report; older ones are history
# What each key the mod reports does. The key itself comes from the game, which maps its scancode
# names to the player's keyboard layout: "Y" is "Z" on a German keyboard.
SHORTCUTS: dict[str, str] = {
    "backtowork": "send the selected units back to their last task",
    "idleworker": "select the next idle worker",
    "idlewarrior": "select the next idle warrior",
    "idleonly": "select only idle units",
    "stop": "stop the selected units",
}
# The town bell has no key: it is the two bell buttons on a building that raises an alert.
BELL = (
    "the two bell buttons on a Civic Centre, Storehouse, Farmstead or Market (the Market bells"
    " Traders): the gold one garrisons nearby civilians, the silver one sends them back to work"
)


def mmss(seconds: float) -> str:
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def _counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{label(k)} {v}" for k, v in sorted(counts.items())) or "none"


def _event(e: dict) -> str:
    match e.get("type"):
        case "attack":
            target = target_label(e.get("target", "Unit"))
            return f"attack on our {target} by player {e.get('attacker')}"
        case "phase":
            return f"phase {e.get('phase')} {e.get('state')}"
        case "tribute":
            return f"tribute from player {e.get('from')}: {e.get('amounts')}"
        case other:
            return str(other)


def _option(name: str, cost: dict[str, int], res: dict[str, float]) -> str:
    if not cost:
        return name
    missing = shortfall(cost, res)
    status = (
        "need " + ", ".join(f"{n} {r}" for r, n in missing.items()) if missing else "affordable"
    )
    return f"{name} ({', '.join(f'{r} {n}' for r, n in cost.items())}; {status})"


def _income(history: Sequence[dict]) -> list[str]:
    if not (windows := income_windows(history)):
        return []
    recent, prior = windows
    parts = ", ".join(f"{r} {recent[r]:.0f} ({recent[r] - prior[r]:+.0f})" for r in RESOURCES)
    total, before = sum(recent.values()), sum(prior.values())
    change = f" ({(total - before) / before:+.0%})" if before else ""
    return [
        f"- Income per minute (last {mmss(INCOME_RECENT)} vs prior {mmss(INCOME_PRIOR)}):"
        f" {parts}; total {total:.0f}{change}"
    ]


def _fixed(s: dict, petra: pace.Petra) -> list[str]:
    """What stays the same for the whole match, so the report opens with the same text in every
    request and a server can reuse its cache of that prefix."""
    return [
        "## Fixed for this match",
        f"- {petra.label}: {petra.summary()}",
        # Its own line, because the deadline outranks the phase: a tip that trades the army for
        # an advance loses the match, and the model has to see the wave as a deadline.
        f"- Petra's attacks: {petra.attack_summary()}.",
        "## Shortcuts (name one only when it fixes the situation)",
        *(
            f"- {key}: {SHORTCUTS[name]}"
            for name, key in (s.get("hotkeys") or {}).items()
            if name in SHORTCUTS
        ),
        f"- Town bell: {BELL}",
    ]


def _pace(s: dict, petra: pace.Petra) -> list[str]:
    """What Petra's own rules would have given it in our place at this match's difficulty: the
    yardstick the advisor measures the player against."""
    town = petra.town_pop
    lines = []
    pop, cap = s.get("pop", 0), s.get("popCap") or 0
    if pop < town:
        line = f"- Our population is {pop} of a cap of {cap}: Petra reaches {town} before it ages"
        if 0 < cap < town:  # a cap below the mark is the loss; a low population is just early
            line += ", so we cannot field an army at its pace"
        lines.append(line)
    gaps = petra.shadow(s)
    lines.append(
        "- Petra in our place would already have: " + "; ".join(gaps)
        if gaps
        else "- Petra in our place would have nothing we lack: we match its build."
    )
    return lines


def render(history: Sequence[dict], recent_alerts: Sequence[str] = ()) -> str:
    s = history[-1]
    now = s["time"]
    petra = pace.Petra.from_snapshot(s)
    past = next(h for h in history if now - h["time"] <= TREND_WINDOW)
    res, old = s.get("res", {}), past.get("res", {})
    trend = ", ".join(
        f"{r} {res.get(r, 0):.0f} ({res.get(r, 0) - old.get(r, 0):+.0f})" for r in RESOURCES
    )
    idle, own = s.get("idle", {}), s.get("own", {})
    idle_line = f"- Idle: {idle.get('workers', 0)} workers, {idle.get('military', 0)} soldiers"
    if s.get("idleTrainers"):
        idle_line += f"; idle buildings: {_counts(s['idleTrainers'])}"
    lines = [
        *_fixed(s, petra),
        f"# Game report at {mmss(now)}",
        f"- Civilization: {s.get('civ', '?')}, phase: {s.get('phase') or 'village'}",
        f"- Resources (change over last {mmss(now - past['time'])}): {trend}",
        *_income(history),
        f"- Population: {s.get('pop', 0)}/{s.get('popCap') or 0} (max {s.get('popMax', '?')})",
        *_pace(s, petra),
        idle_line,
        f"- Units: {_counts(own.get('units', {}))}",
        f"- Buildings: {_counts(own.get('buildings', {}))}",
        f"- Under construction: {_counts(s.get('foundations', {}))}",
        f"- Researching: {', '.join(s.get('researching', [])) or 'nothing'}",
    ]
    if nxt := s.get("nextPhase"):
        cost = ", ".join(f"{k} {v}" for k, v in nxt["cost"].items())
        # The game also answers "not ready" while the phase itself is being researched. The army
        # gate is ours, the same one the phase alert uses: the advance invites Petra's wave.
        needs = []
        if not pace.phasing(s):
            if not nxt["ready"]:
                needs.append(nxt.get("needs") or "requirements unmet")
            if short := petra.army_short(s):
                needs.append(f"{short} more soldiers to meet Petra's smallest wave")
        blocked = f"; not yet allowed: {' and '.join(needs)}" if needs else ""
        lines.append(f"- Next phase: {nxt['name']} (costs {cost}{blocked})")
    lines.append("## Visible enemies near our buildings")
    lines += [
        f"- Player {t['owner']}: {t['count']} units ({_counts(t['classes'])}),"
        f" {t['dist']} m from our {label(t['near'])}"
        for t in s.get("threats", [])
    ] or ["- none visible"]
    lines.append("## Recent events")
    events = [e for e in s.get("events", []) if now - e.get("time", now) <= EVENT_WINDOW]
    lines += [f"- {mmss(e.get('time', now))} {_event(e)}" for e in events[-5:]] or ["- none"]
    lines.append("## Alerts already given")
    lines += [f"- {a}" for a in recent_alerts] or ["- none"]
    opts = options(s)
    once = one_off(s)  # heroes and wonders: "affordable" is no reason to name them
    lines.append("## Options (use only these names)")
    for kind in ("build", "train"):
        listed = ", ".join(
            _option(n, c, res) for n, c in sorted(opts[kind].items()) if n not in once
        )
        lines.append(f"- {kind.capitalize()}: {listed or 'unknown'}")
    return "\n".join(lines)


def signature(s: dict) -> tuple:
    """Coarse fingerprint of a snapshot: proactive tips are skipped while it stays the same."""
    own = s.get("own", {})
    return (
        s.get("phase"),
        s.get("pop", 0) // 5,
        s.get("popCap", 0),
        tuple(sorted(own.get("buildings", {}).items())),
        tuple(sorted((k, v // 5) for k, v in own.get("units", {}).items())),
        bool(s.get("threats")),
        tuple(s.get("res", {}).get(r, 0) // 250 for r in RESOURCES),
    )
