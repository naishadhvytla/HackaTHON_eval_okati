"""Uploading, opening and deleting files through the API (FR-05, SEC-03, SEC-04, SEC-07, TC-04)."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.domain.refusals import RefusedError
from app.intake.limits import MAX_FILE_BYTES
from app.intake.storage import LocalStorage, StorageError
from tests.support.api import application, client
from tests.support.files import markdown_upload
from tests.support.people import Person, person, published, submitted, team
from tests.support.worker import change, events, rows

pytestmark = pytest.mark.integration


@pytest.fixture
async def api(app_engine: AsyncEngine, tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    async with client(application(engine=app_engine, root=tmp_path)) as session:
        yield session


@pytest.fixture
async def organizer(engine: AsyncEngine, api: httpx.AsyncClient) -> Person:
    return await person(engine, api, "Olga Organizer", "ORGANIZER")


@pytest.fixture
async def asha(engine: AsyncEngine, api: httpx.AsyncClient) -> Person:
    return await person(engine, api, "Asha Rao")


@pytest.fixture
async def ours(organizer: Person) -> str:
    return await published(organizer)


@pytest.fixture
async def path(asha: Person, ours: str) -> str:
    """The address of the files of Asha's draft submission."""
    return f"/submissions/{(await team(asha, ours))['submission_id']}/files"


def _stored(folder: Path) -> list[Path]:
    return [found for found in folder.rglob("*") if found.is_file()]


async def _recorded(engine: AsyncEngine) -> int:
    return len(await rows(engine, "SELECT id FROM submission_files"))


async def test_files_are_stored_privately_and_opened_with_a_short_link(
    engine: AsyncEngine, api: httpx.AsyncClient, asha: Person, path: str, tmp_path: Path
) -> None:
    upload = markdown_upload("My <notes>.md")
    content = upload["file"][1]
    file = await asha.call("POST", path, files=upload, status=201)
    assert (file["name"], file["kind"], file["size"]) == ("My notes.md", "MARKDOWN", len(content))
    (row,) = await rows(engine, "SELECT * FROM submission_files")
    assert (tmp_path / row["storage_path"]).read_bytes() == content
    assert "notes" not in row["storage_path"]
    assert row["size_bytes"] == len(content)

    link = await asha.call("GET", f"{path}/{file['id']}/link")
    assert link["expires_in"] == 300
    opened = await api.get(link["url"])  # without signing in: the link is the permission
    assert opened.content == content
    assert opened.headers["content-disposition"].startswith("attachment")


async def test_only_those_who_may_see_the_project_get_a_link(  # noqa: PLR0917
    engine: AsyncEngine,
    api: httpx.AsyncClient,
    asha: Person,
    organizer: Person,
    ours: str,
    path: str,
) -> None:
    file = await asha.call("POST", path, files=markdown_upload("a.md"), status=201)
    await organizer.call("GET", f"{path}/{file['id']}/link")
    ben = await person(engine, api, "Ben Li")
    other = f"/submissions/{(await team(ben, ours, 'Beta'))['submission_id']}/files"
    for folder in (path, other):
        await ben.refused("GET", f"{folder}/{file['id']}/link", status=403)
        await ben.refused("DELETE", f"{folder}/{file['id']}", status=403)
    await organizer.refused("DELETE", f"{path}/{file['id']}", status=403)
    for someone in (ben, organizer):
        await someone.refused("POST", path, files=markdown_upload("b.md"), status=403)
    assert await _recorded(engine) == 1


async def test_a_file_is_reached_only_through_its_own_project(
    engine: AsyncEngine, organizer: Person, asha: Person, path: str
) -> None:
    """Otherwise the open draft of one hackathon would open the submitted project of another."""
    file = await asha.call("POST", path, files=markdown_upload("a.md"), status=201)
    elsewhere = (await team(asha, await published(organizer)))["submission_id"]
    other = f"/submissions/{elsewhere}/files/{file['id']}"
    await asha.refused("GET", f"{other}/link", status=403)
    await asha.refused("DELETE", other, status=403)
    assert await _recorded(engine) == 1


async def test_deleting_a_file_deletes_it_from_the_storage(
    asha: Person, path: str, tmp_path: Path
) -> None:
    file = await asha.call("POST", path, files=markdown_upload("a.md"), status=201)
    assert len(_stored(tmp_path)) == 1
    await asha.call("DELETE", f"{path}/{file['id']}", status=204)
    assert _stored(tmp_path) == []
    assert (await asha.call("GET", path.removesuffix("/files")))["files"] == []
    await asha.refused("DELETE", f"{path}/{file['id']}", status=403)


async def test_a_submission_has_at_most_five_different_files(
    asha: Person, path: str, tmp_path: Path
) -> None:
    for number in range(5):
        upload = markdown_upload(f"{number}.md", f"Part {number}")
        await asha.call("POST", path, files=upload, status=201)
        if number == 0:
            assert "already there" in await asha.refused("POST", path, files=upload)
    sixth = markdown_upload("6.md", "Part 6")
    assert "at most 5 files" in await asha.refused("POST", path, files=sixth, status=422)
    assert len(_stored(tmp_path)) == 5


@pytest.mark.parametrize(
    ("name", "content", "status"),
    [
        ("tool.exe", b"MZ", 422),
        ("report.pdf", b"MZ not a PDF", 422),
        ("empty.md", b"", 422),
        ("large.md", b"a" * (MAX_FILE_BYTES + 1), 413),
        ("huge.md", b"a" * (MAX_FILE_BYTES + 200_000), 413),
    ],
)
async def test_tc04_wrong_files_are_refused(  # noqa: PLR0917
    asha: Person, path: str, tmp_path: Path, name: str, content: bytes, status: int
) -> None:
    await asha.refused("POST", path, files={"file": (name, content)}, status=status)
    assert (await asha.call("GET", path.removesuffix("/files")))["files"] == []
    assert _stored(tmp_path) == []


async def test_a_file_of_the_full_size_is_accepted(asha: Person, path: str) -> None:
    upload = {"file": ("full.md", b"a" * MAX_FILE_BYTES)}
    assert (await asha.call("POST", path, files=upload, status=201))["size"] == MAX_FILE_BYTES


@pytest.mark.parametrize(
    "options", [{"data": {"file": "text"}}, {"files": {"other": ("a.md", b"a")}}, {}]
)
async def test_an_upload_without_a_file_is_refused(
    asha: Person, path: str, options: dict[str, Any]
) -> None:
    assert "file" in await asha.refused("POST", path, status=422, **options)


async def test_a_broken_form_is_refused(asha: Person, path: str) -> None:
    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    await asha.refused("POST", path, status=400, content=b"no form", extra_headers=headers)


async def test_nothing_is_read_from_someone_who_is_not_signed_in(
    api: httpx.AsyncClient, path: str
) -> None:
    """Otherwise anyone could fill the disk with uploads."""
    read = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal read
        for _ in range(100):
            read += 1
            yield b"x" * 50_000

    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    response = await api.post(path, content=body(), headers=headers)
    assert (response.status_code, read) == (401, 0)


async def test_a_file_that_is_not_recorded_is_not_kept(
    engine: AsyncEngine, asha: Person, path: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The team submits while the file is on its way to the storage."""
    save = LocalStorage.save

    async def meanwhile(self: LocalStorage, target: str, data: bytes) -> None:
        await save(self, target, data)
        await change(
            engine,
            "UPDATE submissions SET title = 't', abstract = 'a', alignment = 'b', "
            "technologies = 'c', state = 'SUBMITTED', submitted_at = now(), consent_at = now()",
        )

    monkeypatch.setattr(LocalStorage, "save", meanwhile)
    reason = await asha.refused("POST", path, files=markdown_upload("a.md"))
    assert "already been submitted" in reason
    assert _stored(tmp_path) == []
    assert await _recorded(engine) == 0


async def test_if_the_storage_fails_nothing_changes(
    engine: AsyncEngine, asha: Person, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = await asha.call("POST", path, files=markdown_upload("a.md"), status=201)

    async def broken(*_: object) -> None:
        raise StorageError

    monkeypatch.setattr(LocalStorage, "save", broken)
    monkeypatch.setattr(LocalStorage, "delete", broken)
    upload = markdown_upload("b.md", "Another text")
    await asha.refused("POST", path, files=upload, status=503)
    await asha.refused("DELETE", f"{path}/{file['id']}", status=503)
    assert await _recorded(engine) == 1


async def test_uploads_are_limited(asha: Person, path: str) -> None:
    """Thirty in ten minutes, whether they are accepted or not (SEC-07)."""
    wrong = {"file": ("a.exe", b"MZ")}
    for _ in range(30):
        await asha.refused("POST", path, files=wrong, status=422)
    await asha.refused("POST", path, files=markdown_upload("a.md"), status=429)


async def test_a_team_does_not_see_the_work_of_another(
    engine: AsyncEngine, api: httpx.AsyncClient, asha: Person, ours: str
) -> None:
    theirs = await submitted(await person(engine, api, "Ben Li"), ours, "Beta")
    await asha.refused("GET", f"/submissions/{theirs}", status=403)


async def test_a_failed_clean_up_does_not_hide_the_reason(
    asha: Person, path: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The log names the place, because nothing else knows about this file any more."""

    async def refused(*_: object, **__: object) -> None:
        msg = "The deadline has passed."
        raise RefusedError(msg)

    async def broken(*_: object) -> None:
        raise StorageError

    monkeypatch.setattr("app.db.submissions.add_file", refused)
    monkeypatch.setattr(LocalStorage, "delete", broken)
    reason = await asha.refused("POST", path, files=markdown_upload("a.md"))
    assert reason == "The deadline has passed."
    (warning,) = [record.message for record in caplog.records if "left behind" in record.message]
    assert path.split("/")[2] in warning


async def test_only_a_few_files_are_in_memory_at_once(
    engine: AsyncEngine,
    app_engine: AsyncEngine,
    ours: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Many teams upload in the last minute before the deadline."""
    monkeypatch.setattr("app.api.services.UPLOADS_AT_ONCE", 2)
    now, most = 0, 0
    save = LocalStorage.save

    async def counted(self: LocalStorage, target: str, data: bytes) -> None:
        nonlocal now, most
        now += 1
        most = max(most, now)
        await asyncio.sleep(0.05)
        await save(self, target, data)
        now -= 1

    monkeypatch.setattr(LocalStorage, "save", counted)
    async with client(application(engine=app_engine, root=tmp_path)) as api:
        people = [await person(engine, api, f"Student {letter}") for letter in "ABCDE"]
        folders = [
            f"/submissions/{(await team(one, ours, one.name))['submission_id']}/files"
            for one in people
        ]
        answers = await asyncio.gather(
            *(
                one.send("POST", folder, files=markdown_upload("a.md"))
                for one, folder in zip(people, folders, strict=True)
            )
        )
    assert [answer.status_code for answer in answers] == [201] * 5
    assert most == 2


async def test_an_upload_that_never_ends_is_stopped(
    asha: Person, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.submissions.UPLOAD_SECONDS", 0.2)

    async def body() -> AsyncIterator[bytes]:
        yield b"--b\r\n"
        await asyncio.sleep(5)
        yield b"--b--\r\n"

    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    answer = await asha.send("POST", path, content=body(), extra_headers=headers)
    assert (answer.status_code, "too long" in answer.text) == (400, True)


async def test_the_log_tells_about_files_without_their_names(
    engine: AsyncEngine, asha: Person, path: str
) -> None:
    file = await asha.call("POST", path, files=markdown_upload("asha-rao.md"), status=201)
    await asha.call("DELETE", f"{path}/{file['id']}", status=204)
    stored = [event for event in await events(engine) if event["entity_type"] == "submission"]
    assert [event["action"] for event in stored] == ["file.added", "file.deleted"]
    assert stored[0]["details"].keys() == {"kind", "size", "sha256"}
    assert "asha" not in str(stored)
