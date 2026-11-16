import plistlib
from pathlib import Path

from zeroaid import service
from zeroaid.service import acquire_lock, enable_mod, service_files, update_user_cfg

HOME = Path("/home/u")
EXE = Path("/home/u/.local/bin/zeroaid")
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
    assert script.startswith("#!/bin/sh\n") and f'exec "{EXE}" "$@"' in script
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


def test_lock_is_exclusive(monkeypatch):
    monkeypatch.setattr(service, "LOCK_PORT", 47899)
    first = acquire_lock()
    assert first is not None
    assert acquire_lock() is None
    first.close()
    again = acquire_lock()
    assert again is not None
    again.close()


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
    assert ["taskkill", "/F", "/T", "/IM", "zeroaid.exe"] in record_uninstall(monkeypatch, "win32")


def test_exe_inside_uv_cache_is_not_persistent(monkeypatch, tmp_path):
    exe = tmp_path / "cache/some-env/bin/zeroaid"
    monkeypatch.setattr(service.shutil, "which", lambda name: str(exe))
    monkeypatch.setattr(service, "uv_cache_dir", lambda: tmp_path / "cache")
    assert service.persistent_exe() is None
    monkeypatch.setattr(service, "uv_cache_dir", lambda: tmp_path / "elsewhere")
    assert service.persistent_exe() == exe
