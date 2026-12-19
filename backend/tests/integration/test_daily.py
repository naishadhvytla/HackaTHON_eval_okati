"""The daily clean-up: text and files that are due, files that nobody knows, the audit anchor.

SEC-10, BD-08, DEC-74, DEC-86, DEC-103.
"""

import os
import time
import uuid
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from app import config as app_config
from app.db.retention import delete_raw_text
from app.intake.storage import LocalStorage, StorageError, StoredFile
from scripts import daily as daily_script
from scripts.daily import MAX_ORPHANS, daily
from tests.integration.test_retention import _released
from tests.support.api import settings
from tests.support.database import Seed
from tests.support.worker import append_event, change, events, rows

pytestmark = pytest.mark.integration
DAY = 24 * 3600


def _path(submission: uuid.UUID) -> str:
    return f"submissions/{submission}/{uuid.uuid4()}"


async def _with_file(
    engine: AsyncEngine, storage: LocalStorage, days_ago: str, like: Seed | None = None
) -> tuple[Seed, str]:
    """A released submission with one stored file."""
    seed = await _released(engine, days_ago, like=like)
    path = _path(seed.submission)
    await change(engine, "ALTER TABLE submission_files DISABLE TRIGGER USER")
    await change(
        engine,
        "UPDATE submission_files SET storage_path = :p WHERE submission_id = :s",
        p=path,
        s=seed.submission,
    )
    await change(engine, "ALTER TABLE submission_files ENABLE TRIGGER USER")
    await storage.save(path, b"%PDF")
    return seed, path


def _orphan(storage: LocalStorage, *, age_seconds: float) -> str:
    path = _path(uuid.uuid4())
    target = storage.root / path
    target.parent.mkdir(parents=True)
    target.write_bytes(b"left behind")
    then = time.time() - age_seconds
    os.utime(target, (then, then))
    return path


def _exists(storage: LocalStorage, path: str) -> bool:
    return (storage.root / path).is_file()


async def _text_deleted(engine: AsyncEngine, seed: Seed) -> bool:
    [row] = await rows(
        engine, "SELECT raw_text_deleted_at FROM submissions WHERE id = :s", s=seed.submission
    )
    return row["raw_text_deleted_at"] is not None


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorage:
    (tmp_path / "files").mkdir()
    return LocalStorage(tmp_path / "files")


# ---------------------------------------------------------------- text that is due
async def test_text_that_is_due_goes_with_its_files(
    engine: AsyncEngine, app_engine: AsyncEngine, storage: LocalStorage
) -> None:
    due, due_file = await _with_file(engine, storage, "181 days")
    recent, recent_file = await _with_file(engine, storage, "10 days", like=due)
    code, report = await daily(app_engine, storage, None)
    assert code == 0, report
    assert (_exists(storage, due_file), _exists(storage, recent_file)) == (False, True)
    assert (await _text_deleted(engine, due), await _text_deleted(engine, recent)) == (True, False)
    [event] = await events(engine, "submission.text_deleted")
    assert event["entity_id"] == str(due.submission)
    assert "Text of 1 submission deleted, with 1 file." in report


async def test_if_the_storage_fails_the_text_stays_and_is_tried_again_tomorrow(
    engine: AsyncEngine, app_engine: AsyncEngine, storage: LocalStorage
) -> None:
    due, due_file = await _with_file(engine, storage, "181 days")
    code, report = await daily(app_engine, Broken(storage), None)
    assert code == 3
    assert await _text_deleted(engine, due) is False
    assert _exists(storage, due_file)
    assert any("could not be deleted" in line for line in report)
    assert (await daily(app_engine, storage, None))[0] == 0
    assert await _text_deleted(engine, due) is True


# ---------------------------------------------------------------- files that nobody knows
async def test_a_file_that_nobody_knows_goes_after_a_day(
    engine: AsyncEngine, app_engine: AsyncEngine, storage: LocalStorage
) -> None:
    _, known = await _with_file(engine, storage, "10 days")
    old = _orphan(storage, age_seconds=2 * DAY)
    new = _orphan(storage, age_seconds=DAY - 3600)  # its upload may still be on its way
    code, report = await daily(app_engine, storage, None)
    assert code == 0, report
    assert (_exists(storage, known), _exists(storage, old), _exists(storage, new)) == (
        True,
        False,
        True,
    )
    [event] = await events(engine, "storage.orphans_deleted")
    assert event["details"] == {"files": 1}
    assert "1 file that no submission knows was deleted." in report


async def test_a_file_of_unknown_age_is_reported_and_kept(
    app_engine: AsyncEngine, storage: LocalStorage
) -> None:
    old = _orphan(storage, age_seconds=2 * DAY)
    code, report = await daily(app_engine, Ageless(storage), None)
    assert code == 0
    assert _exists(storage, old)
    assert "1 file that no submission knows has no clear age and was kept." in report


async def test_a_storage_that_cannot_be_listed_is_reported(
    app_engine: AsyncEngine, storage: LocalStorage
) -> None:
    code, report = await daily(app_engine, Broken(storage), None)
    assert code == 3
    assert "The stored files could not be listed." in report


# ---------------------------------------------------------------- the audit anchor
async def test_the_anchor_is_kept_and_checked_the_next_day(
    engine: AsyncEngine, app_engine: AsyncEngine, storage: LocalStorage, tmp_path: Path
) -> None:
    anchors = tmp_path / "anchors.txt"
    for n in range(1, 3):
        await append_event(engine, n)
    assert (await daily(app_engine, storage, anchors))[0] == 0
    await append_event(engine, 3)
    assert (await daily(app_engine, storage, anchors))[0] == 0
    first, second = anchors.read_text(encoding="utf-8").splitlines()
    assert first.startswith("2:")
    assert second.startswith("3:")


async def test_a_changed_log_stops_everything_else(
    engine: AsyncEngine, app_engine: AsyncEngine, storage: LocalStorage, tmp_path: Path
) -> None:
    due, _ = await _with_file(engine, storage, "181 days")
    anchors = tmp_path / "anchors.txt"
    anchors.write_text(f"1:{'0' * 64}\n", encoding="utf-8")
    code, report = await daily(app_engine, storage, anchors)
    assert code == 1
    assert report == ["AUDIT CHAIN BROKEN: row 1 does not match the anchor."]
    assert await _text_deleted(engine, due) is False
    assert len(anchors.read_text(encoding="utf-8").splitlines()) == 1


async def test_a_file_of_anchors_that_cannot_be_read_is_a_problem(
    app_engine: AsyncEngine, storage: LocalStorage, tmp_path: Path
) -> None:
    anchors = tmp_path / "anchors.txt"
    anchors.write_text("not an anchor\n", encoding="utf-8")
    code, report = await daily(app_engine, storage, anchors)
    assert code == 1
    assert report == [f"The last line of {anchors} is no anchor."]


async def test_an_empty_log_has_no_anchor_yet(
    app_engine: AsyncEngine, storage: LocalStorage, tmp_path: Path
) -> None:
    anchors = tmp_path / "anchors.txt"
    code, report = await daily(app_engine, storage, anchors)
    assert code == 0
    assert not anchors.exists()
    assert "The audit log is empty." in report


async def test_without_a_file_the_anchor_is_shown(
    engine: AsyncEngine, app_engine: AsyncEngine, storage: LocalStorage
) -> None:
    await append_event(engine, 1)
    code, report = await daily(app_engine, storage, None)
    assert code == 0
    assert any(line.startswith("Keep this anchor outside the database: 1:") for line in report)


async def test_an_anchor_that_cannot_be_written_is_a_problem(
    engine: AsyncEngine, app_engine: AsyncEngine, storage: LocalStorage, tmp_path: Path
) -> None:
    await append_event(engine, 1)
    code, report = await daily(app_engine, storage, tmp_path / "no folder" / "anchors.txt")
    assert code == 3
    assert any(line.startswith("The anchor could not be written") for line in report)


# ---------------------------------------------------------------- storages that misbehave
class Broken:
    """Neither lists nor deletes."""

    def __init__(self, storage: LocalStorage) -> None:
        self.storage = storage

    async def delete(self, paths: Sequence[str]) -> None:
        raise StorageError

    async def stored_files(self) -> list[StoredFile]:
        raise StorageError


class Ageless:
    """Lists files without a time."""

    def __init__(self, storage: LocalStorage) -> None:
        self.storage = storage

    async def delete(self, paths: Sequence[str]) -> None:
        await self.storage.delete(paths)

    async def stored_files(self) -> list[StoredFile]:
        return [replace(one, created_at=None) for one in await self.storage.stored_files()]


async def test_an_empty_file_of_anchors_starts_the_record(
    engine: AsyncEngine, app_engine: AsyncEngine, storage: LocalStorage, tmp_path: Path
) -> None:
    anchors = tmp_path / "anchors.txt"
    anchors.write_text("\n", encoding="utf-8")
    await append_event(engine, 1)
    assert (await daily(app_engine, storage, anchors))[0] == 0
    assert anchors.read_text(encoding="utf-8").splitlines()[-1].startswith("1:")


async def test_files_that_nobody_knows_but_cannot_be_deleted_are_reported(
    engine: AsyncEngine, app_engine: AsyncEngine, storage: LocalStorage
) -> None:
    old = _orphan(storage, age_seconds=2 * DAY)
    code, report = await daily(app_engine, Keeping(storage), None)
    assert code == 3
    assert _exists(storage, old)
    assert "1 file that no submission knows could not be deleted." in report
    assert await events(engine, "storage.orphans_deleted") == []


async def test_the_program_reads_its_settings_and_closes_what_it_opened(
    engine: AsyncEngine, app_engine: AsyncEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = app_engine.url.render_as_string(hide_password=False)
    folder = tmp_path / "files"
    folder.mkdir()
    loaded = settings(database_url=SecretStr(url), storage_dir=folder)
    monkeypatch.setattr(app_config, "load_settings", lambda: loaded)
    await append_event(engine, 1)
    code, report = await daily_script._run(None)
    assert code == 0, report
    assert report[0] == "Audit chain OK."


class Keeping:
    """Lists, but deletes nothing."""

    def __init__(self, storage: LocalStorage) -> None:
        self.storage = storage

    async def delete(self, paths: Sequence[str]) -> None:
        raise StorageError

    async def stored_files(self) -> list[StoredFile]:
        return await self.storage.stored_files()


async def test_when_almost_every_file_looks_unknown_nothing_is_deleted(
    app_engine: AsyncEngine, storage: LocalStorage
) -> None:
    """Most likely the database was read wrongly, and a wrong deletion cannot be undone."""
    many = [_orphan(storage, age_seconds=2 * DAY) for _ in range(MAX_ORPHANS + 1)]
    code, report = await daily(app_engine, storage, None)
    assert code == 3
    assert all(_exists(storage, path) for path in many)
    assert any(
        line.startswith(f"{MAX_ORPHANS + 1} of {MAX_ORPHANS + 1} stored files") for line in report
    )


async def test_a_defect_with_one_submission_stops_neither_the_others_nor_the_anchor(
    engine: AsyncEngine,
    app_engine: AsyncEngine,
    storage: LocalStorage,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, _ = await _with_file(engine, storage, "181 days")
    second, _ = await _with_file(engine, storage, "182 days", like=first)
    real = delete_raw_text

    async def broken_once(connection: Any, submission_id: uuid.UUID, *, now: Any) -> None:
        if submission_id == first.submission:
            msg = "a defect"
            raise RuntimeError(msg)
        await real(connection, submission_id, now=now)

    monkeypatch.setattr(daily_script, "delete_raw_text", broken_once)
    anchors = tmp_path / "anchors.txt"
    code, report = await daily(app_engine, storage, anchors)
    assert code == 3
    assert (await _text_deleted(engine, first), await _text_deleted(engine, second)) == (
        False,
        True,
    )
    assert (
        f"The text of submission {first.submission} could not be deleted: RuntimeError." in report
    )
    assert anchors.exists()


async def test_a_step_that_breaks_is_named_and_the_anchor_is_still_kept(
    engine: AsyncEngine,
    app_engine: AsyncEngine,
    storage: LocalStorage,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(*_: object) -> set[str]:
        msg = "a defect"
        raise RuntimeError(msg)

    monkeypatch.setattr(daily_script, "known_files", broken)
    await append_event(engine, 1)
    anchors = tmp_path / "anchors.txt"
    code, report = await daily(app_engine, storage, anchors)
    assert code == 3
    assert "Looking for files that nobody knows stopped: RuntimeError." in report
    assert anchors.exists()


async def test_the_report_says_how_much_was_looked_at(
    engine: AsyncEngine, app_engine: AsyncEngine, storage: LocalStorage
) -> None:
    await _with_file(engine, storage, "10 days")
    code, report = await daily(app_engine, storage, None)
    assert code == 0
    assert "No text is due." in report
    assert "1 stored file checked, 1 named by a submission." in report
