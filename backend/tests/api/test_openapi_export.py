"""The frontend's types are generated from the stored description of the API."""

from pathlib import Path

import pytest

from scripts import export_openapi


def test_the_stored_description_is_up_to_date() -> None:
    stored = export_openapi.TARGET.read_text(encoding="utf-8")
    assert stored == export_openapi.describe(), "run scripts.export_openapi, then npm run api:types"


def test_the_script_writes_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "openapi.json"
    monkeypatch.setattr(export_openapi, "TARGET", target)
    export_openapi.main()
    assert target.read_text(encoding="utf-8") == export_openapi.describe()
