"""The evaluation worker: claim a job, evaluate it, store the result (ADR-0002, NFR-02, NFR-04).

Each job uses two short transactions, with the slow evaluator calls between them:
1. claim the job, check its budget and reserve the estimated cost;
2. store the outputs, the decision, the new states and the audit event together (TC-25).

If the worker stops in between, nothing was stored, and the job is recovered when its lease
expires. The lease is longer than the slowest possible evaluation, so a job that is still running
is not taken over.

A job that cannot be evaluated always goes to manual review without a score. Evaluator calls are
retried only inside ``run_with_retries``.
"""

import asyncio
import contextlib
import logging
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy.ext.asyncio import AsyncEngine

from app.audit.store import append_audit
from app.config import ModelPrice
from app.db.jobs import (
    MAX_RECOVERIES,
    ClaimedJob,
    JobContext,
    claim_next_job,
    hackathon_spending,
    load_context,
    reserve_cost,
)
from app.db.results import EvaluatorName, record_result
from app.domain.states import SubmissionState
from app.evaluation.adapters import EvaluatorAdapter
from app.evaluation.budget import actual_cost, budget_allows, estimate_job_cost
from app.evaluation.orchestrator import EvaluationPolicy, evaluate
from app.evaluation.prompts import PROMPT_VERSION, prompt_length
from app.evaluation.results import (
    JobResult,
    blocked_by_budget,
    evaluated,
    not_verified,
    recovery_exhausted,
    unsupported,
)
from app.evaluation.retry import RetryPolicy
from app.package.hashing import package_hash
from app.package.models import FrozenPackage

SAVE_MARGIN: Final = timedelta(seconds=60)

logger = logging.getLogger("dual_lens.worker")


@dataclass(frozen=True, slots=True)
class WorkerConfig:
    evaluators: tuple[EvaluatorAdapter, EvaluatorAdapter]
    providers: tuple[str, str]
    policy: EvaluationPolicy = field(default_factory=EvaluationPolicy)
    prices: Mapping[str, ModelPrice] = field(default_factory=dict)
    auto_finalization_enabled: bool = False
    concurrency: int = 4
    poll_seconds: float = 2.0

    @property
    def models(self) -> tuple[str, str]:
        a, b = self.evaluators
        return a.model, b.model

    @property
    def names(self) -> tuple[EvaluatorName, EvaluatorName]:
        (model_a, model_b), (provider_a, provider_b) = self.models, self.providers
        return EvaluatorName(model_a, provider_a), EvaluatorName(model_b, provider_b)


@dataclass(frozen=True, slots=True)
class _Approved:
    """A job that may be sent, with the cost reserved for it."""

    package: FrozenPackage
    prompt_chars: int
    estimate: Decimal | None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def lease_for(policy: RetryPolicy) -> timedelta:
    """The longest an evaluation can take, plus time to save it. A and B run in parallel."""
    backoffs = sum(
        policy.backoff_base_seconds * 2**n + policy.backoff_jitter_seconds
        for n in range(policy.max_attempts - 1)
    )
    return timedelta(seconds=policy.max_attempts * policy.timeout_seconds + backoffs) + SAVE_MARGIN


def describe_error(exc: Exception) -> str:
    """Type and SQLSTATE only: a database error's text can quote a row with student work."""
    sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
    return type(exc).__name__ + (f" (SQLSTATE {sqlstate})" if sqlstate else "")


def _read_package(context: JobContext) -> FrozenPackage | str:
    """Return the package, or the reason it cannot be used."""
    if context.prompt_version != PROMPT_VERSION:
        return "the package was frozen for another prompt version"
    try:
        package = FrozenPackage.model_validate_json(context.package_json)
    except ValueError:
        return "the stored package cannot be read"
    if package_hash(package) != context.package_hash:
        return "the stored package does not match its hash"
    return package


def _check(
    job: ClaimedJob, context: JobContext, spent: Decimal | None, config: WorkerConfig
) -> _Approved | JobResult:
    """Decide whether the job may be sent. If not, return its final result."""
    if job.recoveries > MAX_RECOVERIES:
        return recovery_exhausted()
    if context.submission_state is SubmissionState.UNSUPPORTED:
        return unsupported()
    package = _read_package(context)
    if isinstance(package, str):
        return not_verified(package)
    prompt_chars = prompt_length(package)
    estimate = estimate_job_cost(
        prompt_chars=prompt_chars,
        prices=config.prices,
        models=config.models,
        max_attempts=config.policy.retry.max_attempts,
    )
    budget = budget_allows(spent=spent, estimate=estimate, cap=context.budget_cap)
    if not budget.allowed:
        return blocked_by_budget(budget.reason)
    return _Approved(package, prompt_chars, estimate)


async def _evaluate(approved: _Approved, config: WorkerConfig) -> tuple[JobResult, Decimal | None]:
    """Run both evaluators. Return the result and the correction to the reserved cost."""
    try:
        evaluation = await evaluate(approved.package, *config.evaluators, policy=config.policy)
    except Exception as exc:  # noqa: BLE001 - fail closed: a defect means review, not a lost job
        logger.error("evaluation failed: %s", describe_error(exc))
        unchanged = None if approved.estimate is None else Decimal(0)
        return not_verified(f"evaluation failed: {describe_error(exc)}"), unchanged
    result = evaluated(evaluation, auto_finalization_enabled=config.auto_finalization_enabled)
    cost = actual_cost(
        [
            (model, attempt.prompt_tokens, attempt.completion_tokens)
            for model, run in zip(config.models, (result.run_a, result.run_b), strict=True)
            for attempt in run.attempts
        ],
        prompt_chars=approved.prompt_chars,
        prices=config.prices,
    )
    if cost is None or approved.estimate is None:
        return result, None
    return result, cost - approved.estimate


async def process_next(
    engine: AsyncEngine, config: WorkerConfig, *, clock: Callable[[], datetime] = _utc_now
) -> bool:
    """Process one job from claim to stored result. Return False if no job was waiting."""
    async with engine.begin() as connection:
        now = clock()
        job = await claim_next_job(
            connection,
            # Unique to this claim, so a job taken over can be told apart from this one.
            worker_id=f"worker-{secrets.token_hex(8)}",
            now=now,
            lease=lease_for(config.policy.retry),
        )
        if job is None:
            return False
        context = await load_context(connection, job)
        spent = await hackathon_spending(connection, context.hackathon_id)
        checked = _check(job, context, spent, config)
        approved = checked if isinstance(checked, _Approved) else None
        if approved is not None:
            await reserve_cost(connection, job, approved.estimate)
        await append_audit(
            connection,
            occurred_at=now,
            actor_id=None,
            actor_role="system",
            action="job.claimed",
            entity_type="evaluation_job",
            entity_id=str(job.id),
            details={
                "worker": job.worker_id,
                "recoveries": job.recoveries,
                "sent": approved is not None,
                "estimate": approved.estimate if approved else None,
            },
        )

    if isinstance(checked, _Approved):
        result, cost_change = await _evaluate(checked, config)
    else:
        result, cost_change = checked, Decimal(0)

    async with engine.begin() as connection:
        await record_result(
            connection,
            job,
            context,
            result,
            evaluators=config.names,
            cost_change=cost_change,
            gap_limit=config.policy.gap_limit,
            now=clock(),
        )
    logger.info("job %s: %s", job.id, result.path[-1].value)
    return True


async def _work(engine: AsyncEngine, config: WorkerConfig, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            if await process_next(engine, config):
                continue
        except Exception as exc:  # noqa: BLE001 - the job stays leased and is recovered later
            logger.error("job not stored: %s", describe_error(exc))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=config.poll_seconds)


async def run_worker(engine: AsyncEngine, config: WorkerConfig, stop: asyncio.Event) -> None:
    """Process jobs, at most ``concurrency`` at a time, until ``stop`` is set.

    Jobs already running are finished first.
    """
    logger.info("worker started, concurrency %s", config.concurrency)
    async with asyncio.TaskGroup() as group:
        for _ in range(config.concurrency):
            group.create_task(_work(engine, config, stop))
    logger.info("worker stopped")
