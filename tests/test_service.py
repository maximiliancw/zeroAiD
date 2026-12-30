import plistlib
from pathlib import Path

from zeroaid import service
from zeroaid.service import (
    acquire_lock,
    enable_mod,
    hub_service_files,
    service_files,
    update_user_cfg,
)

HOME = Path("/home/u")
EXE = Path("/home/u/.local/bin/zeroaid")
KILL_PREFIX = ["taskkill", "/F", "/T", "/IM", "zeroaid.exe"]
WATCH = HOME / "0ad/mods/user/moddata/zeroaid/state.json"


def test_enable_mod_appends_to_existing_list():
    text = 'x = "1"\nmod.enabledmods = "mod public community-mod"\ny = "2"\n'
    assert (
        enable_mod(text)
        == 'x = "1"\nmod.enabledmods = "mod public community-mod zeroaid"\ny = "2"\n'
    )


def test_enable_mod_is_idempotent_and_reversible():
    text = 'mod.enabledmods = "mod public zeroaid community-mod"\n'
    assert enable_mod(text) == 'mod.enabledmods = "mod public community-mod zeroaid"\n'
    assert enable_mod(text, on=False) == 'mod.enabledmods = "mod public community-mod"\n'


def test_enable_mod_adds_missing_line_and_leaves_it_missing_on_removal():
    assert enable_mod('x = "1"') == 'x = "1"\nmod.enabledmods = "mod public zeroaid"\n'
    assert enable_mod("") == 'mod.enabledmods = "mod public zeroaid"\n'
    assert enable_mod('x = "1"\n', on=False) == 'x = "1"\n'


def test_enable_mod_drops_the_talk_key_leaked_by_old_versions():
    leaked = 'hotkey.zeroaid.talk = "Quote"\nmod.enabledmods = "mod public zeroaid"\n'
    assert enable_mod(leaked) == 'mod.enabledmods = "mod public zeroaid"\n'
    assert enable_mod(leaked, on=False) == 'mod.enabledmods = "mod public"\n'
    chosen = 'hotkey.zeroaid.talk = "F9"\nmod.enabledmods = "mod public zeroaid"\n'
    assert enable_mod(chosen) == chosen, "a key the player chose stays"


def test_update_user_cfg_backs_up_once(tmp_path):
    cfg = tmp_path / "user.cfg"
    cfg.write_text('mod.enabledmods = "mod public"\n')
    update_user_cfg(cfg, on=True)
    update_user_cfg(cfg, on=False)
    assert (tmp_path / "user.cfg.zeroaid-backup").read_text() == 'mod.enabledmods = "mod public"\n'
    assert cfg.read_text() == 'mod.enabledmods = "mod public"\n'


def test_macos_agent_starts_on_state_writes_only():
    (path, content), (launcher, script) = service_files(EXE, WATCH, "darwin", {}, HOME)
    assert path == HOME / "Library/LaunchAgents/io.github.maximiliancw.zeroaid.plist"
    # macOS names background items after the program file, so the launcher is called zeroAiD.
    assert launcher == HOME / "Library/Application Support/zeroaid/zeroAiD"
    assert script.startswith("#!/bin/sh\n") and f'exec {EXE} "$@"' in script
    plist = plistlib.loads(content.encode())
    assert plist["ProgramArguments"] == [str(launcher), "run", "--exit-when-idle"]
    assert plist["WatchPaths"] == [str(WATCH)]
    assert "RunAtLoad" not in plist and "KeepAlive" not in plist


def test_linux_path_unit_activates_the_service():
    (path_unit, path_text), (service_unit, service_text) = service_files(
        EXE, WATCH, "linux", {}, HOME
    )
    assert path_unit == HOME / ".config/systemd/user/zeroaid.path"
    assert f"PathModified={WATCH}" in path_text
    assert service_unit == HOME / ".config/systemd/user/zeroaid.service"
    assert f'ExecStart="{EXE}" run --exit-when-idle' in service_text


def test_windows_starts_at_login_and_idles():
    [(path, content)] = service_files(EXE, WATCH, "win32", {"APPDATA": "/ad"}, HOME)
    assert path == Path("/ad/Microsoft/Windows/Start Menu/Programs/Startup/zeroAiD.cmd")
    assert f'"{EXE}" run' in content and "--exit-when-idle" not in content
    assert content.startswith("@echo off\r\nchcp 65001 >nul\r\n")  # UTF-8 paths under cmd.exe


def test_lock_is_exclusive_until_released(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "config_path", lambda: tmp_path / "config.toml")
    first = acquire_lock()
    assert first is not None
    assert acquire_lock() is None
    first.close()
    again = acquire_lock()
    assert again is not None, "closing the file releases the lock"
    again.close()


def test_windows_stop_spares_this_process_and_its_parent(monkeypatch):
    monkeypatch.setattr(service.os, "getpid", lambda: 111)
    monkeypatch.setattr(service.os, "getppid", lambda: 222)
    argv = service.kill_advisor()
    assert argv[:5] == KILL_PREFIX
    assert argv[5:] == ["/FI", "PID ne 111", "/FI", "PID ne 222"]


def test_ephemeral_uvx_is_not_persistent(monkeypatch):
    monkeypatch.setattr(
        service.shutil, "which", lambda name: "/u/.cache/uv/archive-v0/x/bin/zeroaid"
    )
    assert service.persistent_exe() is None
    monkeypatch.setattr(service.shutil, "which", lambda name: str(EXE))
    assert service.persistent_exe() == EXE


def test_update_user_cfg_never_truncates_on_write_failure(tmp_path, monkeypatch):
    cfg = tmp_path / "user.cfg"
    cfg.write_text('mod.enabledmods = "mod public"\n')
    (tmp_path / "user.cfg.zeroaid-backup").write_text("old")

    def full_disk(self, *args, **kwargs):
        self.open("w").close()  # truncated, then the write fails
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", full_disk)
    try:
        update_user_cfg(cfg, on=True)
    except OSError:
        pass
    assert cfg.read_text() == 'mod.enabledmods = "mod public"\n'


def record_uninstall(monkeypatch, platform):
    calls = []
    monkeypatch.setattr(service.sys, "platform", platform)
    monkeypatch.setattr(service.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    service.uninstall_service()
    return calls


def test_linux_uninstall_reloads_systemd_after_removing_units(monkeypatch):
    assert record_uninstall(monkeypatch, "linux")[-1] == ["systemctl", "--user", "daemon-reload"]


def test_windows_uninstall_stops_the_running_advisor(monkeypatch):
    kills = [c for c in record_uninstall(monkeypatch, "win32") if c[0] == "taskkill"]
    assert kills[0][:5] == KILL_PREFIX


def test_exe_inside_uv_cache_is_not_persistent(monkeypatch, tmp_path):
    exe = tmp_path / "cache/some-env/bin/zeroaid"
    monkeypatch.setattr(service.shutil, "which", lambda name: str(exe))
    monkeypatch.setattr(service, "uv_cache_dir", lambda: tmp_path / "cache")
    assert service.persistent_exe() is None
    monkeypatch.setattr(service, "uv_cache_dir", lambda: tmp_path / "elsewhere")
    assert service.persistent_exe() == exe


def test_macos_hub_agent_runs_at_login_and_stays_up():
    (path, content), (launcher, script) = hub_service_files(EXE, 9000, "darwin", {}, HOME)
    assert path == HOME / "Library/LaunchAgents/io.github.maximiliancw.zeroaid.hub.plist"
    assert launcher == service_files(EXE, WATCH, "darwin", {}, HOME)[1][0]  # shared launcher
    assert f'exec {EXE} "$@"' in script
    plist = plistlib.loads(content.encode())
    assert plist["Label"] == "io.github.maximiliancw.zeroaid.hub"
    assert plist["ProgramArguments"] == [str(launcher), "hub", "--headless", "--port", "9000"]
    assert plist["RunAtLoad"] is True and plist["KeepAlive"] == {"SuccessfulExit": False}
    assert plist["StandardOutPath"] == str(HOME / "Library/Logs/zeroaid-hub.log")


def test_linux_hub_unit_restarts_on_failure():
    [(path, text)] = hub_service_files(EXE, 9000, "linux", {}, HOME)
    assert path == HOME / ".config/systemd/user/zeroaid-hub.service"
    assert f'ExecStart="{EXE}" hub --headless --port 9000' in text
    assert "Restart=on-failure" in text and "WantedBy=default.target" in text


def test_windows_hub_starts_at_login_in_a_minimised_window():
    [(path, content)] = hub_service_files(EXE, 9000, "win32", {"APPDATA": "/ad"}, HOME)
    assert path == Path("/ad/Microsoft/Windows/Start Menu/Programs/Startup/zeroAiD Hub.cmd")
    assert f'start "zeroaid hub" /min "{EXE}" hub --headless --port 9000' in content
    assert "chcp 65001 >nul\r\n" in content


def test_install_hub_service_writes_and_enables_the_unit(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(service.sys, "platform", "linux")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(
        service.subprocess,
        "run",
        lambda cmd, **kw: calls.append(cmd) or type("R", (), {"returncode": 0}),
    )
    file, loaded = service.install_hub_service(EXE, 9000)
    assert loaded and file == tmp_path / "cfg/systemd/user/zeroaid-hub.service"
    assert "hub --headless --port 9000" in file.read_text()
    assert calls[-1] == ["systemctl", "--user", "enable", "--now", "zeroaid-hub.service"]
    assert ["systemctl", "--user", "stop", "zeroaid-hub.service"] in calls


def test_uninstall_hub_service_removes_only_its_own_file(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(service.sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(service.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    plist, launcher = (p for p, _ in hub_service_files(EXE, 9000, "darwin", {}, tmp_path))
    for f in (plist, launcher):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.touch()
    assert service.uninstall_hub_service() == [plist]
    assert not plist.exists() and launcher.exists()  # the advisor still needs the launcher
    assert calls[0][:2] == ["launchctl", "bootout"] and calls[0][-1] == str(plist)


def test_windows_hub_uninstall_spares_the_advisor(monkeypatch):
    calls = record_uninstall(monkeypatch, "win32")
    assert any(c[:5] == KILL_PREFIX for c in calls)
    monkeypatch.setattr(service.sys, "platform", "win32")
    hub_calls = []
    monkeypatch.setattr(service.subprocess, "run", lambda cmd, **kw: hub_calls.append(cmd))
    service.uninstall_hub_service()
    assert hub_calls == [["taskkill", "/F", "/T", "/FI", "WINDOWTITLE eq zeroaid hub*"]]


def test_hub_alive_needs_streamlits_health_answer_not_just_a_listener(monkeypatch):
    import http.client

    answer = {}

    class Conn:
        def __init__(self, host, port, timeout):
            assert host == "127.0.0.1"  # connected to directly: an HTTP_PROXY is never asked

        def request(self, method, path):
            assert (method, path) == ("GET", "/_stcore/health")
            if "fail" in answer:
                raise answer["fail"]

        def getresponse(self):
            if "garbage" in answer:
                raise http.client.BadStatusLine("SSH-2.0-OpenSSH")  # not HTTP at all
            return type(
                "Reply",
                (),
                {"status": answer.get("status", 200), "read": lambda s, n: answer["body"]},
            )()

        def close(self):
            pass

    monkeypatch.setattr(service.http.client, "HTTPConnection", Conn)
    answer["body"] = b"ok"
    assert service.hub_alive(8521)
    answer["status"] = 404
    assert not service.hub_alive(8521)
    answer.pop("status")
    answer["body"] = b"<html>some other server</html>"
    assert not service.hub_alive(8521)
    answer["garbage"] = True
    assert not service.hub_alive(8521)
    answer["fail"] = ConnectionRefusedError()
    assert not service.hub_alive(8521)


def test_rotate_moves_only_a_log_past_the_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "LOG_CAP", 10)
    service.rotate(tmp_path / "missing.log")  # nothing to do, no error
    small = tmp_path / "small.log"
    small.write_text("x")
    service.rotate(small)
    assert small.exists()
    big = tmp_path / "big.log"
    big.write_text("x" * 11)
    service.rotate(big)
    assert not big.exists() and (tmp_path / "big.log.1").read_text() == "x" * 11


def test_update_user_cfg_writes_through_a_symlink(tmp_path):
    target = tmp_path / "real.cfg"
    target.write_text('x = "1"\n')
    link = tmp_path / "user.cfg"
    link.symlink_to(target)
    update_user_cfg(link, on=True)
    assert link.is_symlink()
    assert "zeroaid" in target.read_text()


def test_launcher_and_units_quote_odd_install_paths():
    exe = Path("/Users/Ann O'Neil/my tools/50%/$bin/zeroaid")
    (_, _), (_, script) = service_files(exe, WATCH, "darwin", {}, HOME)
    assert "exec '/Users/Ann O'\"'\"'Neil/my tools/50%/$bin/zeroaid' \"$@\"" in script
    (_, _), (_, unit) = service_files(exe, WATCH, "linux", {}, HOME)
    assert 'ExecStart="/Users/Ann O\'Neil/my tools/50%%/$$bin/zeroaid" run' in unit
    ((_, hub_unit),) = hub_service_files(exe, 8501, "linux", {}, HOME)
    assert 'ExecStart="/Users/Ann O\'Neil/my tools/50%%/$$bin/zeroaid" hub' in hub_unit
