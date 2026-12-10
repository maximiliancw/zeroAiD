"""A miniature replay: the commands.txt grammar, without the 100 KB of a real match."""

import json

# turn × 200 ms is the game time, so turn 300 is 1:00.
TURNS = 900  # 3:00


def _cmd(player: int, payload: dict) -> str:
    return f"cmd {player} {json.dumps(payload)}"


def commands_text(timestamp: int = 1000, human: int = 1) -> str:
    """One human and one AI player; the AI's commands must be ignored."""
    start = {
        "settings": {
            "PlayerData": [
                {"Name": "me", "Civ": "cart", "AI": False},
                {"Name": "Petra", "Civ": "gaul", "AI": "petra"},
            ]
        },
        "timestamp": timestamp,
        "matchID": "ABC123",
    }
    lines = [f"start {json.dumps(start)}"]
    script = {
        0: [
            _cmd(human, {"type": "construct", "entities": [1, 2], "queued": False}),
            _cmd(human, {"type": "gather", "entities": [1, 2], "queued": True}),
            _cmd(2, {"type": "gather", "entities": [9], "queued": False}),  # the AI: ignored
        ],
        100: [
            # A three-order chain on the same units.
            _cmd(human, {"type": "gather", "entities": [1], "queued": False}),
            _cmd(human, {"type": "gather", "entities": [1], "queued": True}),
            _cmd(human, {"type": "gather", "entities": [1], "queued": True}),
        ],
        200: [
            _cmd(human, {"type": "train", "entities": [3], "count": 1}),
            _cmd(human, {"type": "train", "entities": [3], "count": 5}),
            _cmd(human, {"type": "set-rallypoint", "entities": [3]}),
        ],
        400: [_cmd(human, {"type": "walk", "entities": [4, 5, 6]})],
        500: [_cmd(human, {"type": "gather", "entities": [1], "queued": False})],
        600: [_cmd(human, {"type": "attack", "entities": [4, 5], "target": 77})],
        700: [_cmd(human, {"type": "gather", "entities": [1], "queued": False})],
    }
    for turn in range(TURNS + 1):
        lines.append(f"turn {turn} 200")
        lines.extend(script.get(turn, []))
        lines.append("end")
    return "\n".join(lines) + "\n"


def write_replay(game, folder: str, timestamp: int = 1000, human: int = 1):
    """A replay directory shaped like the game's: <game>/replays/<version>/<date>/commands.txt."""
    path = game / "replays" / "0.28.0" / folder
    path.mkdir(parents=True, exist_ok=True)
    (path / "commands.txt").write_text(commands_text(timestamp, human), encoding="utf-8")
    return path
