import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from zeroaid.config import Config, Endpoint, config_path, exchange_dir, game_dir, load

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


def test_api_key_goes_only_to_https_or_loopback(monkeypatch, caplog):
    monkeypatch.setenv("OPENAI_API_KEY", "secret")

    def key(url):
        return Config.model_validate({"voice": False, "llm": LLM | {"base_url": url}}).llm.api_key()

    assert key("https://api.example.com/v1") == "secret"
    assert key("http://localhost:8080/v1") == key("http://127.0.0.1:8080/v1") == "secret"
    assert key("http://[::1]:8080/v1") == "secret"
    assert key("http://api.example.com/v1") == key("http://10.0.0.5:8080/v1") == "none"
    assert "neither https nor loopback" in caplog.text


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


def test_an_unknown_key_is_an_error_not_a_no_op():
    with pytest.raises(ValidationError, match="ask_mode"):
        Config.model_validate({"voice": False, "llm": LLM, "ask_mode": True})
    with pytest.raises(ValidationError, match="mode"):  # a top-level key under [llm]
        Config.model_validate({"voice": False, "llm": LLM | {"mode": "coach"}})
    with pytest.raises(ValidationError, match="idle_mn"):
        Config.model_validate({"voice": False, "llm": LLM, "alerts": {"idle_mn": 1}})


def test_the_keychain_is_read_once_per_item_with_a_timeout(monkeypatch):
    calls = []

    def run(cmd, **kw):
        calls.append(kw["timeout"])
        return subprocess.CompletedProcess(cmd, 0, stdout="sk\n")

    monkeypatch.setattr(subprocess, "run", run)
    cfg = Config.model_validate({"voice": False, "llm": LLM | {"api_key_keychain": "once"}})
    assert [cfg.llm.api_key(), cfg.llm.api_key()] == ["sk", "sk"]
    assert len(calls) == 1 and calls[0] > 0


def test_exchange_dir_honours_game_dir_override(tmp_path):
    cfg = Config.model_validate({"voice": False, "game_dir": str(tmp_path), "llm": LLM})
    assert exchange_dir(cfg.game()) == tmp_path / "mods/user/moddata/zeroaid"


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
    assert Speech(**ds, voice="male").voice_id("female") == "stella"  # a name of its own


def test_game_dir_expands_the_home_tilde():
    cfg = Config.model_validate({"voice": False, "game_dir": "~/games/0ad", "llm": LLM})
    assert cfg.game_dir == Path.home() / "games/0ad"


def test_an_empty_game_dir_is_none_not_the_current_directory():
    assert Config.model_validate({"voice": False, "game_dir": "", "llm": LLM}).game_dir is None


def test_max_tokens_must_be_positive():
    with pytest.raises(ValidationError):
        Endpoint(base_url="x", model="m", max_tokens=0)
