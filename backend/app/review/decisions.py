"""What a judge decides: the final score, or the answer to a spot check (FR-13, FR-14, TC-21).

Each is given once. Later changes are corrections, made by someone else (FR-15).
"""

import uuid
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.models import (
    evaluation_jobs,
    manual_reviews,
    review_assignments,
    spot_checks,
    submissions,
    verification_results,
)
from app.db.rubrics import load_criteria
from app.domain.refusals import NoAccessError, RefusedError, WrongInputError
from app.domain.roles import Role
from app.domain.states import JobState, SubmissionState
from app.review.spot_check import SpotCheckOutcome
from app.verification.numeric import exact_sum
from app.verification.reasons import ReasonCode


async def _own_job(connection: AsyncConnection, job_id: uuid.UUID, judge_id: uuid.UUID) -> Any:
    """Locked, so that neither a second click nor a new judge comes in between."""
    found = await connection.execute(
        select(evaluation_jobs)
        .join(review_assignments, review_assignments.c.job_id == evaluation_jobs.c.id)
        .where(evaluation_jobs.c.id == job_id, review_assignments.c.judge_id == judge_id)
        .with_for_update(key_share=True, of=evaluation_jobs)
    )
    job = found.one_or_none()
    if job is None:
        raise NoAccessError
    return job


async def decide(  # noqa: PLR0913 - what the judge fills in
    connection: AsyncConnection,
    job_id: uuid.UUID,
    judge_id: uuid.UUID,
    *,
    final_score: Decimal | None,
    criterion_scores: Mapping[str, Decimal] | None,
    justification: str,
    student_comment: str | None,
    judge_notes: str | None,
    now: datetime,
) -> None:
    job = await _own_job(connection, job_id, judge_id)
    if job.state == JobState.FINALIZED:
        msg = "You have already decided about this project."
        raise RefusedError(msg)
    if job.state != JobState.SENT_FOR_REVIEW:
        msg = "This result is only to be checked."
        raise RefusedError(msg)
    if final_score is None and not await _has_no_evidence(connection, job_id):
        msg = "Enter a score. Only a project without any evidence can stay without one."
        raise WrongInputError("final_score", msg)
    if criterion_scores is not None:
        await _check_criterion_scores(connection, job.rubric_id, criterion_scores, final_score)
    await connection.execute(
        insert(manual_reviews).values(
            job_id=job_id,
            judge_id=judge_id,
            final_score=final_score,
            criterion_scores=criterion_scores
            and {name: f"{score.normalize():f}" for name, score in criterion_scores.items()},
            justification=justification,
            student_comment=student_comment,
            judge_notes=judge_notes,
        )
    )
    await connection.execute(
        update(evaluation_jobs)
        .where(evaluation_jobs.c.id == job_id)
        .values(state=JobState.FINALIZED.value, updated_at=now)
    )
    await connection.execute(
        update(submissions)
        .where(submissions.c.id == job.submission_id)
        .values(state=SubmissionState.FINALIZED.value, updated_at=now)
    )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(judge_id),
        actor_role=Role.JUDGE.value,
        action="review.finalized",
        entity_type="submission",
        entity_id=str(job.submission_id),
        details={
            "job_id": str(job_id),
            "from": SubmissionState.PENDING_HUMAN_REVIEW.value,
            "to": SubmissionState.FINALIZED.value,
            "final_score": final_score,
            "method": "MANUAL_REVIEW",
        },
    )


async def _has_no_evidence(connection: AsyncConnection, job_id: uuid.UUID) -> bool:
    """Not if only our system could not read it: then the judge can still open the files."""
    found = await connection.execute(
        select(verification_results.c.id)
        .where(verification_results.c.job_id == job_id)
        .where(verification_results.c.reasons.contains([ReasonCode.UNSUPPORTED.value]))
    )
    return found.first() is not None


async def _check_criterion_scores(
    connection: AsyncConnection,
    rubric_id: uuid.UUID,
    scores: Mapping[str, Decimal],
    final_score: Decimal | None,
) -> None:
    """They are optional. If they are given, they have to explain the final score."""
    criteria = {c.criterion_id: c for c in await load_criteria(connection, rubric_id)}
    if scores.keys() != criteria.keys():
        msg = "Give a score for every criterion of the rubric, or for none."
        raise WrongInputError("criterion_scores", msg)
    for name, score in scores.items():
        if score > criteria[name].max_marks:
            msg = f"{criteria[name].name} has at most {criteria[name].max_marks} marks."
            raise WrongInputError("criterion_scores", msg)
    total = exact_sum(scores.values())
    if total != final_score:
        msg = f"The scores of the criteria add up to {total}, which is not the final score."
        raise WrongInputError("criterion_scores", msg)


async def answer_spot_check(  # noqa: PLR0913 - which check, by whom, and the answer
    connection: AsyncConnection,
    job_id: uuid.UUID,
    judge_id: uuid.UUID,
    *,
    agrees: bool,
    note: str | None,
    now: datetime,
) -> None:
    """The score stays. If the judge disagrees, the organizer has to answer with a correction."""
    job = await _own_job(connection, job_id, judge_id)
    found = await connection.execute(select(spot_checks).where(spot_checks.c.job_id == job_id))
    check = found.one_or_none()
    if check is None:
        msg = "This project needs your decision, not a check."
        raise RefusedError(msg)
    if check.outcome is not None:
        msg = "This result has already been checked."
        raise RefusedError(msg)
    outcome = SpotCheckOutcome.AGREES if agrees else SpotCheckOutcome.DISAGREES
    await connection.execute(
        update(spot_checks)
        .where(spot_checks.c.id == check.id)
        .values(outcome=outcome.value, note=note, checked_by=judge_id, checked_at=now)
    )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(judge_id),
        actor_role=Role.JUDGE.value,
        action="spot_check.checked",
        entity_type="submission",
        entity_id=str(job.submission_id),
        details={"job_id": str(job_id), "outcome": outcome.value},
    )
