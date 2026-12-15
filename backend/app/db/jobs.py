"""Evaluation job repository: create, claim and budget (ADR-0002, TC-08, NFR-04, BD-14).

``create_job`` inserts with ON CONFLICT DO NOTHING on the idempotency key. A repeated trigger
gets the existing job back and never creates a duplicate.

``claim_next_job`` takes one PENDING job whose lease is free or has expired. It uses
``SELECT ... FOR UPDATE SKIP LOCKED``, so concurrent workers never take the same job. Taking over
an expired lease counts as a recovery. After ``MAX_RECOVERIES`` the worker stops trying and sends
the job to review (RECOVERY_EXHAUSTED).

Leases are timed by the database's clock, so workers with different clocks still agree.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy import func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.models import evaluation_jobs, evaluation_packages, hackathons, rubrics, submissions
from app.domain.states import JobState, SubmissionState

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
    package_id: uuid.UUID
    recoveries: int
    worker_id: str


@dataclass(frozen=True, slots=True)
class JobContext:
    """What a worker needs to know about a claimed job."""

    submission_state: SubmissionState
    hackathon_id: uuid.UUID
    budget_cap: Decimal | None
    package_json: str
    package_hash: str
    prompt_version: str
    rubric_version: str


async def database_time(connection: AsyncConnection) -> datetime:
    """The database's real time. ``now()`` would give the start of the transaction instead."""
    moment: datetime = (await connection.execute(select(func.clock_timestamp()))).scalar_one()
    return moment


async def find_job(connection: AsyncConnection, idempotency_key: str) -> uuid.UUID | None:
    found = await connection.execute(select(jobs.id).where(jobs.idempotency_key == idempotency_key))
    return found.scalar_one_or_none()


async def create_job(
    connection: AsyncConnection,
    *,
    submission_id: uuid.UUID,
    package_id: uuid.UUID,
    idempotency_key: str,
) -> tuple[uuid.UUID, bool]:
    """Return ``(job_id, created)``. ``created`` is False when the key already had a job."""
    inserted = await connection.execute(
        insert(evaluation_jobs)
        .values(submission_id=submission_id, package_id=package_id, idempotency_key=idempotency_key)
        .on_conflict_do_nothing(index_elements=[jobs.idempotency_key])
        .returning(jobs.id)
    )
    new_id = inserted.scalar_one_or_none()
    if new_id is not None:
        return new_id, True
    existing = await connection.execute(
        select(jobs.id).where(jobs.idempotency_key == idempotency_key)
    )
    return existing.scalar_one(), False


async def claim_next_job(
    connection: AsyncConnection, *, worker_id: str, now: datetime, lease: timedelta
) -> ClaimedJob | None:
    """Lease the oldest claimable PENDING job to ``worker_id``, or return None if there is none."""
    candidate = await connection.execute(
        select(jobs.id, jobs.submission_id, jobs.package_id, jobs.recoveries, jobs.locked_until)
        .where(jobs.state == _PENDING)
        .where(or_(jobs.locked_until.is_(None), jobs.locked_until < now))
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
    return ClaimedJob(row.id, row.submission_id, row.package_id, recoveries, worker_id)


async def load_context(connection: AsyncConnection, job: ClaimedJob) -> JobContext:
    """Read the job's submission, package and rubric, and lock its hackathon's budget.

    The lock lasts until the transaction ends, so two workers cannot both spend the last of a
    budget: the second one waits, then sees the first one's reserved estimate.
    """
    result = await connection.execute(
        select(
            submissions.c.state,
            hackathons.c.id,
            hackathons.c.budget_cap,
            evaluation_packages.c.package_json,
            evaluation_packages.c.package_hash,
            evaluation_packages.c.prompt_version,
            rubrics.c.version,
        )
        .select_from(evaluation_packages)
        .join(submissions, submissions.c.id == evaluation_packages.c.submission_id)
        .join(hackathons, hackathons.c.id == submissions.c.hackathon_id)
        .join(rubrics, rubrics.c.id == evaluation_packages.c.rubric_id)
        .where(evaluation_packages.c.id == job.package_id)
        .with_for_update(of=hackathons, key_share=True)
    )
    state, hackathon_id, cap, package_json, package_hash, prompt_version, rubric = result.one()
    return JobContext(
        submission_state=SubmissionState(state),
        hackathon_id=hackathon_id,
        budget_cap=cap,
        package_json=package_json,
        package_hash=package_hash,
        prompt_version=prompt_version,
        rubric_version=rubric,
    )


async def hackathon_spending(
    connection: AsyncConnection, hackathon_id: uuid.UUID
) -> Decimal | None:
    """Actual costs plus the estimates of running jobs. None if any job's cost is unknown."""
    result = await connection.execute(
        select(func.sum(jobs.cost), func.bool_or(jobs.cost.is_(None)))
        .join(submissions, submissions.c.id == jobs.submission_id)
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
