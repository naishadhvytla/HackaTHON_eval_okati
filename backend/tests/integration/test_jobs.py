"""Job repository against a real Postgres 16 (TC-08, TC-16 lease recovery, ADR-0002)."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.jobs import claim_next_job, create_job
from tests.support.database import seed_package

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
LEASE = timedelta(minutes=5)


async def _package(engine: AsyncEngine) -> tuple[uuid.UUID, uuid.UUID]:
    async with engine.begin() as connection:
        seed = await seed_package(connection)
    return seed.submission, seed.package


async def test_tc08_triggering_the_same_job_twice_creates_one_job(engine: AsyncEngine) -> None:
    submission, package = await _package(engine)
    async with engine.begin() as c:
        first, created = await create_job(
            c, submission_id=submission, package_id=package, idempotency_key="job:k1"
        )
    async with engine.begin() as c:
        second, created_again = await create_job(
            c, submission_id=submission, package_id=package, idempotency_key="job:k1"
        )
    assert (created, created_again) == (True, False)
    assert first == second


async def test_two_workers_never_claim_the_same_job(engine: AsyncEngine) -> None:
    submission, package = await _package(engine)
    async with engine.begin() as c:
        await create_job(c, submission_id=submission, package_id=package, idempotency_key="job:k1")
        await create_job(c, submission_id=submission, package_id=package, idempotency_key="job:k2")

    async def claim(worker: str) -> uuid.UUID | None:
        async with engine.begin() as c:
            return await claim_next_job(c, worker_id=worker, now=NOW, lease=LEASE)

    claimed = await asyncio.gather(claim("w1"), claim("w2"), claim("w3"))
    taken = [job for job in claimed if job is not None]
    assert len(taken) == 2
    assert len(set(taken)) == 2


async def test_an_expired_lease_is_recovered_and_counted(engine: AsyncEngine) -> None:
    submission, package = await _package(engine)
    async with engine.begin() as c:
        job, _ = await create_job(
            c, submission_id=submission, package_id=package, idempotency_key="job:k1"
        )
    async with engine.begin() as c:
        assert await claim_next_job(c, worker_id="w1", now=NOW, lease=LEASE) == job
    async with engine.begin() as c:
        assert (
            await claim_next_job(c, worker_id="w2", now=NOW + timedelta(minutes=1), lease=LEASE)
            is None
        )
    async with engine.begin() as c:
        assert (
            await claim_next_job(c, worker_id="w2", now=NOW + timedelta(minutes=6), lease=LEASE)
            == job
        )
        recoveries = (
            await c.execute(
                text("SELECT recoveries FROM evaluation_jobs WHERE id = :j"), {"j": job}
            )
        ).scalar_one()
    assert recoveries == 1
