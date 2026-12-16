"""Helpers for tests that run the worker against the test database, with scripted evaluators."""

import json
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.audit.store import append_audit
from app.config import ModelPrice
from app.evaluation.adapters import CallResult, FixtureEvaluator, Scripted
from app.evaluation.orchestrator import EvaluationPolicy
from app.evaluation.prompts import Message
from app.evaluation.retry import RetryPolicy
from app.evaluation.start import start_evaluation
from tests.support.builders import sample_package
from tests.support.database import Seed, seed_ready
from worker.runner import WorkerConfig

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
FAST = EvaluationPolicy(retry=RetryPolicy(backoff_base_seconds=0, backoff_jitter_seconds=0))
PRICES = {
    "model-a": ModelPrice(input=Decimal(3), output=Decimal(15)),
    "model-b": ModelPrice(input=Decimal(1), output=Decimal(4)),
}


def at(moment: datetime) -> Callable[[AsyncConnection], Awaitable[datetime]]:
    """A database clock that always shows ``moment``."""

    async def clock(_: AsyncConnection) -> datetime:
        return moment

    return clock


def _no_github(request: httpx.Request) -> httpx.Response:
    msg = f"nothing should be fetched, but {request.url} was"
    raise AssertionError(msg)


def config(a: Scripted, b: Scripted, *more_b: Scripted, **options: Any) -> WorkerConfig:
    """Evaluator A repeats one response. B plays a script and repeats its last response."""
    script_b = [b, *more_b]
    defaults: dict[str, Any] = {
        "evaluators": (
            FixtureEvaluator("model-a", [a] * 3),
            FixtureEvaluator("model-b", script_b + [script_b[-1]] * 3),
        ),
        "providers": ("provider-a", "provider-b"),
        "auto_finalization_enabled": True,
        "policy": FAST,
        "storage": NoFiles(),
        "github": httpx.AsyncClient(transport=httpx.MockTransport(_no_github)),
        "save_retry_seconds": (0, 0),
        "poll_seconds": 0.01,
        "error_seconds": 0.01,
    }
    return WorkerConfig(**(defaults | options))


def calls(worker: WorkerConfig) -> list[int]:
    return [len(e.calls) for e in worker.evaluators if isinstance(e, FixtureEvaluator)]


@dataclass
class Evaluator:
    """Always gives the same answer. ``before`` runs first, while the job is being evaluated."""

    model: str
    raw: str
    before: Callable[[], Awaitable[object]] | None = None
    tokens: tuple[int, int] = (0, 0)
    reported_model: str = "reported"
    calls: list[list[Message]] = field(default_factory=list)

    async def call(self, messages: list[Message]) -> CallResult:
        self.calls.append(messages)
        if self.before is not None:
            await self.before()
        return CallResult(
            raw_text=self.raw,
            reported_model=self.reported_model,
            prompt_tokens=self.tokens[0],
            completion_tokens=self.tokens[1],
            mode="json_schema",
            finish_reason="stop",
        )


class NoFiles:
    """Storage that holds nothing. The worker must not need it for a package that is frozen."""

    async def read(self, path: str) -> bytes | None:
        msg = f"nothing should be read, but {path} was"
        raise AssertionError(msg)


async def start(engine: AsyncEngine, seed: Seed) -> tuple[uuid.UUID, bool]:
    """Start the evaluation, as an organizer does. The worker still has to freeze the package."""
    async with engine.begin() as connection:
        return await start_evaluation(
            connection,
            submission_id=seed.submission,
            actor_id=str(seed.user),
            actor_role="ORGANIZER",
            now=NOW,
        )


async def use_package(engine: AsyncEngine, seed: Seed) -> None:
    """Give the job the seeded package, as if the worker had already frozen it."""
    await change(
        engine,
        "UPDATE evaluation_jobs SET package_id = :p WHERE submission_id = :s",
        p=seed.package,
        s=seed.submission,
    )


async def ready(engine: AsyncEngine, *, like: Seed | None = None, **package: Any) -> Seed:
    """Seed one submission, start its evaluation and give it a frozen package."""
    async with engine.begin() as connection:
        seed = await seed_ready(connection, sample_package(**package), like=like)
    await start(engine, seed)
    await use_package(engine, seed)
    return seed


async def rows(engine: AsyncEngine, sql: str, **params: object) -> list[Mapping[str, Any]]:
    async with engine.connect() as connection:
        return [dict(r) for r in (await connection.execute(text(sql), params)).mappings()]


async def change(engine: AsyncEngine, sql: str, **params: object) -> None:
    async with engine.begin() as connection:
        await connection.execute(text(sql), params)


async def outcome(engine: AsyncEngine) -> tuple[str, str, list[str]]:
    """(job state, submission state, reasons) of the only finished job."""
    (row,) = await rows(
        engine,
        "SELECT j.state, s.state AS submission, v.reasons FROM evaluation_jobs j "
        "JOIN submissions s ON s.id = j.submission_id "
        "JOIN verification_results v ON v.job_id = j.id",
    )
    return row["state"], row["submission"], row["reasons"]


async def events(engine: AsyncEngine, action: str | None = None) -> list[dict[str, Any]]:
    """The audit events in order, or only those with one action."""
    stored = await rows(engine, "SELECT event_json FROM audit_logs ORDER BY sequence")
    parsed: list[dict[str, Any]] = [json.loads(row["event_json"]) for row in stored]
    return [event for event in parsed if action in (None, event["action"])]


async def append_event(engine: AsyncEngine, n: int) -> None:
    """Append one synthetic audit event in its own transaction."""
    async with engine.begin() as connection:
        await append_audit(
            connection,
            occurred_at=NOW + timedelta(minutes=n),
            actor_id=None,
            actor_role="system",
            action="test.event",
            entity_type="job",
            entity_id=f"job-{n}",
            details={"n": n},
        )
