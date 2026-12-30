import importlib.metadata
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from snapshots import snap

from zeroaid import cli, service
from zeroaid.cli import install_mod, main
from zeroaid.config import Config
from zeroaid.review import Review


def test_install_mod_copies_packaged_mod(tmp_path):
    target = install_mod(tmp_path)
    assert target == tmp_path / "mods/zeroaid"
    meta = json.loads((target / "mod.json").read_text())
    assert meta["name"] == "zeroaid"
    # A GUI-only mod: without this the engine treats it as gameplay and blocks multiplayer joins.
    assert meta["ignoreInCompatibilityChecks"] is True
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
    monkeypatch.setattr(Config, "user_cfg", lambda self: tmp_path / "config/user.cfg")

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
    r = Runner(cfg, advisor=object(), bridge=Bridge(tmp_path / "x"), reviews_dir=tmp_path / "r")
    start = time.monotonic()
    r.loop(idle_exit=0.3)
    assert time.monotonic() - start < 2


def test_a_bad_snapshot_does_not_end_the_loop(tmp_path):
    import time
    from collections import deque
    from types import SimpleNamespace

    from zeroaid.bridge import Bridge
    from zeroaid.cli import Runner
    from zeroaid.config import load

    cfg = load(write_config(tmp_path))
    bridge = Bridge(tmp_path / "x")
    (tmp_path / "x/state.json").write_text('{"v": 4, "seq": 1, "match": 1}')  # no "time"
    r = Runner(
        cfg, advisor=SimpleNamespace(recent=deque()), bridge=bridge, reviews_dir=tmp_path / "r"
    )
    start = time.monotonic()
    r.loop(idle_exit=0.3)
    assert time.monotonic() - start < 2


def test_say_posts_one_sentence_per_chat_line(tmp_path):
    from collections import deque
    from types import SimpleNamespace

    from zeroaid.bridge import Bridge
    from zeroaid.cli import Runner
    from zeroaid.config import load

    bridge = Bridge(tmp_path / "x")
    (tmp_path / "x/state.json").write_text('{"v": 4, "seq": 1, "match": 1, "time": 0}')
    bridge.poll()
    r = Runner(
        load(write_config(tmp_path)),
        advisor=SimpleNamespace(recent=deque()),
        bridge=bridge,
        reviews_dir=tmp_path / "r",
    )
    r.say("tip", "Build a Market now. It costs 1.25x more later! Go.")
    lines = json.loads((tmp_path / "x/advice.json").read_text())["lines"]
    assert [(line["kind"], line["text"]) for line in lines] == [
        ("tip", "Build a Market now.\nIt costs 1.25x more later!\nGo.")
    ]


def test_check_reports_the_game_config_entry(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    from zeroaid.config import Config, Endpoint

    reply = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="OK"))])
    monkeypatch.setattr(
        Endpoint,
        "client",
        lambda self, timeout: SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: reply))
        ),
    )
    user_cfg = tmp_path / "config/user.cfg"
    monkeypatch.setattr(Config, "user_cfg", lambda self: user_cfg)
    (tmp_path / "mods/zeroaid").mkdir(parents=True)
    (tmp_path / "mods/zeroaid/mod.json").write_text("{}")
    cfg = write_config(tmp_path)

    assert main(["--config", str(cfg), "check"]) == 1
    assert "FAIL  zeroaid enabled in the game's config" in capsys.readouterr().out

    user_cfg.parent.mkdir(parents=True)
    user_cfg.write_text('mod.enabledmods = "mod public zeroaid"\n')
    monkeypatch.delenv(
        "OPENAI_API_KEY", raising=False
    )  # base_url "x" is not https: no key, no FAIL
    assert main(["--config", str(cfg), "check"]) == 0
    assert "PASS  zeroaid enabled in the game's config" in capsys.readouterr().out

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert main(["--config", str(cfg), "check"]) == 1
    assert "FAIL  LLM API key: withheld from x: use https" in capsys.readouterr().out


def test_check_reports_a_failing_keychain_and_an_unknown_key(tmp_path, monkeypatch, capsys):
    cfg = write_config(tmp_path)
    cfg.write_text(cfg.read_text() + 'api_key_keychain = "zz-missing"\n')  # lands under [llm]

    def missing(cmd, **kw):
        raise subprocess.CalledProcessError(44, cmd)

    monkeypatch.setattr(subprocess, "run", missing)
    assert main(["--config", str(cfg), "check"]) == 1
    assert "FAIL  LLM:" in capsys.readouterr().out

    cfg.write_text(cfg.read_text() + "ask_mode = true\n")  # lands under [llm]
    assert main(["--config", str(cfg), "check"]) == 2
    assert "FAIL  Invalid config" in capsys.readouterr().out


def test_unparsable_config_is_reported_like_an_invalid_one(tmp_path, capsys):
    cfg = tmp_path / "config.toml"
    cfg.write_text("[llm\n")  # not TOML
    assert main(["--config", str(cfg), "check"]) == 2
    assert "FAIL  Invalid config" in capsys.readouterr().out
    cfg.write_bytes(b"\xff[llm]\n")  # not UTF-8
    assert main(["--config", str(cfg), "run"]) == 2
    assert "Invalid config" in capsys.readouterr().out


@pytest.fixture
def lock_in_tmp(tmp_path, monkeypatch):
    """The single-instance lock file lives beside the config: keep it out of the real one."""
    monkeypatch.setattr(service, "config_path", lambda: tmp_path / "config.toml")


def test_run_exits_when_already_running(tmp_path, lock_in_tmp, capsys):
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
    monkeypatch.setattr(service, "uninstall_hub_service", lambda: [])
    monkeypatch.setattr("zeroaid.cli.game_dir", lambda: tmp_path / "game")
    monkeypatch.setattr("zeroaid.cli.game_config_file", lambda: tmp_path / "user.cfg")
    assert main(["--config", str(cfg), "uninstall"]) == 0


def test_review_command_prints_the_last_review(tmp_path, monkeypatch, capsys):
    from zeroaid import cli

    monkeypatch.setattr(cli, "config_path", lambda: tmp_path / "config.toml")
    assert main(["review"]) == 0
    assert "No finished match yet" in capsys.readouterr().out
    (tmp_path / "reviews").mkdir()
    (tmp_path / "reviews/1.md").write_text("# Match 1 — 20:00\n")
    assert main(["review"]) == 0
    assert capsys.readouterr().out == "# Match 1 — 20:00\n"
    assert main(["--config", str(tmp_path / "config.toml"), "review"]) == 0  # --config is honoured
    assert capsys.readouterr().out == "# Match 1 — 20:00\n"


def stub_runner(loop, seen):
    """A Runner whose loop is `loop(runner)`; `seen` records how its pool was shut down."""

    class Stub:
        def __init__(self, cfg, reviews_dir=None):
            self.review = Review(reviews_dir)
            self.pool = SimpleNamespace(shutdown=lambda **kw: seen.update(shutdown=kw))

        def finish_review(self):
            self.review.finish()

        def loop(self, idle_exit=None):
            loop(self)

    return Stub


def test_run_writes_the_review_when_interrupted(tmp_path, monkeypatch, lock_in_tmp):
    def interrupted(runner):
        runner.review.add(snap(0))
        raise KeyboardInterrupt  # Ctrl-C during a match

    monkeypatch.setattr(cli, "Runner", stub_runner(interrupted, {}))
    assert main(["--config", str(write_config(tmp_path)), "run"]) == 0
    assert (tmp_path / "reviews/1.md").is_file()


class FakeProc:
    """Stands in for the Streamlit process: running until waited on."""

    started: list = []

    def __init__(self, cmd, cwd=None, env=None):
        self.cmd, self.cwd, self.env, self.code = cmd, cwd, env, None
        FakeProc.started.append(self)

    def poll(self):
        return self.code

    def wait(self):
        self.code = 0
        return 0

    def terminate(self):
        self.code = -15


def fake_hub(monkeypatch):
    FakeProc.started = []
    opened = []
    monkeypatch.setattr(cli.subprocess, "Popen", FakeProc)
    # Nothing listens until the fake Streamlit has been started.
    monkeypatch.setattr(service, "hub_alive", lambda port, timeout=0.3: bool(FakeProc.started))
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    return opened


def test_hub_starts_streamlit_and_opens_the_browser(tmp_path, monkeypatch, capsys):
    opened = fake_hub(monkeypatch)
    config = tmp_path / "config.toml"  # the hub needs no config file to exist
    assert main(["--config", str(config), "hub"]) == 0
    (proc,) = FakeProc.started
    app = proc.cmd[proc.cmd.index("run") + 1]
    assert proc.cmd == [
        cli.sys.executable,
        *("-m", "streamlit", "run", app),
        *("--server.address", "127.0.0.1", "--server.port", "8521"),
        *("--server.headless", "true", "--browser.gatherUsageStats", "false"),
        *("--server.allowedHosts", "127.0.0.1", "--server.allowedHosts", "localhost"),
        *("--client.toolbarMode", "minimal"),
    ]
    assert Path(app).parts[-3:] == ("zeroaid", "hub", "app.py")
    assert proc.cwd == Path(app).parent  # not the shell's cwd, whose .streamlit/ would apply
    assert proc.env["ZEROAID_CONFIG"] == str(config)
    assert opened == ["http://127.0.0.1:8521"]
    assert "http://127.0.0.1:8521" in capsys.readouterr().out


def test_hub_passes_a_relative_config_path_as_absolute(tmp_path, monkeypatch):
    fake_hub(monkeypatch)
    monkeypatch.chdir(tmp_path)
    assert main(["--config", "c.toml", "hub", "--headless"]) == 0
    assert FakeProc.started[0].env["ZEROAID_CONFIG"] == str(tmp_path / "c.toml")


def test_hub_headless_keeps_the_browser_closed(tmp_path, monkeypatch):
    opened = fake_hub(monkeypatch)
    assert main(["--config", str(tmp_path / "c.toml"), "hub", "--headless", "--port", "9000"]) == 0
    assert "9000" in FakeProc.started[0].cmd
    assert opened == []


def test_hub_reuses_a_hub_that_already_listens(tmp_path, monkeypatch, capsys):
    opened = fake_hub(monkeypatch)
    monkeypatch.setattr(service, "hub_alive", lambda port, timeout=0.3: True)
    monkeypatch.setattr(cli, "config_path", lambda: tmp_path / "c.toml")
    assert main(["hub"]) == 0
    assert FakeProc.started == [] and opened == ["http://127.0.0.1:8521"]
    assert "already running" in capsys.readouterr().out


def test_hub_for_another_config_does_not_open_the_running_one(tmp_path, monkeypatch, capsys):
    opened = fake_hub(monkeypatch)
    monkeypatch.setattr(service, "hub_alive", lambda port, timeout=0.3: True)
    assert main(["--config", str(tmp_path / "other.toml"), "hub"]) == 1
    assert FakeProc.started == [] and opened == []
    assert "--port" in capsys.readouterr().out


def test_hub_without_streamlit_names_the_extra(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "find_spec", lambda name: None)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("must not start"))
    for args in (["hub"], ["hub", "--install"]):
        assert main(["--config", str(tmp_path / "config.toml"), *args]) == 1
        assert 'uv tool install "zeroaid[hub]"' in capsys.readouterr().out


def test_hub_stops_streamlit_on_ctrl_c(tmp_path, monkeypatch):
    fake_hub(monkeypatch)

    def interrupted(self):
        raise KeyboardInterrupt

    monkeypatch.setattr(FakeProc, "wait", interrupted)
    assert main(["--config", str(tmp_path / "c.toml"), "hub"]) == 0
    assert FakeProc.started[0].code == -15


def test_hub_install_registers_the_service(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(service, "persistent_exe", lambda: Path("/x/zeroaid"))
    monkeypatch.setattr(
        service,
        "install_hub_service",
        lambda exe, port: calls.append((exe, port)) or (tmp_path, True),
    )
    assert main(["hub", "--install", "--port", "9000"]) == 0
    assert calls == [(Path("/x/zeroaid"), 9000)]
    assert "http://127.0.0.1:9000" in capsys.readouterr().out


def test_hub_install_needs_a_persistent_exe(monkeypatch, capsys):
    monkeypatch.setattr(service, "persistent_exe", lambda: None)
    assert main(["hub", "--install"]) == 1
    assert "uv tool install" in capsys.readouterr().out


def test_hub_uninstall_removes_the_service(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(service, "uninstall_hub_service", lambda: [tmp_path / "hub.plist"])
    assert main(["hub", "--uninstall"]) == 0
    assert "Removed" in capsys.readouterr().out


def test_uninstall_removes_the_hub_service_too(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(service, "game_running", lambda: False)
    monkeypatch.setattr(service, "uninstall_service", lambda: [tmp_path / "advisor"])
    monkeypatch.setattr(service, "uninstall_hub_service", lambda: [tmp_path / "hub"])
    monkeypatch.setattr("zeroaid.cli.game_dir", lambda: tmp_path / "game")
    monkeypatch.setattr("zeroaid.cli.game_config_file", lambda: tmp_path / "user.cfg")
    assert main(["--config", str(tmp_path / "none.toml"), "uninstall"]) == 0
    out = capsys.readouterr().out
    assert f"Removed {tmp_path / 'advisor'}" in out and f"Removed {tmp_path / 'hub'}" in out


def test_status_shows_the_hub(tmp_path, monkeypatch, capsys):
    reachable = []
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(service.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setattr(service, "hub_alive", lambda port, timeout=0.3: bool(reachable))
    monkeypatch.setattr(service, "acquire_lock", lambda: None)
    monkeypatch.setattr(service, "log_file", lambda: None)
    assert main(["status"]) == 0
    assert "Hub: not registered, not reachable at http://127.0.0.1:8521" in capsys.readouterr().out
    unit = service.hub_service_file()
    unit.parent.mkdir(parents=True)
    unit.touch()
    reachable.append(True)
    assert main(["status"]) == 0
    assert "Hub: registered, reachable at http://127.0.0.1:8521" in capsys.readouterr().out


def test_run_frees_the_lock_and_does_not_wait_for_workers(tmp_path, monkeypatch):
    """A call still in flight after the idle exit has nobody to tell: waiting for it would hold
    the lock, and the next match's advisor would meet "already running"."""
    seen = {}
    monkeypatch.setattr(cli, "Runner", stub_runner(lambda runner: None, seen))
    lock = SimpleNamespace(close=lambda: seen.update(lock="closed"))
    monkeypatch.setattr(service, "acquire_lock", lambda: lock)
    assert main(["--config", str(write_config(tmp_path)), "run", "--exit-when-idle"]) == 0
    assert seen == {"lock": "closed", "shutdown": {"wait": False, "cancel_futures": True}}


def test_commands_that_need_a_config_say_where_it_should_be(tmp_path, capsys):
    missing = str(tmp_path / "none.toml")
    for command in ("run", "check", "install"):
        assert main(["--config", missing, command]) == 2
        out = capsys.readouterr().out
        assert "No config file" in out or "Create the config file" in out


def test_install_without_a_persistent_exe_or_a_loaded_service_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(service, "game_running", lambda: False)
    monkeypatch.setattr(service, "persistent_exe", lambda: None)
    assert main(["--config", str(write_config(tmp_path)), "install"]) == 1
    assert "uv tool install zeroaid" in capsys.readouterr().out
    monkeypatch.setattr(service, "persistent_exe", lambda: Path("/x/zeroaid"))
    monkeypatch.setattr(service, "install_service", lambda exe, watch: (tmp_path / "svc", False))
    assert main(["--config", str(write_config(tmp_path)), "install"]) == 1
    assert "written but not loaded" in capsys.readouterr().out


def test_review_command_reports_an_unreadable_review(tmp_path, capsys):
    (tmp_path / "reviews/1.md").mkdir(parents=True)  # a directory where the file should be
    assert main(["--config", str(tmp_path / "config.toml"), "review"]) == 1
    assert "Could not read" in capsys.readouterr().out


def test_check_names_an_unreadable_game_config(tmp_path):
    ok, detail = cli._enabled(tmp_path)  # a directory is not a file
    assert not ok and str(tmp_path) in detail


def test_ctrl_c_ends_a_command_quietly(monkeypatch):
    def interrupted(port):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "status", interrupted)
    assert main(["status"]) == 0


def test_a_hub_that_never_listens_is_reported_and_stopped(tmp_path, monkeypatch, capsys):
    fake_hub(monkeypatch)
    monkeypatch.setattr(cli, "wait_for_port", lambda port, proc: False)
    main(["--config", str(tmp_path / "c.toml"), "hub"])
    assert "The hub did not start" in capsys.readouterr().out
    assert FakeProc.started[0].code is not None


def test_wait_for_port_gives_up_when_the_process_exits():
    proc = FakeProc([])
    proc.code = 1  # Streamlit died on start
    assert not cli.wait_for_port(8521, proc)


def test_install_mod_drops_files_a_later_version_removed(tmp_path):
    from zeroaid.cli import install_mod

    stale = tmp_path / "mods/zeroaid/gone.js"
    stale.parent.mkdir(parents=True)
    stale.write_text("old")
    install_mod(tmp_path)
    assert not stale.exists() and (tmp_path / "mods/zeroaid/mod.json").exists()


def test_install_mod_copies_over_a_folder_it_cannot_remove(tmp_path):
    from zeroaid.cli import install_mod

    real = tmp_path / "checkout"
    real.mkdir()
    (tmp_path / "mods").mkdir()
    (tmp_path / "mods/zeroaid").symlink_to(real)  # rmtree refuses a symlink
    install_mod(tmp_path)
    assert (real / "mod.json").is_file()


def test_uninstall_with_a_broken_config_still_finds_a_custom_game_dir(tmp_path, monkeypatch):
    cfg = tmp_path / "config.toml"
    custom = tmp_path / "custom"
    cfg.write_text(f'voice = true\ngame_dir = "{custom}"\n')  # invalid: no [llm]
    (custom / "mods/zeroaid").mkdir(parents=True)
    monkeypatch.setattr(service, "game_running", lambda: False)
    monkeypatch.setattr(service, "uninstall_service", lambda: [])
    monkeypatch.setattr(service, "uninstall_hub_service", lambda: [])
    monkeypatch.setattr("zeroaid.cli.game_config_file", lambda: tmp_path / "user.cfg")
    assert main(["--config", str(cfg), "uninstall"]) == 0
    assert not (custom / "mods/zeroaid").exists()


def test_run_reports_a_keychain_failure_instead_of_a_traceback(tmp_path, monkeypatch, capsys):
    import subprocess

    from zeroaid import config
    from zeroaid.config import Config

    class Lock:
        def close(self):
            pass

    monkeypatch.setattr(service, "acquire_lock", lambda: Lock())

    def locked(item):
        raise subprocess.CalledProcessError(44, "security")

    monkeypatch.setattr(config, "_keychain", locked)
    cfg = Config.model_validate(
        {
            "voice": False,
            "game_dir": str(tmp_path),
            "llm": {"base_url": "http://localhost:1/v1", "model": "m", "api_key_keychain": "k"},
        }
    )
    assert cli.run(cfg) == 2
    assert "keychain" in capsys.readouterr().out


def scripted(monkeypatch, answers):
    """Make `init` believe it runs on a terminal and feed it these answers."""
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    answers = list(answers)
    monkeypatch.setattr("builtins.input", lambda prompt: answers.pop(0))
    return answers


def test_init_on_a_terminal_cloud_with_keychain_and_voice(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "platform", "darwin")
    path = tmp_path / "config.toml"
    scripted(
        monkeypatch,
        ["1", "", "gpt-x", "MY_KEY", "zeroaid-openai", "y", "", "whisper", "", "tts", "male"],
    )
    assert main(["--config", str(path), "init"]) == 0
    assert "security add-generic-password -s zeroaid-openai -w" in capsys.readouterr().out
    text = path.read_text()
    assert text.startswith("# zeroAiD") and "# the model name exactly as your provider" in text
    cfg = cli.load(path)
    assert (cfg.llm.base_url, cfg.llm.model) == ("https://api.openai.com/v1", "gpt-x")
    assert (cfg.stt.model, cfg.tts.model, cfg.tts.voice) == ("whisper", "tts", "male")
    for ep in (cfg.llm, cfg.stt, cfg.tts):
        assert (ep.api_key_env, ep.api_key_keychain) == ("MY_KEY", "zeroaid-openai")


def test_init_on_a_terminal_local_without_voice(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "platform", "linux")  # no keychain question
    path = tmp_path / "config.toml"
    left = scripted(monkeypatch, ["2", "", "", "", "n"])
    assert main(["--config", str(path), "init"]) == 0
    assert left == [] and "<angle brackets>" in capsys.readouterr().out  # the model was skipped
    text = path.read_text()
    cfg = cli.load(path)
    assert not cfg.voice and cfg.stt is None and "\n[stt]\n" not in text
    assert (cfg.llm.base_url, cfg.llm.api_key_env) == ("http://localhost:8080/v1", "OPENAI_API_KEY")
    assert "voice = false  # false:" in text


def test_init_defaults_writes_the_template_without_asking(tmp_path, monkeypatch):
    scripted(monkeypatch, [])  # any question would fail on pop()
    path = tmp_path / "config.toml"
    assert main(["--config", str(path), "init", "--defaults"]) == 0
    assert path.read_text() == cli.TEMPLATE.read_text(encoding="utf-8")


def test_init_writes_a_valid_commented_config_once(tmp_path, capsys):
    path = tmp_path / "deeper" / "config.toml"
    assert main(["--config", str(path), "init"]) == 0
    assert "Wrote" in capsys.readouterr().out and path.read_text().startswith("# zeroAiD")
    cfg = cli.load(path)  # the template is a valid config, placeholders and all
    assert cfg.voice and cfg.stt is not None and cfg.tts is not None
    path.write_text("mine")
    assert main(["--config", str(path), "init"]) == 1
    assert path.read_text() == "mine" and "already" in capsys.readouterr().out


def test_version_flag_prints_only_the_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == importlib.metadata.version("zeroaid")
