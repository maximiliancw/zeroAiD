"""Configuration: endpoints, alert thresholds and the 0 A.D. user data folder."""

import functools
import ipaddress
import logging
import os
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from zeroaid.modes import MODES, Mode

log = logging.getLogger(__name__)


@functools.cache  # one keychain read per item; a failure is not cached
def _keychain(item: str) -> str:
    return subprocess.run(
        ["security", "find-generic-password", "-s", item, "-w"],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,  # a locked keychain must not hang the speech thread
    ).stdout.strip()


# An unknown key (a typo, or a key under the wrong table header) is an error, not a no-op.
class Endpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str
    model: str = ""  # unused by DeepSeek's speech tools
    api: Literal["openai", "deepseek"] = (
        "openai"  # speech only: DeepSeek's /tools/asr and /tools/tts
    )
    api_key_env: str = "OPENAI_API_KEY"
    api_key_keychain: str | None = None  # macOS keychain service name; wins over api_key_env
    reasoning: bool = False  # LLM only: hold speech until the model closes </think>
    # LLM only: caps a reply; None sends nothing (server default). DeepSeek and local servers
    # count thinking tokens against it, and a high-effort tip thinks for about 1800 of them, so a
    # cap below 4096 leaves tips empty. The timeouts already bound a reply that runs away.
    max_tokens: int | None = Field(None, gt=0)
    # LLM only, DeepSeek-style thinking per request kind; None sends nothing (server default).
    answer_effort: Literal["off", "low", "high", "max"] | None = None
    tip_effort: Literal["off", "low", "high", "max"] | None = None

    @functools.cached_property
    def trusted(self) -> bool:
        """https, or a loopback host: the only places the key may go over the wire."""
        url = urlsplit(self.base_url)
        host = url.hostname or ""
        try:
            ok = (
                url.scheme == "https"
                or host == "localhost"
                or ipaddress.ip_address(host).is_loopback
            )
        except ValueError:
            ok = False
        if not ok:  # once per endpoint: the property is cached, api_key() runs on every request
            log.warning(
                "not sending the API key to %s: it is neither https nor loopback", self.base_url
            )
        return ok

    def api_key(self) -> str:
        if not self.trusted:
            return "none"
        if self.api_key_keychain:
            return _keychain(self.api_key_keychain)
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
    alert_voice: str | None = None  # a second voice for alerts, so they stand out from tips

    def voice_id(self, name: str | None = None) -> str:
        name = name or self.voice
        return VOICES[self.api].get(name, name)


class AlertConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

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
    income_quiet: float = 60  # seconds after a fight the income and idle nags stay silent


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    llm: Endpoint
    stt: Endpoint | None = None
    tts: Speech | None = None
    voice: bool = True
    mode: Mode = "advisor"
    # Game seconds between tips; overrides the mode's pace (see docs/configuration.md).
    tip_interval: float | None = None
    civ_brief: bool = True  # speak the civilization's bonuses and technologies once at match start
    llm_timeout: float = 15
    # Every non-streamed request (tips, the civ brief): the whole answer
    # arrives at once, after the model has finished thinking at high effort.
    tip_timeout: float = 40
    audio_timeout: float = 10
    game_dir: Path | None = None
    alerts: AlertConfig = AlertConfig()

    @field_validator("game_dir", mode="before")
    @classmethod
    def _expand_home(cls, value):
        # "" is no folder: validated as a Path it would be "." and name the current directory.
        if isinstance(value, str | os.PathLike):
            return Path(value).expanduser() if value != "" else None
        return value

    @model_validator(mode="after")
    def _voice_needs_speech(self) -> "Config":
        if self.voice and (self.stt is None or self.tts is None):
            raise ValueError("voice = true needs [stt] and [tts] sections (or set voice = false)")
        return self

    def game(self) -> Path:
        return self.game_dir or game_dir()

    @property
    def tip_seconds(self) -> float:
        """Game seconds between proactive tips: the mode's pace unless the config overrides it."""
        return self.tip_interval if self.tip_interval is not None else MODES[self.mode].tip_interval

    def user_cfg(self) -> Path:
        # Only macOS keeps the config inside the game's user-data folder.
        if self.game_dir and sys.platform == "darwin":
            return self.game_dir / "config/user.cfg"
        return game_config_file()


def where(
    platform: str | None, env: Mapping[str, str] | None, home: Path | None
) -> tuple[str, Mapping[str, str], Path]:
    """The path functions' optional (platform, env, home) filled in from this machine."""
    return platform or sys.platform, os.environ if env is None else env, home or Path.home()


def game_dir(
    platform: str | None = None, env: Mapping[str, str] | None = None, home: Path | None = None
) -> Path:
    """The 0 A.D. user data folder that holds mods/. The Windows path is unverified."""
    platform, env, home = where(platform, env, home)
    if platform == "darwin":
        return home / "Library/Application Support/0ad"
    if platform == "win32":
        return home / "Documents/My Games/0ad"
    return Path(env.get("XDG_DATA_HOME") or home / ".local/share") / "0ad"


def config_path(
    platform: str | None = None, env: Mapping[str, str] | None = None, home: Path | None = None
) -> Path:
    platform, env, home = where(platform, env, home)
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
    platform, env, home = where(platform, env, home)
    if platform == "darwin":
        return game_dir(platform, env, home) / "config/user.cfg"
    return config_root(platform, env, home) / "0ad/config/user.cfg"


def exchange_dir(game: Path) -> Path:
    """Where the mod's WriteJSONFile("moddata/zeroaid/...") calls land."""
    return game / "mods" / "user" / "moddata" / "zeroaid"


def parse(text: str) -> Config:
    return Config.model_validate(tomllib.loads(text))


def load(path: Path) -> Config:
    return parse(path.read_text(encoding="utf-8"))


def game_dir_in(path: Path) -> Path | None:
    """The game folder a config file names, without validating the rest: `uninstall` must work
    with a broken config. None when the file names none or cannot be read."""
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8")).get("game_dir")
    except (OSError, ValueError):
        return None
    return Path(str(raw)).expanduser() if raw else None
