"""The frontend's types are generated from the stored description of the API."""

import json
from pathlib import Path

import pytest

from scripts import export_openapi


def test_the_stored_description_is_up_to_date() -> None:
    stored = export_openapi.TARGET.read_text(encoding="utf-8")
    assert stored == export_openapi.describe(), "run scripts.export_openapi, then npm run api:types"


def test_the_api_reference_for_people_is_up_to_date() -> None:
    stored = export_openapi.REFERENCE.read_text(encoding="utf-8")
    assert stored == export_openapi.reference(), "run scripts.export_openapi"


def test_the_reference_names_every_operation_once() -> None:
    paths = json.loads(export_openapi.describe())["paths"]
    text = export_openapi.reference()
    for path, operations in paths.items():
        for method in operations:
            assert text.count(f"| `{method.upper()}` | `{path}` |") == 1, (method, path)


def test_the_script_writes_both(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_openapi, "TARGET", tmp_path / "openapi.json")
    monkeypatch.setattr(export_openapi, "REFERENCE", tmp_path / "API.md")
    export_openapi.main()
    assert (tmp_path / "openapi.json").read_text(encoding="utf-8") == export_openapi.describe()
    assert (tmp_path / "API.md").read_text(encoding="utf-8") == export_openapi.reference()
