"""The evaluation worker: claim a job, prepare it, evaluate it, store it (ADR-0002, NFR-02, NFR-04).

Each job uses short transactions, with the slow work between them:
1. claim the job;
2. read the files and the repository, build the package and freeze it (FR-06);
3. check the job, and reserve its estimated cost;
4. call the evaluators, then store the outputs, the decision, the new states and the audit event
   together (TC-25).

The claim is committed first, so a job that cannot be prepared never blocks the ones behind it. A
package is frozen once: a worker that takes the job over uses the same one. If the storage or
GitHub does not work, nothing is frozen and the job is postponed.

If saving fails, the same result is saved again: the evaluators are never called a second time for
a pair they have already scored (BR-09). If it still cannot be saved, the job goes to review
without a score. Only a worker that stops, or a database that stays away for longer than the
retries, loses a result. Nobody has seen that result, and the job is recovered when its lease
expires. The lease is longer than the slowest possible evaluation, so a job that is still running
is not taken over.

A job that cannot be evaluated always goes to manual review without a score. Evaluator calls are
retried only inside ``run_with_retries``.
"""

import asyncio
import contextlib
import logging
import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Final

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.audit.store import append_audit
from app.config import ModelPrice
from app.db.configuration import Configuration, load_configuration
from app.db.engine import describe_error, is_outage
from app.db.evidence import UnusableSubmissionError, load_sources, store_package
from app.db.jobs import (
    MAX_RECOVERIES,
    ClaimedJob,
    JobContext,
    LeaseLostError,
    claim_next_job,
    database_time,
    hackathon_spending,
    load_context,
    postpone_job,
    renew_lease,
    reserve_cost,
)
from app.db.results import record_result
from app.domain.states import SubmissionState
from app.evaluation.adapters import EvaluatorAdapter
from app.evaluation.budget import actual_cost, budget_allows, estimate_job_cost
from app.evaluation.orchestrator import EvaluationPolicy, evaluate
from app.evaluation.prompts import PROMPT_VERSION, prompt_length
from app.evaluation.results import (
    EvaluatorName,
    JobResult,
    blocked_by_budget,
    evaluated,
    not_verified,
    recovery_exhausted,
    unsupported,
    valid_output,
)
from app.evaluation.retry import RetryPolicy
from app.evaluation.routing import Route
from app.extensions.brief import Disagreement
from app.extensions.checks import ExtraChecks, extra_reasons
from app.intake.gather import STORAGE_SECONDS, NotReadyError, gather, may_be_our_fault
from app.intake.github import TOTAL_SECONDS
from app.intake.limits import MAX_FILES
from app.intake.sandbox import DEFAULT_TIMEOUT_SECONDS
from app.intake.storage import FileReader
from app.package.hashing import package_hash, rubric_fingerprint
from app.package.models import FrozenPackage
from app.verification.reasons import INJECTION_REASONS
from worker.briefing import BriefRequest, write_brief
from worker.building import BUILD_SECONDS, build_apart

SAVE_MARGIN: Final = timedelta(seconds=60)
# Far longer than one try to save a result can take, so nobody else takes the job meanwhile.
SAVE_LEASE: Final = timedelta(minutes=5)
# The longest that preparing a job can take: GitHub, then each file, then building the package.
PREPARATION_TIME: Final = SAVE_MARGIN + timedelta(
    seconds=TOTAL_SECONDS + MAX_FILES * (STORAGE_SECONDS + DEFAULT_TIMEOUT_SECONDS) + BUILD_SECONDS
)

type Clock = Callable[[AsyncConnection], Awaitable[datetime]]

logger = logging.getLogger("dual_lens.worker")


@dataclass(frozen=True, slots=True)
class WorkerConfig:
    evaluators: tuple[EvaluatorAdapter, EvaluatorAdapter]
    providers: tuple[str, str]
    storage: FileReader
    github: httpx.AsyncClient
    max_package_chars: int = 120_000
    policy: EvaluationPolicy = field(default_factory=EvaluationPolicy)
    prices: Mapping[str, ModelPrice] = field(default_factory=dict)
    auto_finalization_enabled: bool = False
    extra_checks: ExtraChecks = field(default_factory=ExtraChecks)
    advisor: EvaluatorAdapter | None = None  # writes the briefs for judges
    advisor_enabled: bool = False
    concurrency: int = 4
    poll_seconds: float = 2.0
    error_seconds: float = 15.0
    # Together well under SAVE_MARGIN, so the lease still holds at the last try.
    save_retry_seconds: tuple[float, ...] = (1, 2, 4, 8, 15)
    # How long a job waits each time the storage or GitHub does not work. After the last wait it
    # gets one more try. GitHub's limit lasts an hour.
    postpone: tuple[timedelta, ...] = (timedelta(minutes=5), timedelta(minutes=65))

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


def lease_for(policy: RetryPolicy) -> timedelta:
    """The longest an evaluation can take, plus time to save it. A and B run in parallel."""
    backoffs = sum(
        policy.backoff_base_seconds * 2**n + policy.backoff_jitter_seconds
        for n in range(policy.max_attempts - 1)
    )
    return timedelta(seconds=policy.max_attempts * policy.timeout_seconds + backoffs) + SAVE_MARGIN


def _read_package(context: JobContext) -> FrozenPackage | str:
    """Return the package, or the reason it cannot be used."""
    if context.package_json is None:
        return "the job has no package"
    if context.prompt_version != PROMPT_VERSION:
        return "the package was frozen for another prompt version"
    try:
        package = FrozenPackage.model_validate_json(context.package_json)
    except ValueError:
        return "the stored package cannot be read"
    if package_hash(package) != context.package_hash:
        return "the stored package does not match its hash"
    if rubric_fingerprint(package.rubric) != context.rubric_fingerprint:
        return "the stored package does not use the approved rubric"
    return package


def _check(
    job: ClaimedJob, context: JobContext, spent: Decimal | None, config: WorkerConfig
) -> _Approved | JobResult:
    """Decide whether the job may be sent. If not, return its final result."""
    if job.recoveries > MAX_RECOVERIES:
        return recovery_exhausted()
    if context.submission_state is SubmissionState.UNSUPPORTED:
        return unsupported(context.issues)
    package = _read_package(context)
    if isinstance(package, str):
        return not_verified(package, context.issues)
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


async def _audit(
    connection: AsyncConnection,
    job: ClaimedJob,
    *,
    action: str,
    now: datetime,
    details: Mapping[str, object],
) -> None:
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=None,
        actor_role="system",
        action=action,
        entity_type="evaluation_job",
        entity_id=str(job.id),
        details={"worker": job.worker_id, **details},
    )


async def _with_settings(engine: AsyncEngine, config: WorkerConfig) -> WorkerConfig:
    """What an administrator has changed counts for the whole next job (UC-13)."""
    policy = config.policy
    defaults = Configuration(
        auto_finalization_enabled=config.auto_finalization_enabled,
        criterion_gap_limit=policy.gap_limit,
        llm_max_attempts=policy.retry.max_attempts,
        advisor_enabled=config.advisor_enabled,
    )
    async with engine.connect() as connection:
        now = await load_configuration(connection, defaults, config.models)
    retry = replace(policy.retry, max_attempts=now.llm_max_attempts)
    return replace(
        config,
        auto_finalization_enabled=now.auto_finalization_enabled,
        extra_checks=now.extra_checks,
        advisor_enabled=now.advisor_enabled,
        policy=replace(policy, retry=retry, gap_limit=now.criterion_gap_limit),
    )


async def _claim(engine: AsyncEngine, config: WorkerConfig, clock: Clock) -> ClaimedJob | None:
    async with engine.begin() as connection:
        now = await clock(connection)
        job = await claim_next_job(
            connection,
            # Unique to this claim, so a job taken over can be told apart from this one.
            worker_id=f"worker-{secrets.token_hex(8)}",
            now=now,
            lease=max(PREPARATION_TIME, lease_for(config.policy.retry)),
        )
        if job is not None:
            details = {"recoveries": job.recoveries}
            await _audit(connection, job, action="job.claimed", now=now, details=details)
        return job


async def _read_and_store(
    engine: AsyncEngine, config: WorkerConfig, job: ClaimedJob, clock: Clock, *, last_try: bool
) -> JobResult | None:
    async with engine.connect() as connection:
        sources = await load_sources(connection, job)
    if sources is None:
        return None
    inputs = await gather(
        sources,
        storage=config.storage,
        github=config.github,
        max_chars=config.max_package_chars,
        last_try=last_try,
    )
    built = await build_apart(inputs)
    if built.package is None and may_be_our_fault(inputs):
        return not_verified("the evidence could not be read", built.issues)
    async with engine.begin() as connection:
        now = await clock(connection)
        until = now + lease_for(config.policy.retry)
        await store_package(connection, job, built, until=until, now=now)
    return None


async def _freeze(
    engine: AsyncEngine, config: WorkerConfig, job: ClaimedJob, clock: Clock
) -> JobResult | None:
    """Read the evidence and store the package. Return a result only if that is impossible."""
    if job.package_id is not None or job.recoveries > MAX_RECOVERIES:
        return None
    last_try = job.postponements >= len(config.postpone)
    try:
        return await _read_and_store(engine, config, job, clock, last_try=last_try)
    except UnusableSubmissionError as exc:
        return not_verified(str(exc))
    except LeaseLostError:
        raise
    except NotReadyError as exc:
        reason = str(exc)
    except Exception as exc:  # noqa: BLE001 - fail closed: a defect means review
        reason = describe_error(exc)
        if not is_outage(exc):
            return not_verified(f"the evidence could not be prepared: {reason}")
    if last_try:
        return not_verified(f"the evidence could not be read: {reason}")
    raise NotReadyError(reason)


async def _postpone(
    engine: AsyncEngine, config: WorkerConfig, job: ClaimedJob, clock: Clock, reason: str
) -> None:
    """Leave the job for later. Nothing was frozen."""
    wait = config.postpone[job.postponements]
    async with engine.begin() as connection:
        now = await clock(connection)
        await postpone_job(connection, job, until=now + wait, now=now)
        details = {"reason": reason, "seconds": int(wait.total_seconds())}
        await _audit(connection, job, action="job.postponed", now=now, details=details)
    logger.warning("job %s waits for %s: %s", job.id, wait, reason)


async def _prepare(
    engine: AsyncEngine,
    config: WorkerConfig,
    job: ClaimedJob,
    clock: Clock,
    refused: JobResult | None,
) -> tuple[JobContext, _Approved | JobResult]:
    """Check the job and reserve its cost, or return the result of a job that is not sent."""
    async with engine.begin() as connection:
        now = await clock(connection)
        await renew_lease(connection, job, until=now + lease_for(config.policy.retry), now=now)
        context = await load_context(connection, job)
        if refused is not None:
            return context, refused
        spent = await hackathon_spending(connection, context.hackathon_id)
        checked: _Approved | JobResult
        try:
            checked = _check(job, context, spent, config)
        except Exception as exc:  # noqa: BLE001 - fail closed: a defect means review
            note = f"the job could not be prepared: {describe_error(exc)}"
            checked = not_verified(note, context.issues)
        if isinstance(checked, _Approved):
            await reserve_cost(connection, job, checked.estimate)
            now = await clock(connection)
            details = {"estimate": checked.estimate}
            await _audit(connection, job, action="job.sent", now=now, details=details)
        return context, checked


async def _evaluate(
    approved: _Approved, config: WorkerConfig, issues: tuple[str, ...]
) -> tuple[JobResult, Decimal | None]:
    """Run both evaluators. Return the result and the correction to the reserved cost."""
    try:
        evaluation = await evaluate(approved.package, *config.evaluators, policy=config.policy)
        result = evaluated(
            evaluation,
            auto_finalization_enabled=config.auto_finalization_enabled,
            issues=issues,
            extra=extra_reasons(
                config.extra_checks,
                approved.package,
                valid_output(evaluation.run_a),
                valid_output(evaluation.run_b),
            ),
        )
        result = replace(result, extra_checks=config.extra_checks.names)
        cost = actual_cost(
            [
                (model, attempt.prompt_tokens, attempt.completion_tokens)
                for model, run in zip(config.models, (result.run_a, result.run_b), strict=True)
                for attempt in run.attempts
            ],
            prompt_chars=approved.prompt_chars,
            prices=config.prices,
        )
    except Exception as exc:  # noqa: BLE001 - fail closed: a defect means review
        unchanged = None if approved.estimate is None else Decimal(0)
        return not_verified(f"the evaluation failed: {describe_error(exc)}", issues), unchanged
    if cost is None or approved.estimate is None:
        return result, None
    return result, cost - approved.estimate


async def _run(engine: AsyncEngine, config: WorkerConfig, job: ClaimedJob, clock: Clock) -> None:
    try:
        refused = await _freeze(engine, config, job, clock)
    except NotReadyError as exc:
        await _postpone(engine, config, job, clock, str(exc))
        return
    context, checked = await _prepare(engine, config, job, clock, refused)
    if isinstance(checked, _Approved):
        result, cost_change = await _evaluate(checked, config, context.issues)
    else:
        result, cost_change = checked, Decimal(0)

    if await _save(engine, config, job, context, result, cost_change, clock) is not result:
        return
    if isinstance(checked, _Approved):
        await _brief(engine, config, job, context, checked.package, result, clock)


async def _brief(  # noqa: PLR0913, PLR0917 - one argument per fact about the finished job
    engine: AsyncEngine,
    config: WorkerConfig,
    job: ClaimedJob,
    context: JobContext,
    package: FrozenPackage,
    result: JobResult,
    clock: Clock,
) -> None:
    """Only for a judge, and only if there are two valid answers to retell.

    Never after a suspected injection: a text that tries to influence an AI would get a third one,
    and its answer would go straight to the judge.
    """
    a, b = valid_output(result.run_a), valid_output(result.run_b)
    is_for_judge = result.routing.route is Route.MANUAL_REVIEW
    is_suspicious = any(reason.code in INJECTION_REASONS for reason in result.routing.reasons)
    if not config.advisor_enabled or not is_for_judge or is_suspicious or a is None or b is None:
        return
    if config.advisor is None:
        logger.warning("job %s: no brief, because ADVISOR_MODEL is not set", job.id)
        return
    request = BriefRequest(
        job.id, context.hackathon_id, context.budget_cap, Disagreement(package, a, b)
    )
    await write_brief(engine, request, config.advisor, config.prices, clock)


async def _save(  # noqa: PLR0913, PLR0917 - one argument per fact about the finished job
    engine: AsyncEngine,
    config: WorkerConfig,
    job: ClaimedJob,
    context: JobContext,
    result: JobResult,
    cost_change: Decimal | None,
    clock: Clock,
) -> JobResult:
    """Return what was stored in the end: the result, or that it could not be stored."""

    async def save(final: JobResult) -> None:
        async with engine.begin() as connection:
            now = await clock(connection)
            await renew_lease(connection, job, until=now + SAVE_LEASE, now=now)
        async with engine.begin() as connection:
            await record_result(
                connection,
                job,
                context,
                final,
                evaluators=config.names,
                cost_change=cost_change,
                gap_limit=config.policy.gap_limit,
                now=await clock(connection),
            )
        logger.info("job %s: %s %s", job.id, final.path[-1].value, final.note)

    problem = ""
    for wait in (*config.save_retry_seconds, None):
        try:
            await save(result)
        except LeaseLostError:
            raise
        except Exception as exc:  # noqa: BLE001 - tried again, then sent for review unscored
            problem = describe_error(exc)
            logger.warning("job %s: the result was not saved: %s", job.id, problem)
        else:
            return result
        if wait is not None:
            await asyncio.sleep(wait)
    unsaved = not_verified(f"the result could not be stored: {problem}", context.issues)
    await save(unsaved)
    return unsaved


async def process_next(
    engine: AsyncEngine, config: WorkerConfig, *, clock: Clock = database_time
) -> bool:
    """Process one job from claim to stored result. Return False if no job was waiting."""
    config = await _with_settings(engine, config)
    job = await _claim(engine, config, clock)
    if job is None:
        return False
    try:
        await _run(engine, config, job, clock)
    except LeaseLostError:
        logger.warning("job %s was taken over by another worker; this result is dropped", job.id)
    except Exception as exc:
        logger.error("job %s stopped and will be recovered: %s", job.id, describe_error(exc))
        raise
    return True


async def _work(engine: AsyncEngine, config: WorkerConfig, stop: asyncio.Event) -> None:
    while not stop.is_set():
        wait = config.poll_seconds
        try:
            if await process_next(engine, config):
                continue
        except Exception as exc:  # noqa: BLE001 - the worker must outlive any one failure
            wait = config.error_seconds
            logger.error("worker pausing for %s s after %s", wait, describe_error(exc))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=wait)


async def run_worker(engine: AsyncEngine, config: WorkerConfig, stop: asyncio.Event) -> None:
    """Process jobs, at most ``concurrency`` at a time, until ``stop`` is set.

    Jobs already running are finished first.
    """
    logger.info("worker started, concurrency %s", config.concurrency)
    async with asyncio.TaskGroup() as group:
        for _ in range(config.concurrency):
            group.create_task(_work(engine, config, stop))
    logger.info("worker stopped")
