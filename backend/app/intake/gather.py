"""Reading a submission's files and repository, before its package is built (FR-05, FR-06, BD-15).

Two kinds of problems are kept apart:
- The evidence itself is bad: a damaged file, a private repository. It is recorded, and a judge
  decides (DEC-79).
- It may be our own fault: the storage or GitHub does not work, or the reader was too slow or was
  stopped. ``NotReadyError`` then tells the worker to try later, because a package is frozen only
  once and must not hold an outage against a team (DEC-89).

On the last try such a problem is recorded after all. A storage that is down is never recorded as
missing files: the job then ends without a score.
"""

import asyncio
import hashlib
from dataclasses import dataclass, field
from typing import Final

import httpx

from app.evaluation.prompts import PROMPT_VERSION
from app.guard.redaction import Identity
from app.intake.extract import Unreadable, UnreadableFileError
from app.intake.github import InvalidRepositoryUrlError, parse_repository_url, read_repository
from app.intake.sandbox import extract_safely
from app.intake.storage import FileStorage, StorageError
from app.intake.validate import FileKind
from app.package.builder import PackageInputs, ProjectForm, ReadFile, Repository
from app.verification.models import Rubric

STORAGE_SECONDS: Final = 30.0  # for one file
_MAY_PASS: Final = frozenset({"RATE_LIMITED", "UNAVAILABLE", "TOKEN_REFUSED"})
_MAYBE_OURS: Final = frozenset(
    {Unreadable.MISSING, Unreadable.CHANGED, Unreadable.TIMED_OUT, Unreadable.READER_FAILED}
)


class NotReadyError(Exception):
    """Trying again later can help. The message is a code that is safe to store."""


@dataclass(frozen=True, slots=True)
class StoredFile:
    path: str
    kind: FileKind
    sha256: str


@dataclass(frozen=True, slots=True)
class Sources:
    """What the database knows about a submission. Its ``repr`` does not show who the team is."""

    problem_statement: str
    rubric: Rubric
    form: ProjectForm = field(repr=False)
    files: tuple[StoredFile, ...]
    github_url: str | None = field(repr=False)
    identity: Identity = field(repr=False)


def may_be_our_fault(inputs: PackageInputs) -> bool:
    """Whether anything is missing that the team may well have handed in."""
    repository = inputs.repository
    return any(file.problem in _MAYBE_OURS for file in inputs.files) or (
        repository is not None and repository.problem in _MAY_PASS
    )


async def _read_file(file: StoredFile, storage: FileStorage, *, last_try: bool) -> ReadFile:
    try:
        async with asyncio.timeout(STORAGE_SECONDS):
            data = await storage.read(file.path)
    except (StorageError, TimeoutError):
        msg = "STORAGE_UNAVAILABLE"
        raise NotReadyError(msg) from None
    if data is None:
        problem = Unreadable.MISSING
    elif hashlib.sha256(data).hexdigest() != file.sha256:
        problem = Unreadable.CHANGED
    else:
        try:
            extraction = await asyncio.to_thread(extract_safely, file.kind, data)
        except UnreadableFileError as exc:
            problem = exc.code
        else:
            return ReadFile(blocks=extraction.blocks, mostly_images=extraction.mostly_images)
    if problem in _MAYBE_OURS and not last_try:
        msg = f"FILE_{problem.value}"
        raise NotReadyError(msg)
    return ReadFile(problem=problem)


async def _read_repository(
    url: str | None, github: httpx.AsyncClient, *, last_try: bool
) -> Repository | None:
    if url is None:
        return None
    try:
        ref = parse_repository_url(url)
    except InvalidRepositoryUrlError:
        return Repository(problem="NOT_FOUND")
    repository = await read_repository(github, ref)
    if repository.problem in _MAY_PASS and not last_try:
        raise NotReadyError(repository.problem)
    return repository


async def gather(
    sources: Sources,
    *,
    storage: FileStorage,
    github: httpx.AsyncClient,
    max_chars: int,
    last_try: bool,
) -> PackageInputs:
    """Read everything, one file at a time. GitHub comes first: waiting for it costs no work."""
    repository = await _read_repository(sources.github_url, github, last_try=last_try)
    files = [await _read_file(file, storage, last_try=last_try) for file in sources.files]
    return PackageInputs(
        problem_statement=sources.problem_statement,
        rubric=sources.rubric,
        prompt_version=PROMPT_VERSION,
        form=sources.form,
        files=tuple(files),
        repository=repository,
        identity=sources.identity,
        max_chars=max_chars,
    )
