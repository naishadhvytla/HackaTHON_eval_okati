"""Job repository against a real Postgres 16 (TC-08, TC-16 lease recovery, ADR-0002)."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.jobs import ClaimedJob, claim_next_job, create_job
from tests.support.builders import sample_rubric
from tests.support.database import approve_rubric, seed_draft

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
LEASE = timedelta(minutes=5)


async def _submission(engine: AsyncEngine) -> tuple[uuid.UUID, uuid.UUID]:
    """A submission and the approved rubric of its hackathon."""
    async with engine.begin() as connection:
        seed = await seed_draft(connection)
        await approve_rubric(connection, seed, sample_rubric())
    return seed.submission, seed.rubric


async def test_tc08_triggering_the_same_job_twice_creates_one_job(engine: AsyncEngine) -> None:
    submission, rubric = await _submission(engine)
    async with engine.begin() as c:
        first, created = await create_job(
            c, submission_id=submission, rubric_id=rubric, idempotency_key="job:k1"
        )
    async with engine.begin() as c:
        second, created_again = await create_job(
            c, submission_id=submission, rubric_id=rubric, idempotency_key="job:k1"
        )
    assert (created, created_again) == (True, False)
    assert first == second


async def test_two_workers_never_claim_the_same_job(engine: AsyncEngine) -> None:
    for key in ("job:k1", "job:k2"):
        submission, rubric = await _submission(engine)
        async with engine.begin() as c:
            await create_job(c, submission_id=submission, rubric_id=rubric, idempotency_key=key)

    async def claim(worker: str) -> uuid.UUID | None:
        async with engine.begin() as c:
            claimed = await claim_next_job(c, worker_id=worker, now=NOW, lease=LEASE)
            return claimed.id if claimed else None

    claimed = await asyncio.gather(claim("w1"), claim("w2"), claim("w3"))
    taken = [job for job in claimed if job is not None]
    assert len(taken) == 2
    assert len(set(taken)) == 2


async def test_an_expired_lease_is_recovered_and_counted(engine: AsyncEngine) -> None:
    submission, rubric = await _submission(engine)
    async with engine.begin() as c:
        job, _ = await create_job(
            c, submission_id=submission, rubric_id=rubric, idempotency_key="job:k1"
        )

    async def claim(worker: str, minutes: int) -> ClaimedJob | None:
        moment = NOW + timedelta(minutes=minutes)
        async with engine.begin() as c:
            return await claim_next_job(c, worker_id=worker, now=moment, lease=LEASE)

    assert await claim("w1", 0) == ClaimedJob(job, submission, rubric, None, 0, "w1")
    assert await claim("w2", 1) is None
    assert await claim("w2", 6) == ClaimedJob(job, submission, rubric, None, 1, "w2")
