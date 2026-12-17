"""Benchmark runs, and who has approved them (SRS section 12, DEC-07, DEC-119).

A run and its approval never change. An approval counts only for exactly the two models and the
prompt of its run, because the numbers say nothing about any other.
"""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.models import benchmark_approvals, benchmark_runs
from app.domain.refusals import NoAccessError, RefusedError
from app.domain.roles import Role
from app.evaluation.prompts import PROMPT_VERSION
from app.reports.benchmark import Measured

runs = benchmark_runs.c
approvals = benchmark_approvals.c


async def record_run(  # noqa: PLR0913 - what identifies the run
    connection: AsyncConnection,
    measured: Measured,
    *,
    models: tuple[str, str],
    prompt_version: str,
    gold_set: str,
    now: datetime,
) -> uuid.UUID:
    """Only ``scripts.gold_benchmark`` calls this, right after a complete run with real models."""
    if not measured.is_live:
        msg = "only a run with the real models can be stored"
        raise ValueError(msg)
    run = uuid.uuid4()
    meets_all = measured.can_be_accepted
    await connection.execute(
        insert(benchmark_runs)
        .values(
            id=run,
            model_a=models[0],
            model_b=models[1],
            prompt_version=prompt_version,
            gold_set=gold_set,
            metrics=measured.to_json(),
            meets_all=meets_all,
        )
        .inline()
    )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=None,
        actor_role="system",
        action="benchmark.recorded",
        entity_type="benchmark",
        entity_id=str(run),
        details={
            "models": list(models),
            "prompt_version": prompt_version,
            "gold_set": gold_set,
            "meets_all": meets_all,
        },
    )
    return run


async def is_benchmarked(connection: AsyncConnection, models: tuple[str, str]) -> bool:
    """Whether the evaluators may score without a judge, as far as their quality goes."""
    found = await connection.execute(
        select(runs.id)
        .join(benchmark_approvals, approvals.run_id == runs.id)
        .where(runs.model_a == models[0], runs.model_b == models[1])
        .where(runs.prompt_version == PROMPT_VERSION)
        .limit(1)
    )
    return found.first() is not None


async def list_runs(connection: AsyncConnection) -> Sequence[Any]:
    """The latest first, each with its approval if there is one."""
    found = await connection.execute(
        select(benchmark_runs, approvals.justification, approvals.approved_at)
        .outerjoin(benchmark_approvals, approvals.run_id == runs.id)
        .order_by(runs.created_at.desc(), runs.id)
    )
    return found.all()


async def approve_run(
    connection: AsyncConnection,
    run: uuid.UUID,
    *,
    justification: str | None,
    administrator_id: uuid.UUID,
    now: datetime,
) -> None:
    """Accept a run that meets everything, or approve an exception with a written reason."""
    found = await connection.execute(
        select(runs.meets_all, approvals.id.label("approval"))
        .outerjoin(benchmark_approvals, approvals.run_id == runs.id)
        .where(runs.id == run)
    )
    row = found.one_or_none()
    if row is None:
        raise NoAccessError
    if row.approval is not None:
        msg = "This run is approved already."
        raise RefusedError(msg)
    if row.meets_all and justification is not None:
        msg = "This run meets all targets, so it needs no exception. Accept it without a reason."
        raise RefusedError(msg)
    if not row.meets_all and justification is None:
        msg = "This run does not meet all targets. An exception needs a written reason."
        raise RefusedError(msg)
    await connection.execute(
        insert(benchmark_approvals)
        .values(run_id=run, approved_by=administrator_id, justification=justification)
        .inline()
    )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(administrator_id),
        actor_role=Role.ADMINISTRATOR.value,
        action="benchmark.accepted" if row.meets_all else "benchmark.exception_approved",
        entity_type="benchmark",
        entity_id=str(run),
        details={"meets_all": row.meets_all},  # the reason is in the approval: it may have names
    )
