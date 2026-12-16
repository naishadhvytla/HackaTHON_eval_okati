"""Starting the evaluation of one submission (FR-07, NFR-04, TC-08).

Everything happens in the caller's transaction: the job is created, the submission moves to
UNDER_EVALUATION and the audit event is written. Starting the same submission again changes
nothing and returns the existing job. The worker then reads the files and freezes the package.

Every check comes before the first write, so a refused start leaves nothing behind even if the
caller catches the error and commits. The submission, the hackathon and the rubric stay locked
until the transaction ends, so none of them can change in between.
"""

import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.jobs import create_job, find_job
from app.db.models import hackathons, rubrics, submissions
from app.domain.refusals import NoAccessError, RefusedError
from app.domain.states import HackathonState, RubricState, SubmissionState
from app.evaluation.idempotency import job_key
from app.evaluation.prompts import PROMPT_VERSION


async def _check_hackathon(connection: AsyncConnection, hackathon_id: uuid.UUID) -> None:
    """Submissions must be closed, and the spot-check sample not yet drawn (FR-07, DEC-71)."""
    found = await connection.execute(
        select(hackathons.c.state, hackathons.c.spot_check_drawn_at)
        .where(hackathons.c.id == hackathon_id)
        .with_for_update(read=True)
    )
    hackathon = found.one()
    if hackathon.state != HackathonState.EVALUATION:
        msg = "The hackathon is not in its evaluation stage."
        raise RefusedError(msg)
    if hackathon.spot_check_drawn_at is not None:
        msg = "The spot check has been drawn, so no evaluation can be added."
        raise RefusedError(msg)


async def start_evaluation(
    connection: AsyncConnection,
    *,
    submission_id: uuid.UUID,
    actor_id: str,
    actor_role: str,
    now: datetime,
) -> tuple[uuid.UUID, bool]:
    """Return ``(job_id, created)``. The job uses the rubric that is approved now."""
    found = await connection.execute(
        select(submissions.c.state, submissions.c.hackathon_id)
        .where(submissions.c.id == submission_id)
        .with_for_update(key_share=True)
    )
    submission = found.one_or_none()
    if submission is None:
        raise NoAccessError
    existing = await find_job(connection, submission_id)
    if existing is not None:
        return existing, False

    if submission.state != SubmissionState.SUBMITTED:
        msg = "This project has not been submitted."
        raise RefusedError(msg)
    await _check_hackathon(connection, submission.hackathon_id)
    approved = await connection.execute(
        select(rubrics.c.id, rubrics.c.version)
        .where(rubrics.c.hackathon_id == submission.hackathon_id)
        .where(rubrics.c.state == RubricState.APPROVED.value)
        .with_for_update(read=True)
    )
    rubric = approved.one_or_none()
    if rubric is None:
        msg = "Approve a rubric first."
        raise RefusedError(msg)
    job_id, _ = await create_job(
        connection,
        submission_id=submission_id,
        rubric_id=rubric.id,
        idempotency_key=job_key(
            submission_id=str(submission_id),
            rubric_version=rubric.version,
            prompt_version=PROMPT_VERSION,
        ),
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
            "rubric_version": rubric.version,
            "prompt_version": PROMPT_VERSION,
        },
    )
    return job_id, True
