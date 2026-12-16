"""A team's project: its form, its files and submitting it (FR-04, FR-05, UC-03).

Every change locks the submission first. So a file cannot arrive while the project is being
submitted, and two clicks at once are done one after the other. The database checks the deadline and
the lock once more.
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Final

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.hackathons import find_hackathon, require_open
from app.db.models import submission_files, submissions, team_members
from app.db.teams import count_members
from app.domain.refusals import NoAccessError, RefusedError
from app.domain.roles import Role
from app.domain.states import SubmissionState
from app.guard.cleaning import clean
from app.intake.validate import CheckedFile, check_file_count

_REQUIRED: Final = {
    "title": "title",
    "abstract": "abstract",
    "alignment": "problem alignment",
    "technologies": "technologies",
}
_file = submission_files.c


async def find_submission(connection: AsyncConnection, submission_id: uuid.UUID) -> Any:
    found = await connection.execute(select(submissions).where(submissions.c.id == submission_id))
    row = found.one_or_none()
    if row is None:
        raise NoAccessError
    return row


async def find_own_submission(
    connection: AsyncConnection, submission_id: uuid.UUID, user_id: uuid.UUID
) -> Any:
    """Organizers and judges also see a submission, but it is not theirs."""
    submission = await find_submission(connection, submission_id)
    if not await is_member(connection, submission.team_id, user_id):
        raise NoAccessError
    return submission


async def is_member(connection: AsyncConnection, team_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    member = select(team_members.c.user_id).where(
        team_members.c.team_id == team_id, team_members.c.user_id == user_id
    )
    return await connection.scalar(member) is not None


async def list_files(connection: AsyncConnection, submission_id: uuid.UUID) -> Sequence[Any]:
    found = await connection.execute(
        select(submission_files)
        .where(_file.submission_id == submission_id)
        .order_by(_file.uploaded_at, _file.id)
    )
    return found.all()


async def find_file(
    connection: AsyncConnection, submission_id: uuid.UUID, file_id: uuid.UUID
) -> Any:
    """A file whose text is deleted no longer has a place, and counts as gone (SEC-10)."""
    found = await connection.execute(
        select(submission_files).where(
            _file.id == file_id,
            _file.submission_id == submission_id,
            _file.storage_path.is_not(None),
        )
    )
    row = found.one_or_none()
    if row is None:
        raise NoAccessError
    return row


async def open_draft(
    connection: AsyncConnection, submission_id: uuid.UUID, user_id: uuid.UUID, now: datetime
) -> tuple[Any, Any]:
    """``(submission, hackathon)`` if this member may change it now. The submission stays locked."""
    member = select(team_members.c.team_id).where(team_members.c.user_id == user_id)
    found = await connection.execute(
        select(submissions)
        .where(submissions.c.id == submission_id, submissions.c.team_id.in_(member))
        .with_for_update()
    )
    submission = found.one_or_none()
    if submission is None:
        raise NoAccessError
    if submission.state != SubmissionState.DRAFT:
        msg = "This project has already been submitted, so it can no longer change."
        raise RefusedError(msg)
    hackathon = await find_hackathon(connection, submission.hackathon_id)
    require_open(hackathon, now)
    return submission, hackathon


async def save_details(  # noqa: PLR0913 - which project, by whom, and the new version
    connection: AsyncConnection,
    submission_id: uuid.UUID,
    user_id: uuid.UUID,
    values: Mapping[str, str | None],
    *,
    based_on: datetime | None,
    now: datetime,
) -> None:
    stored, _ = await open_draft(connection, submission_id, user_id, now)
    if based_on is not None and stored.updated_at != based_on:
        msg = (
            "Someone in your team has changed the project meanwhile. Copy what you have written, "
            "then reload the page."
        )
        raise RefusedError(msg)
    await connection.execute(
        update(submissions)
        .where(submissions.c.id == submission_id)
        .values(**values, updated_at=now)
    )


async def add_file(  # noqa: PLR0913 - which file, for whom and when
    connection: AsyncConnection,
    submission_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    file_id: uuid.UUID,
    checked: CheckedFile,
    storage_path: str,
    now: datetime,
) -> Any:
    await open_draft(connection, submission_id, user_id, now)
    await check_room(connection, submission_id, checked)
    made = await connection.execute(
        insert(submission_files)
        .values(
            id=file_id,
            submission_id=submission_id,
            storage_path=storage_path,
            original_name=checked.display_name,
            kind=checked.kind.value,
            size_bytes=checked.size,
            sha256=checked.sha256,
        )
        .returning(submission_files)
    )
    row = made.one()
    await _audit(connection, submission_id, user_id, "file.added", _about(row), now)
    return row


async def check_room(
    connection: AsyncConnection, submission_id: uuid.UUID, checked: CheckedFile
) -> None:
    files = await list_files(connection, submission_id)
    if any(file.sha256 == checked.sha256 for file in files):
        msg = "This file is already there."
        raise RefusedError(msg)
    check_file_count(already_stored=len(files))


async def forget_file(
    connection: AsyncConnection,
    submission_id: uuid.UUID,
    file_id: uuid.UUID,
    user_id: uuid.UUID,
    now: datetime,
) -> str:
    """Return where the file is stored, so that the caller can delete it there as well."""
    await open_draft(connection, submission_id, user_id, now)
    file = await find_file(connection, submission_id, file_id)
    await connection.execute(delete(submission_files).where(_file.id == file_id))
    await _audit(connection, submission_id, user_id, "file.deleted", _about(file), now)
    path: str = file.storage_path
    return path


async def submit(
    connection: AsyncConnection, submission_id: uuid.UUID, user_id: uuid.UUID, now: datetime
) -> None:
    """Lock the project for good. The team has agreed to the notice about its use (NFR-06)."""
    submission, hackathon = await open_draft(connection, submission_id, user_id, now)
    if now < hackathon.starts_at:
        msg = "This hackathon has not started yet."
        raise RefusedError(msg)
    members = await count_members(connection, submission.team_id)
    if members < hackathon.min_team_size:
        msg = f"A team needs at least {hackathon.min_team_size} people here. Yours has {members}."
        raise RefusedError(msg)
    missing = tuple(
        name for name in _REQUIRED if not clean(getattr(submission, name) or "").text.strip()
    )
    if missing:
        msg = f"Please fill in: {', '.join(_REQUIRED[name] for name in missing)}."
        raise RefusedError(msg, fields=missing)
    files = await list_files(connection, submission_id)
    if not files and not submission.github_url:
        msg = "Add at least one file or a GitHub repository, to have something to evaluate."
        raise RefusedError(msg)
    await connection.execute(
        update(submissions)
        .where(submissions.c.id == submission_id)
        .values(
            state=SubmissionState.SUBMITTED.value,
            submitted_at=now,
            consent_at=now,
            updated_at=now,
        )
    )
    details = {"team_size": members, "files": [_about(file) for file in files]}
    await _audit(connection, submission_id, user_id, "submission.submitted", details, now)


def _about(file: Any) -> dict[str, object]:
    """Without its name: the log is never deleted (SEC-10)."""
    return {"kind": file.kind, "size": file.size_bytes, "sha256": file.sha256}


async def _audit(  # noqa: PLR0913, PLR0917 - who, what, where and when
    connection: AsyncConnection,
    submission_id: uuid.UUID,
    user_id: uuid.UUID,
    action: str,
    details: Mapping[str, object],
    now: datetime,
) -> None:
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(user_id),
        actor_role=Role.STUDENT.value,
        action=action,
        entity_type="submission",
        entity_id=str(submission_id),
        details=details,
    )


async def list_ready(
    connection: AsyncConnection, hackathon_id: uuid.UUID, wanted: Sequence[uuid.UUID] | None
) -> list[uuid.UUID]:
    """Those whose evaluation can start, in the order of submitting. ``wanted`` names some of them;
    those that were started before are left out.
    """
    found = await connection.execute(
        select(submissions.c.id, submissions.c.state)
        .where(submissions.c.hackathon_id == hackathon_id)
        .order_by(submissions.c.submitted_at, submissions.c.id)
    )
    states = {row.id: row.state for row in found}
    if wanted is not None:
        if not states.keys() >= set(wanted):
            raise NoAccessError
        if any(states[one] == SubmissionState.DRAFT for one in wanted):
            msg = "Some of these projects have not been submitted."
            raise RefusedError(msg)
    return [
        one
        for one, state in states.items()
        if state == SubmissionState.SUBMITTED and (wanted is None or one in wanted)
    ]


async def count_by_state(connection: AsyncConnection, hackathon_id: uuid.UUID) -> dict[str, int]:
    found = await connection.execute(
        select(submissions.c.state, func.count().label("number"))
        .where(submissions.c.hackathon_id == hackathon_id)
        .group_by(submissions.c.state)
    )
    return {row.state: row.number for row in found}
