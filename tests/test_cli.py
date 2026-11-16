import json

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
