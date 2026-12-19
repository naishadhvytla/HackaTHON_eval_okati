"""Deleting the text of a submission after 180 days (SEC-10, BD-08, NFR-06, DEC-86).

The days count from the release, or from the hackathon's deadline if it is never released. The
database function ``submission_text_is_due`` decides, and the triggers refuse anything earlier.

What goes: the abstract, the alignment, the technologies, both addresses, the text of the frozen
package, and the names and paths of the files. What stays: the title, every hash, the evaluators'
outputs, the scores and the audit log.

The files themselves are in storage. Delete them first: afterwards nobody knows where they are. If
the program stops in between, the submission is still listed, and both steps can run again.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.models import evaluation_packages, submission_files, submissions


@dataclass(frozen=True, slots=True)
class ExpiredText:
    submission_id: uuid.UUID
    storage_paths: tuple[str, ...]


async def expired_texts(connection: AsyncConnection) -> list[ExpiredText]:
    """Submissions whose text is due by the database's clock, the oldest first."""
    due = await connection.execute(
        select(submissions.c.id)
        .where(submissions.c.raw_text_deleted_at.is_(None))
        .where(func.submission_text_is_due(submissions.c.id))
        .order_by(submissions.c.created_at, submissions.c.id)
    )
    found = []
    for submission_id in due.scalars().all():
        paths = await connection.scalars(
            select(submission_files.c.storage_path)
            .where(submission_files.c.submission_id == submission_id)
            .where(submission_files.c.storage_path.is_not(None))
            .order_by(submission_files.c.storage_path)
        )
        found.append(ExpiredText(submission_id, tuple(paths)))
    return found


async def delete_raw_text(
    connection: AsyncConnection, submission_id: uuid.UUID, *, now: datetime
) -> None:
    """Delete the text and record it, in the caller's transaction."""
    deleted = await connection.execute(
        update(submissions)
        .where(submissions.c.id == submission_id)
        .where(submissions.c.raw_text_deleted_at.is_(None))
        .values(
            abstract=None,
            alignment=None,
            technologies=None,
            github_url=None,
            demo_url=None,
            raw_text_deleted_at=now,
            updated_at=now,
        )
    )
    if deleted.rowcount != 1:
        msg = "this submission has no text that is due"
        raise LookupError(msg)
    packages = await connection.execute(
        update(evaluation_packages)
        .where(evaluation_packages.c.submission_id == submission_id)
        .values(package_json=None)
    )
    files = await connection.execute(
        update(submission_files)
        .where(submission_files.c.submission_id == submission_id)
        .values(storage_path=None, original_name=None)
    )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=None,
        actor_role="system",
        action="submission.text_deleted",
        entity_type="submission",
        entity_id=str(submission_id),
        details={"packages": packages.rowcount, "files": files.rowcount},
    )


async def known_files(connection: AsyncConnection) -> set[str]:
    """Every stored file that a submission names. Any other file in the storage is left over."""
    paths = await connection.scalars(
        select(submission_files.c.storage_path).where(submission_files.c.storage_path.is_not(None))
    )
    return {path for path in paths if path is not None}
