"""Benchmark runs for tests that need automatic finalization, or that test the approval."""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.evaluation.prompts import PROMPT_VERSION


async def add_run(
    engine: AsyncEngine,
    models: tuple[str, str] = ("a", "b"),
    *,
    meets: bool = True,
    prompt_version: str = PROMPT_VERSION,
) -> uuid.UUID:
    async with engine.begin() as connection:
        run = await connection.scalar(
            text(
                "INSERT INTO benchmark_runs "
                "(model_a, model_b, prompt_version, gold_set, metrics, meets_all) "
                "VALUES (:a, :b, :prompt, repeat('f', 64), '{}', :meets) RETURNING id"
            ),
            {"a": models[0], "b": models[1], "prompt": prompt_version, "meets": meets},
        )
    assert isinstance(run, uuid.UUID)
    return run


async def approve(engine: AsyncEngine, run: uuid.UUID, justification: str | None = None) -> None:
    """Approved by somebody who exists for this only."""
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "WITH somebody AS (INSERT INTO users (id, email) "
                "VALUES (gen_random_uuid(), 'benchmark-' || gen_random_uuid() || '@example.test') "
                "RETURNING id) "
                "INSERT INTO benchmark_approvals (run_id, approved_by, justification) "
                "SELECT :run, id, :why FROM somebody"
            ),
            {"run": run, "why": justification},
        )


async def add_accepted(engine: AsyncEngine, models: tuple[str, str] = ("a", "b")) -> None:
    await approve(engine, await add_run(engine, models))
