"""Starting the evaluation of one submission (FR-07, NFR-04, TC-08).

Everything happens in the caller's transaction: the job is created, the submission moves to
UNDER_EVALUATION and the audit event is written. Starting the same evaluation again changes
nothing and returns the existing job.

Every check comes before the first write, so a refused start leaves nothing behind even if the
caller catches the error and commits. The submission and the rubric stay locked until the
transaction ends, so neither can change in between.
"""

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.jobs import create_job, find_job
from app.db.models import evaluation_packages, rubrics, submissions
from app.domain.states import SUBMISSION, RubricState, SubmissionState
from app.evaluation.idempotency import job_key
from app.package.hashing import rubric_fingerprint
from app.package.models import FrozenPackage


async def start_evaluation(  # noqa: PLR0913 - ids, actor and time, all by keyword
    connection: AsyncConnection,
    *,
    submission_id: uuid.UUID,
    package_id: uuid.UUID,
    actor_id: str,
    actor_role: str,
    now: datetime,
) -> tuple[uuid.UUID, bool]:
    """Return ``(job_id, created)``. The package must use the currently approved rubric."""
    state = await connection.scalar(
        select(submissions.c.state)
        .where(submissions.c.id == submission_id)
        .with_for_update(key_share=True)
    )
    found = await connection.execute(
        select(
            evaluation_packages.c.package_json,
            evaluation_packages.c.package_hash,
            evaluation_packages.c.prompt_version,
            rubrics.c.version,
            rubrics.c.state.label("rubric_state"),
            rubrics.c.fingerprint,
        )
        .join(rubrics, rubrics.c.id == evaluation_packages.c.rubric_id)
        .where(evaluation_packages.c.id == package_id)
        .where(evaluation_packages.c.submission_id == submission_id)
        .with_for_update(of=rubrics, read=True)
    )
    row = found.one_or_none()
    if row is None:
        msg = "this submission has no such package"
        raise LookupError(msg)
    key = job_key(
        submission_id=str(submission_id),
        package_hash=row.package_hash,
        rubric_version=row.version,
        prompt_version=row.prompt_version,
    )
    existing = await find_job(connection, key)
    if existing is not None:
        return existing, False

    SUBMISSION.require(SubmissionState(str(state)), SubmissionState.UNDER_EVALUATION)
    packaged = FrozenPackage.model_validate_json(row.package_json).rubric
    if row.rubric_state != RubricState.APPROVED or row.fingerprint != rubric_fingerprint(packaged):
        msg = "the package does not use the hackathon's approved rubric"
        raise ValueError(msg)
    job_id, _ = await create_job(
        connection, submission_id=submission_id, package_id=package_id, idempotency_key=key
    )
    await connection.execute(
        update(submissions)
        .where(submissions.c.id == submission_id)
        .values(state=SubmissionState.UNDER_EVALUATION.value, updated_at=now)
    )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=actor_id,
        actor_role=actor_role,
        action="evaluation.started",
        entity_type="evaluation_job",
        entity_id=str(job_id),
        details={
            "submission_id": str(submission_id),
            "package_hash": row.package_hash,
            "rubric_version": row.version,
            "prompt_version": row.prompt_version,
        },
    )
    return job_id, True
