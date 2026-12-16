"""Reading and writing uploaded files in a private folder (SEC-04, FR-05)."""

from pathlib import Path

import pytest

from app.config import ConfigurationError
from app.intake.storage import LocalStorage, StorageError, open_storage

PATH = "submissions/0f8fad5b-d9cb-469f-a165-70867728950e/7c9e6679-7425-40de-944b-e07fc1f90ae7"


async def test_a_saved_file_comes_back_unchanged(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    await storage.save(PATH, b"\x00data")
    assert await storage.read(PATH) == b"\x00data"


async def test_a_file_that_does_not_exist_is_none(tmp_path: Path) -> None:
    assert await LocalStorage(tmp_path).read(PATH) is None


async def test_a_missing_folder_is_a_problem_not_a_missing_file(tmp_path: Path) -> None:
    """Otherwise one wrong setting would make every submission look empty."""
    with pytest.raises(StorageError):
        await LocalStorage(tmp_path / "nowhere").read(PATH)


async def test_a_file_that_cannot_be_read_is_a_problem(tmp_path: Path) -> None:
    (tmp_path / PATH).mkdir(parents=True)
    with pytest.raises(StorageError):
        await LocalStorage(tmp_path).read(PATH)


@pytest.mark.parametrize(
    "path",
    [
        "../secret",
        "/etc/passwd",
        "C:/secret",
        "\\\\secret",
        "..\\\\secret",
        "nul",
        f"{PATH}/../../../secret",
        f"{PATH}:stream",
        f"{PATH}\\n",
        PATH.upper(),
        "",
    ],
)
async def test_a_path_cannot_leave_the_folder(tmp_path: Path, path: str) -> None:
    root = tmp_path / "storage"
    root.mkdir()
    (tmp_path / "secret").write_bytes(b"secret")
    storage = LocalStorage(root)
    with pytest.raises(ValueError, match="storage path"):
        await storage.read(path)
    with pytest.raises(ValueError, match="storage path"):
        await storage.save(path, b"x")


def test_the_folder_must_be_configured(tmp_path: Path) -> None:
    assert open_storage(tmp_path) == LocalStorage(tmp_path)
    for wrong in (None, tmp_path / "nowhere"):
        with pytest.raises(ConfigurationError, match="STORAGE_DIR"):
            open_storage(wrong)
