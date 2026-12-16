"""Reading a submission's files and repository before its package is built (FR-05, FR-06, BD-15)."""

import asyncio
import hashlib
from dataclasses import dataclass, field, replace

import httpx
import pytest

from app.guard.redaction import Identity
from app.intake import gather as module
from app.intake.extract import Block, Extraction, Unreadable, UnreadableFileError
from app.intake.gather import (
    NotReadyError,
    Sources,
    StoredFile,
    gather,
    may_be_our_fault,
)
from app.intake.storage import StorageError
from app.intake.validate import FileKind
from app.package.builder import ProjectForm, ReadFile, Repository
from tests.support.builders import sample_rubric

TEXT = Block("p1", "page 1", "text", "Queues")


def stored(name: str, data: bytes) -> StoredFile:
    return StoredFile(path=name, kind=FileKind.PDF, sha256=hashlib.sha256(data).hexdigest())


SOURCES = Sources(
    problem_statement="p",
    rubric=sample_rubric(),
    form=ProjectForm("t", "a", "l", "x"),
    files=(stored("one", b"1"), stored("two", b"2")),
    github_url=None,
    identity=Identity(),
)


@dataclass
class Storage:
    files: dict[str, bytes] = field(default_factory=lambda: {"one": b"1", "two": b"2"})
    error: Exception | None = None
    read_paths: list[str] = field(default_factory=list)

    async def read(self, path: str) -> bytes | None:
        self.read_paths.append(path)
        if self.error is not None:
            raise self.error
        return self.files.get(path)


@pytest.fixture(autouse=True)
def fake_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real reader starts a process. Here the content decides what it finds."""

    def extract(kind: FileKind, data: bytes) -> Extraction:
        assert kind is FileKind.PDF
        if data == b"bad":
            raise UnreadableFileError(Unreadable.ENCRYPTED)
        if data == b"swapped":
            raise AssertionError
        if data in (b"slow", b"killed"):
            slow = data == b"slow"
            raise UnreadableFileError(Unreadable.TIMED_OUT if slow else Unreadable.READER_FAILED)
        if data == b"pictures":
            return Extraction((TEXT,), pages=3, pages_without_text=2)
        return Extraction((replace(TEXT, text=data.decode()),), pages=1)

    monkeypatch.setattr(module, "extract_safely", extract)


def repository(monkeypatch: pytest.MonkeyPatch, found: Repository) -> None:
    async def read(*_: object) -> Repository:
        return found

    monkeypatch.setattr(module, "read_repository", read)


async def read(
    sources: Sources, storage: Storage, *, last_try: bool = False
) -> tuple[ReadFile, ...]:
    return (await _gather(sources, storage, last_try=last_try))[0]


async def _gather(
    sources: Sources, storage: Storage, *, last_try: bool = False
) -> tuple[tuple[ReadFile, ...], Repository | None]:
    async with httpx.AsyncClient() as client:
        inputs = await gather(
            sources, storage=storage, github=client, max_chars=1000, last_try=last_try
        )
    assert (inputs.rubric, inputs.form, inputs.max_chars) == (sources.rubric, sources.form, 1000)
    return inputs.files, inputs.repository


async def test_files_are_read_in_upload_order() -> None:
    files = await read(SOURCES, Storage())
    assert [file.blocks[0].text for file in files] == ["1", "2"]
    assert [file.problem for file in files] == [None, None]


async def test_why_a_file_cannot_be_read_is_kept() -> None:
    sources = replace(SOURCES, files=(stored("one", b"bad"), stored("two", b"pictures")))
    files = await read(sources, Storage({"one": b"bad", "two": b"pictures"}))
    assert files[0] == ReadFile(problem=Unreadable.ENCRYPTED)
    assert files[1].mostly_images


async def test_a_file_that_is_not_the_one_uploaded_is_never_read() -> None:
    """The hash was stored at upload (NFR-12). A bad copy can also be our storage's fault."""
    storage = Storage({"one": b"swapped", "two": b"2"})
    with pytest.raises(NotReadyError, match="FILE_CHANGED"):
        await read(SOURCES, storage)
    files = await read(SOURCES, storage, last_try=True)
    assert files[0] == ReadFile(problem=Unreadable.CHANGED)
    assert files[1].problem is None


async def test_a_missing_file_is_looked_for_again_before_it_counts_as_missing() -> None:
    storage = Storage({"two": b"2"})
    with pytest.raises(NotReadyError, match="FILE_MISSING"):
        await read(SOURCES, storage)
    files = await read(SOURCES, storage, last_try=True)
    assert files[0] == ReadFile(problem=Unreadable.MISSING)


@pytest.mark.parametrize(
    ("data", "problem"), [(b"slow", "TIMED_OUT"), (b"killed", "READER_FAILED")]
)
async def test_a_reader_that_failed_is_tried_again(data: bytes, problem: str) -> None:
    """This computer may have been too busy, which must not count against the team."""
    sources = replace(SOURCES, files=(stored("one", data),))
    storage = Storage({"one": data})
    with pytest.raises(NotReadyError, match=problem):
        await read(sources, storage)
    files = await read(sources, storage, last_try=True)
    assert files == (ReadFile(problem=Unreadable(problem)),)


@pytest.mark.parametrize(
    ("file", "repository", "ours"),
    [
        (None, None, False),
        (Unreadable.CORRUPT, "NOT_FOUND", False),
        (Unreadable.MISSING, None, True),
        (Unreadable.CHANGED, None, True),
        (Unreadable.TIMED_OUT, None, True),
        (Unreadable.READER_FAILED, None, True),
        (Unreadable.CORRUPT, "RATE_LIMITED", True),
        (None, "UNAVAILABLE", True),
    ],
)
async def test_which_gaps_may_be_our_own_fault(
    file: Unreadable | None, repository: str | None, ours: bool
) -> None:
    async with httpx.AsyncClient() as client:
        inputs = await gather(
            replace(SOURCES, files=()), storage=Storage(), github=client, max_chars=1, last_try=True
        )
    inputs = replace(
        inputs, files=(ReadFile(problem=file),), repository=Repository(problem=repository)
    )
    assert may_be_our_fault(inputs) is ours


@pytest.mark.parametrize("last_try", [False, True])
async def test_files_are_never_called_missing_because_the_storage_is_down(last_try: bool) -> None:
    storage = Storage(error=StorageError("secret path"))
    with pytest.raises(NotReadyError, match="STORAGE_UNAVAILABLE") as caught:
        await read(SOURCES, storage, last_try=last_try)
    assert "secret" not in str(caught.value)


async def test_a_storage_that_never_answers_is_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
    class Silent(Storage):
        async def read(self, path: str) -> bytes | None:
            await asyncio.Event().wait()
            raise AssertionError

    monkeypatch.setattr(module, "STORAGE_SECONDS", 0.01)
    async with asyncio.timeout(2):
        with pytest.raises(NotReadyError, match="STORAGE_UNAVAILABLE"):
            await read(SOURCES, Silent())


# ---------------------------------------------------------------- the repository
WITH_REPOSITORY = replace(SOURCES, github_url="https://github.com/asha-codes/queue")


async def test_a_submission_without_a_repository_has_none() -> None:
    assert (await _gather(SOURCES, Storage()))[1] is None


@pytest.mark.parametrize("problem", [None, "NOT_FOUND", "TOO_LARGE", "EMPTY"])
async def test_what_the_repository_holds_is_used_at_once(
    monkeypatch: pytest.MonkeyPatch, problem: str | None
) -> None:
    found = Repository(readme="# Queue", problem=problem)
    repository(monkeypatch, found)
    assert (await _gather(WITH_REPOSITORY, Storage()))[1] == found


@pytest.mark.parametrize("problem", ["RATE_LIMITED", "UNAVAILABLE", "TOKEN_REFUSED"])
async def test_a_github_problem_that_may_pass_is_not_held_against_the_team(
    monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    repository(monkeypatch, Repository(problem=problem))
    storage = Storage()
    with pytest.raises(NotReadyError, match=problem):
        await _gather(WITH_REPOSITORY, storage)
    assert storage.read_paths == []  # the slow part is not done for nothing
    found = (await _gather(WITH_REPOSITORY, storage, last_try=True))[1]
    assert found == Repository(problem=problem)


async def test_an_address_that_is_no_repository_counts_as_not_found() -> None:
    sources = replace(SOURCES, github_url="https://github.com/only-an-account")
    assert (await _gather(sources, Storage()))[1] == Repository(problem="NOT_FOUND")


def test_sources_never_show_who_the_team_is() -> None:
    sources = replace(
        SOURCES, identity=Identity(people=("Ravi Nair",)), github_url="https://x/ravi"
    )
    assert "ravi" not in repr(sources).casefold()
