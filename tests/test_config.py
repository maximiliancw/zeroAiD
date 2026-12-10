import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from zeroaid.config import Config, config_path, game_dir, load

HOME = Path("/home/u")
LLM = {"base_url": "http://localhost:8080/v1", "model": "m"}


def test_game_dir_per_platform():
    assert game_dir("darwin", {}, HOME) == HOME / "Library/Application Support/0ad"
    assert game_dir("linux", {}, HOME) == HOME / ".local/share/0ad"
    assert game_dir("linux", {"XDG_DATA_HOME": "/x"}, HOME) == Path("/x/0ad")
    assert game_dir("win32", {}, HOME) == HOME / "Documents/My Games/0ad"


def test_config_path_per_platform():
    mac = HOME / "Library/Application Support/zeroaid/config.toml"
    assert config_path("darwin", {}, HOME) == mac
    assert config_path("linux", {}, HOME) == HOME / ".config/zeroaid/config.toml"
    assert config_path("win32", {"APPDATA": "/ad"}, HOME) == Path("/ad/zeroaid/config.toml")


def test_load_minimal_text_only_config(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('voice = false\n[llm]\nbase_url = "http://localhost:8080/v1"\nmodel = "q"\n')
    cfg = load(path)
    assert cfg.llm.model == "q"
    assert cfg.mode == "advisor" and cfg.tip_seconds == 180
    assert cfg.alerts.idle_min == 3


def test_mode_sets_the_tip_pace_unless_the_config_overrides_it():
    def cfg(**extra):
        return Config.model_validate({"llm": LLM, "voice": False} | extra)

    assert cfg(mode="coach").tip_seconds == 90
    assert cfg(mode="teacher").tip_seconds == 180
    assert cfg(mode="coach", tip_interval=45).tip_seconds == 45
    with pytest.raises(ValidationError, match="mode"):
        cfg(mode="general")


def test_voice_requires_speech_endpoints():
    with pytest.raises(ValidationError, match="stt"):
        Config.model_validate({"llm": LLM})


def test_api_key_comes_from_env_with_local_fallback(monkeypatch):
    cfg = Config.model_validate({"voice": False, "llm": LLM | {"api_key_env": "ZA_KEY"}})
    monkeypatch.delenv("ZA_KEY", raising=False)
    assert cfg.llm.api_key() == "none"
    monkeypatch.setenv("ZA_KEY", "secret")
    assert cfg.llm.api_key() == "secret"


def test_api_key_from_keychain_wins_over_env(monkeypatch):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="sk-kc\n")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("OPENAI_API_KEY", "env")
    cfg = Config.model_validate({"voice": False, "llm": LLM | {"api_key_keychain": "svc"}})
    assert cfg.llm.api_key() == "sk-kc"
    assert calls == [["security", "find-generic-password", "-s", "svc", "-w"]]


def test_exchange_dir_honours_game_dir_override(tmp_path):
    cfg = Config.model_validate({"voice": False, "game_dir": str(tmp_path), "llm": LLM})
    assert cfg.exchange_dir() == tmp_path / "mods/user/moddata/zeroaid"


def test_game_config_file_per_platform():
    from zeroaid.config import game_config_file

    mac = HOME / "Library/Application Support/0ad/config/user.cfg"
    assert game_config_file("darwin", {}, HOME) == mac
    assert game_config_file("linux", {}, HOME) == HOME / ".config/0ad/config/user.cfg"
    assert game_config_file("win32", {"APPDATA": "/ad"}, HOME) == Path("/ad/0ad/config/user.cfg")


def test_user_cfg_follows_game_dir_override_only_on_macos(tmp_path, monkeypatch):
    import zeroaid.config

    cfg = Config.model_validate({"voice": False, "game_dir": str(tmp_path), "llm": LLM})
    monkeypatch.setattr(zeroaid.config.sys, "platform", "darwin")
    assert cfg.user_cfg() == tmp_path / "config/user.cfg"
    # Linux and Windows keep user.cfg in the config folder, not next to the game data.
    monkeypatch.setattr(zeroaid.config.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert cfg.user_cfg() == tmp_path / "xdg/0ad/config/user.cfg"


def test_speech_voice_male_female_or_provider_name():
    from zeroaid.config import Speech

    ds = {"base_url": "x", "api": "deepseek"}
    assert Speech(**ds, voice="male").voice_id() == "tide"
    assert Speech(**ds).voice_id() == "stella"  # default female
    assert Speech(base_url="x", model="m", voice="male").voice_id() == "onyx"
    assert Speech(base_url="x", model="m", voice="bm_george").voice_id() == "bm_george"


def test_shortcuts_default_to_the_games_keys_and_follow_user_cfg(tmp_path):
    """The advisor may only name a key the player actually has: a rebind in user.cfg wins."""
    from zeroaid.config import shortcuts

    assert shortcuts(tmp_path / "missing.cfg")["backtowork"] == "Y"
    cfg = tmp_path / "user.cfg"
    cfg.write_text(
        '[hotkey.session]\nbacktowork = "B"     ; rebound\nstop = "X"\n'
        '[hotkey.selection]\nidleworker = "N"\n',
        encoding="utf-8",
    )
    keys = shortcuts(cfg)
    assert keys["backtowork"] == "B"
    assert keys["stop"] == "X"
    assert keys["idleworker"] == "N"
    assert keys["idlewarrior"] == "/", "an untouched key keeps the game's default"


def test_shortcuts_take_the_first_key_of_a_multi_binding(tmp_path):
    """The game writes a multi-binding as `"a", "b"`: the first key is the one to name, and the
    game's internal key names must come out as the glyphs the player sees."""
    from zeroaid.config import shortcuts

    cfg = tmp_path / "user.cfg"
    cfg.write_text(
        'hotkey.selection.idleworker = "Period", "NumDecimal"\n'
        'hotkey.selection.idlewarrior = "NumDivide"\n',
        encoding="utf-8",
    )
    keys = shortcuts(cfg)
    assert keys["idleworker"] == "."
    assert keys["idlewarrior"] == "Keypad /"


def test_an_unbound_key_is_dropped_rather_than_left_at_its_default(tmp_path):
    """`= ""` means the player unbound it: naming the default would name a dead key."""
    from zeroaid.config import shortcuts

    cfg = tmp_path / "user.cfg"
    cfg.write_text('hotkey.session.backtowork = ""\n', encoding="utf-8")
    assert "backtowork" not in shortcuts(cfg)
    assert shortcuts(cfg)["stop"] == "H", "the other keys keep their defaults"
