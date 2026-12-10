"""Configuration: endpoints, alert thresholds and the 0 A.D. user data folder."""

import os
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from openai import OpenAI
from pydantic import BaseModel, model_validator

from zeroaid.modes import MODES, Mode


class Endpoint(BaseModel):
    base_url: str
    model: str = ""  # unused by DeepSeek's speech tools
    api: Literal["openai", "deepseek"] = (
        "openai"  # speech only: DeepSeek's /tools/asr and /tools/tts
    )
    api_key_env: str = "OPENAI_API_KEY"
    api_key_keychain: str | None = None  # macOS keychain service name; wins over api_key_env
    reasoning: bool = False  # LLM only: hold speech until the model closes </think>
    # LLM only, DeepSeek-style thinking per request kind; None sends nothing (server default).
    answer_effort: Literal["off", "low", "high", "max"] | None = None
    tip_effort: Literal["off", "low", "high", "max"] | None = None

    def api_key(self) -> str:
        if self.api_key_keychain:
            return subprocess.run(
                ["security", "find-generic-password", "-s", self.api_key_keychain, "-w"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        # Local servers ignore the key, but the OpenAI client requires one.
        return os.environ.get(self.api_key_env, "none")

    @model_validator(mode="after")
    def needs_model(self):
        if self.api == "openai" and not self.model:
            raise ValueError('model is required unless api = "deepseek"')
        return self

    def client(self, timeout: float) -> OpenAI:
        return OpenAI(
            base_url=self.base_url, api_key=self.api_key(), timeout=timeout, max_retries=0
        )


VOICES = {
    "deepseek": {"male": "tide", "female": "stella"},
    "openai": {"male": "onyx", "female": "nova"},
}


class Speech(Endpoint):
    voice: str = "female"  # "male", "female", or the provider's own voice name

    def voice_id(self) -> str:
        return VOICES[self.api].get(self.voice, self.voice)


class AlertConfig(BaseModel):
    attack_cooldown: float = 30
    army_min_units: int = 5
    army_max_dist: float = 60
    army_cooldown: float = 60
    housing_margin: int = 2
    housing_cooldown: float = 120
    pace_cooldown: float = 600
    idle_min: int = 3
    idle_cooldown: float = 180
    float_threshold: int = 1000
    float_seconds: float = 30
    float_cooldown: float = 300
    phase_cooldown: float = 120
    income_drop: float = 0.25
    income_cooldown: float = 180
    income_quiet: float = 60


class Config(BaseModel):
    llm: Endpoint
    stt: Endpoint | None = None
    tts: Speech | None = None
    voice: bool = True
    mode: Mode = "advisor"
    # Overrides the mode's pace. Kept because older configs set it; the mode is the normal knob.
    tip_interval: float | None = None
    civ_brief: bool = True  # speak the civilization's bonuses and technologies once at match start
    llm_timeout: float = 15
    # Every non-streamed request (tips, the civ brief, `zeroaid check`): the whole answer
    # arrives at once, after the model has finished thinking at high effort.
    tip_timeout: float = 40
    audio_timeout: float = 10
    game_dir: Path | None = None
    alerts: AlertConfig = AlertConfig()

    @model_validator(mode="after")
    def _voice_needs_speech(self) -> "Config":
        if self.voice and (self.stt is None or self.tts is None):
            raise ValueError("voice = true needs [stt] and [tts] sections (or set voice = false)")
        return self

    def exchange_dir(self) -> Path:
        return exchange_dir(self.game_dir or game_dir())

    @property
    def tip_seconds(self) -> float:
        """Game seconds between proactive tips: the mode's pace unless the config overrides it."""
        return self.tip_interval if self.tip_interval is not None else MODES[self.mode].tip_interval

    def user_cfg(self) -> Path:
        # Only macOS keeps the config inside the game's user-data folder.
        if self.game_dir and sys.platform == "darwin":
            return self.game_dir / "config/user.cfg"
        return game_config_file()


def game_dir(
    platform: str | None = None, env: Mapping[str, str] | None = None, home: Path | None = None
) -> Path:
    """The 0 A.D. user data folder that holds mods/. The Windows path is unverified."""
    platform, env, home = (
        platform or sys.platform,
        os.environ if env is None else env,
        home or Path.home(),
    )
    if platform == "darwin":
        return home / "Library/Application Support/0ad"
    if platform == "win32":
        return home / "Documents/My Games/0ad"
    return Path(env.get("XDG_DATA_HOME") or home / ".local/share") / "0ad"


def config_path(
    platform: str | None = None, env: Mapping[str, str] | None = None, home: Path | None = None
) -> Path:
    platform, env, home = (
        platform or sys.platform,
        os.environ if env is None else env,
        home or Path.home(),
    )
    if platform == "darwin":
        return home / "Library/Application Support/zeroaid/config.toml"
    return config_root(platform, env, home) / "zeroaid/config.toml"


def config_root(platform: str, env: Mapping[str, str], home: Path) -> Path:
    """Where Windows and Linux keep per-user config (APPDATA, XDG_CONFIG_HOME)."""
    if platform == "win32":
        return Path(env.get("APPDATA") or home / "AppData/Roaming")
    return Path(env.get("XDG_CONFIG_HOME") or home / ".config")


def game_config_file(
    platform: str | None = None, env: Mapping[str, str] | None = None, home: Path | None = None
) -> Path:
    """The game's user.cfg. The Linux and Windows paths are unverified."""
    platform, home = platform or sys.platform, home or Path.home()
    env = os.environ if env is None else env
    if platform == "darwin":
        return game_dir(platform, env, home) / "config/user.cfg"
    return config_root(platform, env, home) / "0ad/config/user.cfg"


def exchange_dir(game: Path) -> Path:
    """Where the mod's WriteJSONFile("moddata/zeroaid/...") calls land."""
    return game / "mods" / "user" / "moddata" / "zeroaid"


# The keys the advisor may name, with what they do. 0 A.D. 0.28.0's defaults; a user.cfg
# override wins, so the advisor never names a key the player has rebound.
SHORTCUTS: dict[str, str] = {
    "backtowork": "send the selected units back to their last task",
    "idleworker": "select the next idle worker",
    "idlewarrior": "select the next idle warrior",
    "idleonly": "select only idle units",
    "stop": "stop the selected units",
}
DEFAULT_KEYS: dict[str, str] = {
    "backtowork": "Y",
    "idleworker": ".",
    "idlewarrior": "/",
    "idleonly": "I",
    "stop": "H",
}
# The game's internal key names, as the player sees them (data/config/keys.txt). A name not
# listed here (A-Z, F1-F12, arrows) already reads the way the player sees it.
GLYPHS: dict[str, str] = {
    "Minus": "-",
    "Plus": "=",
    "LeftBracket": "[",
    "RightBracket": "]",
    "Backslash": "\\",
    "Semicolon": ";",
    "Quote": "'",
    "BackQuote": "`",
    "Comma": ",",
    "Period": ".",
    "Slash": "/",
    "NumDecimal": "Keypad .",
    "NumDivide": "Keypad /",
    "NumMultiply": "Keypad *",
    "NumMinus": "Keypad -",
    "NumEquals": "Keypad =",
    "NumEnter": "Keypad Enter",
    "NumPlus": "Keypad +",
    **{f"Num{n}": f"Keypad {n}" for n in "0123456789"},
}
# The town bell has no key: it is the two bell buttons on a building that raises an alert.
BELL = (
    "the two bell buttons on a Civic Centre, Storehouse, Farmstead or Market (the Market bells"
    " Traders): the gold one garrisons nearby civilians, the silver one sends them back to work"
)


def shortcuts(user_cfg: Path | None = None) -> dict[str, str]:
    """The keys the advisor may name: the defaults, overridden by the game's own user.cfg.

    Both spellings the game accepts are read: `hotkey.session.backtowork = "Y"` and a
    `[hotkey.session]` section with a bare `backtowork = "Y"`. A key the player unbound is
    dropped rather than left at its default, so the advisor never names a dead key.
    """
    keys = dict(DEFAULT_KEYS)
    try:
        text = (user_cfg or game_config_file()).read_text(encoding="utf-8")
    except OSError:
        return keys
    section = ""
    for line in text.splitlines():
        line = line.split(";")[0].strip()  # a trailing comment is not part of the value
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        name, _, raw = line.partition("=")
        name = name.strip()
        full = name if name.startswith("hotkey.") else f"{section}.{name}"
        if not full.startswith(("hotkey.session.", "hotkey.selection.")):
            continue
        key = full.split(".", 2)[2]
        if key not in keys:
            continue
        # The game writes a multi-binding as `"a", "b"`, so split before stripping quotes.
        first = raw.split(",")[0].strip().strip('"').strip()
        if first:
            keys[key] = GLYPHS.get(first, first)
        else:
            keys.pop(key, None)
    return keys


def load(path: Path) -> Config:
    return Config.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
