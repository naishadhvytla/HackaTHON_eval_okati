"""Job repository against a real Postgres 16 (TC-08, TC-16 lease recovery, ADR-0002).

Run them explicitly with ``uv run pytest -m integration``. They need DATABASE_URL to point at a
disposable database whose name contains "test" (see test_audit_and_jobs.py).
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.db.jobs import claim_next_job, create_job

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
LEASE = timedelta(minutes=5)


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    url = os.environ.get("DATABASE_URL", "")
    if "test" not in url.rsplit("/", 1)[-1]:
        pytest.fail("integration tests need DATABASE_URL for a disposable database named *test*")
    from alembic.config import Config  # noqa: PLC0415

    from alembic import command  # noqa: PLC0415

    config = Config("alembic.ini")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    database = create_async_engine(url)
    yield database
    await database.dispose()


async def _package(engine: AsyncEngine) -> tuple[uuid.UUID, uuid.UUID]:
    """Insert the minimal rows a job needs; return (submission_id, package_id)."""
    ids = {
        name: uuid.uuid4()
        for name in ("user", "hackathon", "team", "submission", "rubric", "package")
    }
    async with engine.begin() as c:
        await c.execute(
            text("INSERT INTO users (id, email) VALUES (:u, :e)"),
            {"u": ids["user"], "e": f"{ids['user']}@test"},
        )
        await c.execute(
            text(
                "INSERT INTO hackathons (id, title, problem_statement, owner_id) VALUES (:h, 't', 'p', :u)"
            ),
            {"h": ids["hackathon"], "u": ids["user"]},
        )
        await c.execute(
            text(
                "INSERT INTO teams (id, hackathon_id, name, join_code, created_by) VALUES (:t, :h, :n, :j, :u)"
            ),
            {
                "t": ids["team"],
                "h": ids["hackathon"],
                "n": str(ids["team"]),
                "j": str(ids["team"]),
                "u": ids["user"],
            },
        )
        await c.execute(
            text("INSERT INTO submissions (id, hackathon_id, team_id) VALUES (:s, :h, :t)"),
            {"s": ids["submission"], "h": ids["hackathon"], "t": ids["team"]},
        )
        await c.execute(
            text("INSERT INTO rubrics (id, hackathon_id, version) VALUES (:r, :h, 'v1')"),
            {"r": ids["rubric"], "h": ids["hackathon"]},
        )
        await c.execute(
            text(
                "INSERT INTO evaluation_packages (id, submission_id, rubric_id, package_hash, prompt_version, package_json) "
                "VALUES (:p, :s, :r, :hash, 'v', '{}')"
            ),
            {
                "p": ids["package"],
                "s": ids["submission"],
                "r": ids["rubric"],
                "hash": f"sha256:{ids['package']}",
            },
        )
    return ids["submission"], ids["package"]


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
