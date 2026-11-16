"""Configuration: endpoints, alert thresholds and the 0 A.D. user data folder."""

import os
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path

from openai import OpenAI
from pydantic import BaseModel, model_validator


class Endpoint(BaseModel):
    base_url: str
    model: str
    api_key_env: str = "OPENAI_API_KEY"
    reasoning: bool = False  # LLM only: hold speech until the model closes </think>

    def api_key(self) -> str:
        # Local servers ignore the key, but the OpenAI client requires one.
        return os.environ.get(self.api_key_env, "none")

    def client(self, timeout: float) -> OpenAI:
        return OpenAI(
            base_url=self.base_url, api_key=self.api_key(), timeout=timeout, max_retries=0
        )


class Speech(Endpoint):
    voice: str = "alloy"


class AlertConfig(BaseModel):
    attack_cooldown: float = 30
    army_min_units: int = 5
    army_max_dist: float = 60
    army_cooldown: float = 60
    housing_margin: int = 2
    housing_cooldown: float = 45
    idle_min: int = 3
    idle_cooldown: float = 60
    float_threshold: int = 1000
    float_seconds: float = 30
    float_cooldown: float = 120
    phase_cooldown: float = 120


class Config(BaseModel):
    llm: Endpoint
    stt: Endpoint | None = None
    tts: Speech | None = None
    voice: bool = True
    tip_interval: float = 180
    llm_timeout: float = 15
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


def load(path: Path) -> Config:
    return Config.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
