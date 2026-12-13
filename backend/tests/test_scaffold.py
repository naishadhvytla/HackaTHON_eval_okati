"""Phase 0 placeholder: the package imports and its version matches pyproject.toml."""

import tomllib
from pathlib import Path

import app

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def test_package_version_matches_pyproject() -> None:
    with PYPROJECT.open("rb") as fh:
        project = tomllib.load(fh)["project"]
    assert app.__version__ == project["version"]
