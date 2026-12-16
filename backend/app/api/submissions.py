"""A team's project and its files (FR-04, FR-05, SEC-03, SEC-04, UC-03)."""

import asyncio
import logging
import unicodedata
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Final, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from pydantic import AfterValidator, AwareDatetime, BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncConnection
from starlette.datastructures import UploadFile

from app.api.errors import ApiError, ErrorCode
from app.api.fields import NONE_IF_EMPTY, Form, Paragraphs
from app.api.ratelimit import LIMITS
from app.api.services import Services, UseServices
from app.auth.signed_in import SignedIn, Student, limited_by_person
from app.db import submissions
from app.db.jobs import database_time
from app.db.person import as_person
from app.domain.states import SubmissionState
from app.intake.github import parse_repository_url
from app.intake.limits import MAX_FILE_BYTES
from app.intake.storage import StorageError
from app.intake.validate import CheckedFile, FileKind, check_upload

_FORM_BYTES: Final = 64 * 1024  # what the form adds around the file
UPLOAD_SECONDS: Final = 300.0  # 10 MB over a slow line

_KNOWN_TO_THE_TEAM: Final = frozenset(
    {SubmissionState.DRAFT, SubmissionState.SUBMITTED, SubmissionState.RELEASED}
)

logger = logging.getLogger("dual_lens.api")
router = APIRouter(
    prefix="/submissions/{submission_id}",
    tags=["submissions"],
    dependencies=[Depends(limited_by_person(LIMITS.project))],
)


def _repository(value: str) -> str:
    parse_repository_url(value)
    return value


def _web_address(value: str) -> str:
    """Judges open this link, so it must lead where it seems to lead."""
    try:
        parts = urlsplit(value)
        is_plain = parts.scheme == "https" and "." in (parts.hostname or "")
    except ValueError:
        is_plain = False
    if not is_plain or "@" in value or any(unicodedata.category(ch)[0] in "CZ" for ch in value):
        msg = "Enter an address like https://example.org/demo."
        raise ValueError(msg)
    return value


Address = Annotated[Paragraphs, Field(max_length=500)]
GithubAddress = Annotated[Address, AfterValidator(_repository)]
WebAddress = Annotated[Address, AfterValidator(_web_address)]


class ProjectDetails(Form):
    """All of it can wait until the project is submitted. Saving replaces everything."""

    title: Annotated[Annotated[Paragraphs, Field(max_length=200)] | None, NONE_IF_EMPTY] = None
    abstract: Annotated[Paragraphs | None, NONE_IF_EMPTY] = None
    alignment: Annotated[Paragraphs | None, NONE_IF_EMPTY] = None
    technologies: Annotated[
        Annotated[Paragraphs, Field(max_length=2_000)] | None, NONE_IF_EMPTY
    ] = None
    github_url: Annotated[GithubAddress | None, NONE_IF_EMPTY] = None
    demo_url: Annotated[WebAddress | None, NONE_IF_EMPTY] = None
    based_on: AwareDatetime | None = Field(
        default=None,
        description="``updated_at`` of the version that was changed. If somebody else in the team "
        "has saved since, this is refused",
    )


class Consent(Form):
    """The team has read how its work is used: two AI services evaluate it, without names."""

    consent: Literal[True]


class FileView(BaseModel):
    id: uuid.UUID
    name: str | None = Field(description="None once the file has been deleted after 180 days")
    kind: FileKind
    size: int
    uploaded_at: AwareDatetime


class SubmissionView(BaseModel):
    id: uuid.UUID
    hackathon_id: uuid.UUID
    team_id: uuid.UUID
    state: SubmissionState = Field(
        description="A team sees UNDER_EVALUATION until the release: the other states would tell "
        "whether the evaluators agreed"
    )
    submitted_at: AwareDatetime | None
    updated_at: AwareDatetime
    title: str | None
    abstract: str | None
    alignment: str | None
    technologies: str | None
    github_url: str | None
    demo_url: str | None
    files: list[FileView]


class FileLink(BaseModel):
    url: str
    expires_in: int


def _file(row: Any) -> FileView:
    return FileView(
        id=row.id,
        name=row.original_name,
        kind=row.kind,
        size=row.size_bytes,
        uploaded_at=row.uploaded_at,
    )


async def _view(
    connection: AsyncConnection, submission_id: uuid.UUID, viewer_id: uuid.UUID
) -> SubmissionView:
    row = await submissions.find_submission(connection, submission_id)
    names = SubmissionView.model_fields.keys() - {"files", "state"}
    state = SubmissionState(row.state)
    if state not in _KNOWN_TO_THE_TEAM and await submissions.is_member(
        connection, row.team_id, viewer_id
    ):
        state = SubmissionState.UNDER_EVALUATION
    return SubmissionView(
        state=state,
        **{name: getattr(row, name) for name in names},
        files=[_file(file) for file in await submissions.list_files(connection, submission_id)],
    )


@router.get("")
async def show(
    submission_id: uuid.UUID, account: SignedIn, services: UseServices
) -> SubmissionView:
    """For the team, the organizer, and judges who have to review it."""
    async with as_person(services.engine, account.id) as connection:
        return await _view(connection, submission_id, account.id)


@router.put("")
async def save(
    submission_id: uuid.UUID, details: ProjectDetails, student: Student, services: UseServices
) -> SubmissionView:
    async with as_person(services.engine, student.id) as connection:
        now = await database_time(connection)
        await submissions.save_details(
            connection,
            submission_id,
            student.id,
            details.model_dump(exclude={"based_on"}),
            based_on=details.based_on,
            now=now,
        )
        return await _view(connection, submission_id, student.id)


@router.post("/submit")
async def submit(
    submission_id: uuid.UUID, _: Consent, student: Student, services: UseServices
) -> SubmissionView:
    """Nothing can be changed afterwards."""
    async with as_person(services.engine, student.id) as connection:
        now = await database_time(connection)
        await submissions.submit(connection, submission_id, student.id, now)
        return await _view(connection, submission_id, student.id)


# ---------------------------------------------------------------- files
@asynccontextmanager
async def _uploaded(request: Request) -> AsyncIterator[UploadFile]:
    """The form is read only here, after the caller is known to be allowed to upload. The file waits
    on the disk, not in memory.
    """
    try:
        async with asyncio.timeout(UPLOAD_SECONDS):
            form = await request.form(max_files=1, max_fields=1)
    except TimeoutError:
        raise ApiError(ErrorCode.BAD_REQUEST, "The upload took too long.") from None
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise ApiError(ErrorCode.VALIDATION_FAILED, "Choose a file to upload.")
        yield file
    finally:
        await form.close()


@router.post(
    "/files",
    status_code=201,
    max_body_size=MAX_FILE_BYTES + _FORM_BYTES,
    dependencies=[Depends(limited_by_person(LIMITS.upload))],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def upload(
    submission_id: uuid.UUID, request: Request, student: Student, services: UseServices
) -> FileView:
    """The database is not kept waiting while the file travels. So the draft is checked before, and
    again when the file is recorded.
    """
    async with as_person(services.engine, student.id) as connection:
        now = await database_time(connection)
        await submissions.open_draft(connection, submission_id, student.id, now)
    async with _uploaded(request) as file, services.uploads:
        data = await file.read()
        checked = await asyncio.to_thread(check_upload, file.filename or "", data)
        return await _store(services, submission_id, student.id, checked, data)


async def _store(
    services: Services,
    submission_id: uuid.UUID,
    student_id: uuid.UUID,
    checked: CheckedFile,
    data: bytes,
) -> FileView:
    """A file that cannot be recorded is deleted again."""
    async with as_person(services.engine, student_id) as connection:
        await submissions.check_room(connection, submission_id, checked)
    file_id = uuid.uuid4()
    path = f"submissions/{submission_id}/{file_id}"
    try:
        await services.storage.save(path, data)
        async with as_person(services.engine, student_id) as connection:
            row = await submissions.add_file(
                connection,
                submission_id,
                student_id,
                file_id=file_id,
                checked=checked,
                storage_path=path,
                now=await database_time(connection),
            )
    except BaseException:
        try:
            await asyncio.shield(services.storage.delete([path]))
        except StorageError:
            logger.error("a file that belongs to nothing was left behind: %s", path)
        raise
    return _file(row)


@router.get("/files/{file_id}/link")
async def link(
    submission_id: uuid.UUID, file_id: uuid.UUID, account: SignedIn, services: UseServices
) -> FileLink:
    """It works for a few minutes, and for anyone who has it."""
    async with as_person(services.engine, account.id) as connection:
        file = await submissions.find_file(connection, submission_id, file_id)
    seconds = services.link_seconds
    url = await services.storage.signed_url(
        file.storage_path, name=file.original_name, seconds=seconds
    )
    return FileLink(url=url, expires_in=seconds)


@router.delete("/files/{file_id}", status_code=204)
async def remove(
    submission_id: uuid.UUID, file_id: uuid.UUID, student: Student, services: UseServices
) -> None:
    """If the storage does not work, the file stays and the student can try again. That is why the
    database waits for the storage here.
    """
    async with as_person(services.engine, student.id) as connection:
        now = await database_time(connection)
        path = await submissions.forget_file(connection, submission_id, file_id, student.id, now)
        await services.storage.delete([path])
