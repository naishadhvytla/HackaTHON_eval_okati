"""Drawing the spot-check sample from stored results (FR-13, TC-28)."""

import json
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.review.spot_check import SpotCheckSample
from app.review.spot_check_store import draw_spot_check
from tests.integration.test_worker import NOW, at, config, ready, rows
from tests.support.builders import A80, A82, B85, B85_01, raw_output
from tests.support.database import Seed
from worker.runner import process_next

pytestmark = pytest.mark.integration


async def _draw(engine: AsyncEngine, seed: Seed, share: str) -> SpotCheckSample:
    async with engine.begin() as connection:
        return await draw_spot_check(
            connection,
            hackathon_id=seed.hackathon,
            share=Decimal(share),
            actor_id=str(seed.user),
            actor_role="ORGANIZER",
            now=NOW,
        )


async def _evaluated_hackathon(engine: AsyncEngine, *, agreeing: int) -> Seed:
    """One hackathon with some auto-finalized jobs and one job that went to review."""
    first = await ready(engine)
    await process_next(engine, config(raw_output(A80), raw_output(B85_01)), clock=at(NOW))
    for _ in range(agreeing):
        await ready(engine, like=first)
        await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    return first


async def test_tc28_a_share_of_the_auto_finalized_jobs_is_drawn_and_logged(
    engine: AsyncEngine,
) -> None:
    seed = await _evaluated_hackathon(engine, agreeing=4)
    sample = await _draw(engine, seed, "0.5")
    assert (sample.population, len(sample.selected)) == (4, 2)
    stored = await rows(
        engine,
        "SELECT s.job_id::text AS job, j.state, s.share, s.method FROM spot_checks s "
        "JOIN evaluation_jobs j ON j.id = s.job_id ORDER BY job",
    )
    assert [r["job"] for r in stored] == list(sample.selected)
    assert {(r["state"], r["share"], r["method"]) for r in stored} == {
        ("AUTO_FINALIZED", Decimal("0.5"), "secrets.SystemRandom")
    }
    (event,) = await rows(
        engine, "SELECT event_json FROM audit_logs WHERE event_json LIKE '%spot_check.drawn%'"
    )
    details = json.loads(event["event_json"])["details"]
    assert details == {
        "population": 4,
        "share": "0.5",
        "method": "secrets.SystemRandom",
        "selected": list(sample.selected),
    }


async def test_the_sample_cannot_be_drawn_again_until_it_looks_better(engine: AsyncEngine) -> None:
    seed = await _evaluated_hackathon(engine, agreeing=1)
    await _draw(engine, seed, "1")
    with pytest.raises(ValueError, match="already been drawn"):
        await _draw(engine, seed, "1")


async def test_a_hackathon_with_nothing_auto_finalized_has_an_empty_sample(
    engine: AsyncEngine,
) -> None:
    seed = await _evaluated_hackathon(engine, agreeing=0)
    assert (await _draw(engine, seed, "0.1")).selected == ()
    async with engine.connect() as connection:
        assert await connection.scalar(text("SELECT count(*) FROM spot_checks")) == 0
