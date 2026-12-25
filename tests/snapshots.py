"""Build v1 snapshots (pass v=2 and dict options for v2). Fields mirror the state.json contract."""


def snap(t: float, **fields) -> dict:
    base = {
        "v": 1,
        "seq": int(t * 10),
        "time": float(t),
        "match": 1,
        "player": 1,
        "civ": "athen",
        "phase": "village",
        "res": {"food": 100, "wood": 100, "stone": 100, "metal": 100},
        "pop": 10,
        "popCap": 20,
        "popMax": 300,
        "idle": {"workers": 0, "military": 0},
        "own": {"units": {"Civilian": 6, "Infantry": 4}, "buildings": {"CivCentre": 1}},
        "foundations": {},
        "researching": [],
        "options": {"build": ["House"], "train": ["Hoplite"]},
        "nextPhase": None,
        "threats": [],
        "events": [],
        "adviceSeq": 0,
        "buildMs": 3,
    }
    return base | fields


def economy(until: float, rate, step: float = 2, **fields) -> list[dict]:
    """v2 snapshots every step s up to until; food and wood are gathered at rate(t) per minute."""
    out, total, t = [], 0.0, 0.0
    while t <= until:
        gathered = {"food": total, "wood": total, "stone": 0, "metal": 0, "vegetarianFood": total}
        out.append(snap(t, v=2, gathered=gathered, **fields))
        total += rate(t) * step / 60
        t += step
    return out


def attack_event(seq, time=0.0):
    return {"seq": seq, "time": time, "type": "attack", "target": "House", "attacker": 2}
