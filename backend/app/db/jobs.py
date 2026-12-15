"""Evaluation job repository: idempotent creation and leased claiming (ADR-0002, TC-08, NFR-04).

``create_job`` inserts with ON CONFLICT DO NOTHING on the idempotency key. A repeated trigger
gets the existing job back and never creates a duplicate.

``claim_next_job`` takes one PENDING job whose lease is free or has expired. It uses
``SELECT ... FOR UPDATE SKIP LOCKED``, so concurrent workers never take the same job. When an
expired lease is taken over, the recovery is counted. The worker routes a job to review once
recoveries run out (RECOVERY_EXHAUSTED).
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.models import evaluation_jobs
from app.domain.states import JobState

jobs = evaluation_jobs.c
# Sent as a literal, not a bind parameter: with a parameter, a cached plan cannot use the
# partial index on PENDING jobs.
_PENDING = literal(JobState.PENDING.value, literal_execute=True)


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
) -> uuid.UUID | None:
    """Lease the oldest claimable PENDING job to ``worker_id``, or return None if there is none."""
    candidate = await connection.execute(
        select(jobs.id, jobs.locked_until)
        .where(jobs.state == _PENDING)
        .where(or_(jobs.locked_until.is_(None), jobs.locked_until < now))
        .order_by(jobs.created_at, jobs.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    row = candidate.first()
    if row is None:
        return None
    recovered = 1 if row.locked_until is not None else 0
    await connection.execute(
        update(evaluation_jobs)
        .where(jobs.id == row.id)
        .values(
            locked_until=now + lease,
            locked_by=worker_id,
            recoveries=jobs.recoveries + recovered,
            updated_at=now,
        )
    )
    job_id: uuid.UUID = row.id
    return job_id
