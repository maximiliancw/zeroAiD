"""Build v1 snapshots for tests. Fields mirror the spec's state.json contract."""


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
        "own": {"units": {"FemaleCitizen": 6, "Infantry": 4}, "buildings": {"CivCentre": 1}},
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
