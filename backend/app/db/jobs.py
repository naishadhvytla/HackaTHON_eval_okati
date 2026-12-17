"""Evaluation job repository: create, claim and budget (ADR-0002, TC-08, NFR-04, BD-14).

A submission has one job, ever. ``create_job`` gives a repeated trigger the existing job back.

A job starts without a package. The worker that claims it freezes the package first.

``claim_next_job`` takes one PENDING job that need not wait and whose lease is free or has expired.
It uses ``SELECT ... FOR UPDATE SKIP LOCKED``, so concurrent workers never take the same job. Taking
over an expired lease counts as a recovery. After ``MAX_RECOVERIES`` the worker stops trying and
sends the job to review (RECOVERY_EXHAUSTED). Waiting for an outage is counted apart (DEC-89).

Leases are timed by the database's clock, so workers with different clocks still agree.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy import case, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.models import (
    evaluation_jobs,
    evaluation_packages,
    hackathons,
    judge_briefs,
    rubrics,
    submissions,
)
from app.domain.states import JobState, SubmissionState
from app.evaluation.prompts import PROMPT_VERSION

MAX_RECOVERIES: Final = 2

jobs = evaluation_jobs.c
# Sent as a literal, not a bind parameter: with a parameter, a cached plan cannot use the
# partial index on PENDING jobs.
_PENDING = literal(JobState.PENDING.value, literal_execute=True)


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    """A job leased to one worker. ``worker_id`` is unique to this claim, not to the process."""

    id: uuid.UUID
    submission_id: uuid.UUID
    rubric_id: uuid.UUID
    package_id: uuid.UUID | None
    recoveries: int
    worker_id: str
    postponements: int = 0


@dataclass(frozen=True, slots=True)
class JobContext:
    """What a worker needs to know about a claimed job.

    Without evidence there is no package, and ``prompt_version`` is the current one.
    """

    submission_state: SubmissionState
    hackathon_id: uuid.UUID
    budget_cap: Decimal | None
    package_json: str | None
    package_hash: str | None
    prompt_version: str
    rubric_version: str
    rubric_fingerprint: str
    issues: tuple[str, ...]


class LeaseLostError(RuntimeError):
    """Another worker took the job over, so this worker must not store anything."""


async def database_time(connection: AsyncConnection) -> datetime:
    """The database's real time. ``now()`` would give the start of the transaction instead."""
    moment: datetime = (await connection.execute(select(func.clock_timestamp()))).scalar_one()
    return moment


async def find_job(connection: AsyncConnection, submission_id: uuid.UUID) -> uuid.UUID | None:
    found = await connection.execute(select(jobs.id).where(jobs.submission_id == submission_id))
    return found.scalar_one_or_none()


async def create_job(
    connection: AsyncConnection,
    *,
    submission_id: uuid.UUID,
    rubric_id: uuid.UUID,
    idempotency_key: str,
) -> tuple[uuid.UUID, bool]:
    """Return ``(job_id, created)``. ``created`` is False if the submission already had a job."""
    inserted = await connection.execute(
        insert(evaluation_jobs)
        .values(submission_id=submission_id, rubric_id=rubric_id, idempotency_key=idempotency_key)
        .on_conflict_do_nothing(index_elements=[jobs.submission_id])
        .returning(jobs.id)
    )
    new_id = inserted.scalar_one_or_none()
    if new_id is not None:
        return new_id, True
    existing = await connection.execute(select(jobs.id).where(jobs.submission_id == submission_id))
    return existing.scalar_one(), False


async def claim_next_job(
    connection: AsyncConnection, *, worker_id: str, now: datetime, lease: timedelta
) -> ClaimedJob | None:
    """Lease the oldest claimable PENDING job to ``worker_id``, or return None if there is none."""
    candidate = await connection.execute(
        select(
            jobs.id,
            jobs.submission_id,
            jobs.rubric_id,
            jobs.package_id,
            jobs.recoveries,
            jobs.postponements,
            jobs.locked_until,
        )
        .where(jobs.state == _PENDING)
        .where(or_(jobs.locked_until.is_(None), jobs.locked_until < now))
        .where(or_(jobs.not_before.is_(None), jobs.not_before <= now))
        .order_by(jobs.created_at, jobs.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    row = candidate.first()
    if row is None:
        return None
    recoveries = row.recoveries + (0 if row.locked_until is None else 1)
    await connection.execute(
        update(evaluation_jobs)
        .where(jobs.id == row.id)
        .values(
            locked_until=now + lease, locked_by=worker_id, recoveries=recoveries, updated_at=now
        )
    )
    return ClaimedJob(
        row.id,
        row.submission_id,
        row.rubric_id,
        row.package_id,
        recoveries,
        worker_id,
        row.postponements,
    )


async def update_own_job(
    connection: AsyncConnection, job: ClaimedJob, values: Mapping[str, object]
) -> None:
    """Change the job and lock it. LeaseLostError if another worker has it or it has finished."""
    changed = await connection.execute(
        update(evaluation_jobs)
        .where(jobs.id == job.id)
        .where(jobs.state == JobState.PENDING.value)
        .where(jobs.locked_by == job.worker_id)
        .values(**values)
    )
    if changed.rowcount != 1:
        msg = f"job {job.id} was taken over by another worker"
        raise LeaseLostError(msg)


async def renew_lease(
    connection: AsyncConnection, job: ClaimedJob, *, until: datetime, now: datetime
) -> None:
    await update_own_job(connection, job, {"locked_until": until, "updated_at": now})


async def postpone_job(
    connection: AsyncConnection, job: ClaimedJob, *, until: datetime, now: datetime
) -> None:
    """Give the job back until then. This does not count as a crash of its worker."""
    await update_own_job(
        connection,
        job,
        {
            "postponements": jobs.postponements + 1,
            "not_before": until,
            "locked_until": None,
            "locked_by": None,
            "updated_at": now,
        },
    )


async def load_context(connection: AsyncConnection, job: ClaimedJob) -> JobContext:
    """Read the job's submission, package and rubric, and lock its hackathon's budget.

    The lock lasts until the transaction ends, so two workers cannot both spend the last of a
    budget: the second one waits, then sees the first one's reserved estimate.
    """
    result = await connection.execute(
        select(
            submissions.c.state,
            hackathons.c.id.label("hackathon_id"),
            hackathons.c.budget_cap,
            evaluation_packages.c.package_json,
            evaluation_packages.c.package_hash,
            evaluation_packages.c.prompt_version,
            rubrics.c.version,
            rubrics.c.fingerprint,
            jobs.issues,
        )
        .select_from(evaluation_jobs)
        .join(submissions, submissions.c.id == jobs.submission_id)
        .join(hackathons, hackathons.c.id == submissions.c.hackathon_id)
        .join(rubrics, rubrics.c.id == jobs.rubric_id)
        .outerjoin(evaluation_packages, evaluation_packages.c.id == jobs.package_id)
        .where(jobs.id == job.id)
        .with_for_update(of=hackathons, key_share=True)
    )
    row = result.one()
    return JobContext(
        submission_state=SubmissionState(row.state),
        hackathon_id=row.hackathon_id,
        budget_cap=row.budget_cap,
        package_json=row.package_json,
        package_hash=row.package_hash,
        prompt_version=row.prompt_version or PROMPT_VERSION,
        rubric_version=row.version,
        rubric_fingerprint=row.fingerprint,
        issues=tuple(row.issues),
    )


async def hackathon_spending(
    connection: AsyncConnection, hackathon_id: uuid.UUID
) -> Decimal | None:
    """Actual costs plus the estimates of running jobs, and the briefs for judges. None if any cost
    is unknown.
    """
    briefs = judge_briefs.c
    of_briefs = case((briefs.id.is_(None), 0), else_=briefs.cost)
    result = await connection.execute(
        select(
            func.sum(jobs.cost + of_briefs),
            func.bool_or((jobs.cost + of_briefs).is_(None)),
        )
        .select_from(evaluation_jobs)
        .join(submissions, submissions.c.id == jobs.submission_id)
        .outerjoin(judge_briefs, briefs.job_id == jobs.id)
        .where(submissions.c.hackathon_id == hackathon_id)
    )
    total, unknown = result.one()
    return None if unknown else total


async def reserve_cost(
    connection: AsyncConnection, job: ClaimedJob, estimate: Decimal | None
) -> None:
    """Add the estimate to the job's cost. A recovered job may be billed twice, so it adds up."""
    await connection.execute(
        update(evaluation_jobs)
        .where(jobs.id == job.id)
        .values(cost=None if estimate is None else jobs.cost + estimate)
    )
