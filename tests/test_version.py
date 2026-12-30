import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_mod_version_matches_the_package_version():
    package = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    mod = json.loads((ROOT / "src/zeroaid/mod/zeroaid/mod.json").read_text())["version"]
    assert mod == package
