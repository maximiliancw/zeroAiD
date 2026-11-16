import json
from pathlib import Path

from zeroaid import service
from zeroaid.cli import install_mod, main


def test_install_mod_copies_packaged_mod(tmp_path):
    target = install_mod(tmp_path)
    assert target == tmp_path / "mods/zeroaid"
    assert json.loads((target / "mod.json").read_text())["name"] == "zeroaid"
    assert (target / "gui/session/zeroaid.js").is_file()


def test_install_mod_cli_uses_config_game_dir(tmp_path, capsys):
    cfg = tmp_path / "config.toml"
    cfg.write_text(f'voice = false\ngame_dir = "{tmp_path}"\n[llm]\nbase_url = "x"\nmodel = "m"\n')
    assert main(["--config", str(cfg), "install-mod"]) == 0
    assert (tmp_path / "mods/zeroaid/mod.json").is_file()
    assert "Mod Selection" in capsys.readouterr().out


def write_config(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text(f'voice = false\ngame_dir = "{tmp_path}"\n[llm]\nbase_url = "x"\nmodel = "m"\n')
    return cfg


def test_install_refuses_while_game_runs(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(service, "game_running", lambda: True)
    assert main(["--config", str(write_config(tmp_path)), "install"]) == 1
    assert "Close 0 A.D." in capsys.readouterr().out


def test_install_sets_up_mod_config_and_service(tmp_path, monkeypatch):
    registered = []
    monkeypatch.setattr(service, "game_running", lambda: False)
    monkeypatch.setattr(service, "persistent_exe", lambda: Path("/x/zeroaid"))

    def fake_install(exe, watch):
        registered.append((exe, watch))
        return tmp_path / "svc", True

    monkeypatch.setattr(service, "install_service", fake_install)
    assert main(["--config", str(write_config(tmp_path)), "install"]) == 0
    assert (tmp_path / "mods/zeroaid/mod.json").is_file()
    assert "zeroaid" in (tmp_path / "config/user.cfg").read_text()
    watch = tmp_path / "mods/user/moddata/zeroaid/state.json"
    assert registered == [(Path("/x/zeroaid"), watch)]
    assert watch.parent.is_dir()


def test_loop_returns_when_idle(tmp_path):
    import time

    from zeroaid.bridge import Bridge
    from zeroaid.cli import Runner
    from zeroaid.config import load

    cfg = load(write_config(tmp_path))
    r = Runner(cfg, advisor=object(), bridge=Bridge(tmp_path / "x"))
    start = time.monotonic()
    r.loop(idle_exit=0.3)
    assert time.monotonic() - start < 2


def test_run_exits_when_already_running(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(service, "LOCK_PORT", 47898)
    held = service.acquire_lock()
    try:
        assert main(["--config", str(write_config(tmp_path)), "run"]) == 1
        assert "already running" in capsys.readouterr().out
    finally:
        held.close()


def test_uninstall_works_with_a_broken_config(tmp_path, monkeypatch):
    cfg = tmp_path / "config.toml"
    cfg.write_text("voice = true\n")  # invalid: no [llm]
    monkeypatch.setattr(service, "game_running", lambda: False)
    monkeypatch.setattr(service, "uninstall_service", lambda: [])
    monkeypatch.setattr("zeroaid.cli.game_dir", lambda: tmp_path / "game")
    monkeypatch.setattr("zeroaid.cli.game_config_file", lambda: tmp_path / "user.cfg")
    assert main(["--config", str(cfg), "uninstall"]) == 0
