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
)

TREND_WINDOW = 180.0  # game seconds


def mmss(seconds: float) -> str:
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def _counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{label(k)} {v}" for k, v in sorted(counts.items())) or "none"


def _event(e: dict) -> str:
    match e.get("type"):
        case "attack":
            return f"attack on our {label(e.get('target', 'Unit'))} by player {e.get('attacker')}"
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


def _pace(s: dict) -> list[str]:
    """Petra's own pace, so the advisor can say what the player's cap costs him."""
    pop_max = s.get("popMax") or 300
    town, workers = pace.town_phase_pop(pop_max), pace.target_workers(pop_max)
    lines = [
        f"- Petra's pace: {town} units before it researches town phase, {workers} workers,"
        f" first barracks at {pace.BARRACKS_POP} pop, first attack {pace.FIRST_WAVE[0]}-"
        f"{pace.FIRST_WAVE[1]} units"
        f" (an aggressive Petra ages at {pace.AGGRESSIVE_TOWN_POP} pop and rushes instead)"
    ]
    if (cap := s.get("popCap", 0)) < town:
        lines.append(
            f"- Our cap is {cap}: below Petra's {town}-unit mark, so we cannot field an army"
            " at its pace"
        )
    return lines


def render(history: Sequence[dict], recent_alerts: Sequence[str] = ()) -> str:
    s = history[-1]
    now = s["time"]
    past = next(h for h in history if now - h["time"] <= TREND_WINDOW)
    res, old = s.get("res", {}), past.get("res", {})
    trend = ", ".join(
        f"{r} {res.get(r, 0):.0f} ({res.get(r, 0) - old.get(r, 0):+.0f})" for r in RESOURCES
    )
    idle, own = s.get("idle", {}), s.get("own", {})
    lines = [
        f"# Game report at {mmss(now)}",
        f"- Civilization: {s.get('civ', '?')}, phase: {s.get('phase') or 'village'}",
        f"- Resources (change over last {mmss(now - past['time'])}): {trend}",
        *_income(history),
        f"- Population: {s.get('pop', 0)}/{s.get('popCap', 0)} (max {s.get('popMax', '?')})",
        *_pace(s),
        f"- Idle: {idle.get('workers', 0)} workers, {idle.get('military', 0)} soldiers",
        f"- Units: {_counts(own.get('units', {}))}",
        f"- Buildings: {_counts(own.get('buildings', {}))}",
        f"- Under construction: {_counts(s.get('foundations', {}))}",
        f"- Researching: {', '.join(s.get('researching', [])) or 'nothing'}",
    ]
    if nxt := s.get("nextPhase"):
        cost = ", ".join(f"{k} {v}" for k, v in nxt["cost"].items())
        lines.append(f"- Next phase: {nxt['name']} (costs {cost})")
    lines.append("## Visible enemies near our buildings")
    lines += [
        f"- Player {t['owner']}: {t['count']} units ({_counts(t['classes'])}),"
        f" {t['dist']} m from our {label(t['near'])}"
        for t in s.get("threats", [])
    ] or ["- none visible"]
    lines.append("## Recent events")
    lines += [f"- {mmss(e.get('time', 0))} {_event(e)}" for e in s.get("events", [])[-5:]] or [
        "- none"
    ]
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
