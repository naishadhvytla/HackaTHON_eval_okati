"""One evaluation job: a frozen package, two independent evaluators, one decision (FR-07, CU-3).

The messages are built once from the package and a fresh boundary. Each evaluator receives its
own copy, so neither can see, or change, what the other is sent (BR-02, BR-03, TC-07). The two
retry loops run in parallel in a task group. Their outcomes go to ``decide``, which holds the
only scoring logic. A valid pair is never re-run (BR-09).
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.evaluation.adapters import EvaluatorAdapter
from app.evaluation.prompts import PROMPT_VERSION, Message, build_messages, new_boundary
from app.evaluation.retry import EvaluatorRun, RetryPolicy, run_with_retries
from app.package.hashing import package_hash, rubric_fingerprint
from app.package.models import FrozenPackage
from app.verification.decide import VerificationResult, decide
from app.verification.scoring import DEFAULT_GAP_LIMIT


@dataclass(frozen=True, slots=True)
class EvaluationPolicy:
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    gap_limit: Decimal = DEFAULT_GAP_LIMIT


@dataclass(frozen=True, slots=True)
class JobEvaluation:
    """Everything Phase 3 stores for one job: what was sent, what came back, the decision."""

    package_hash: str
    rubric_fingerprint: str
    prompt_version: str
    boundary: str
    messages: tuple[Message, ...]
    run_a: EvaluatorRun
    run_b: EvaluatorRun
    verification: VerificationResult


def _copy(messages: list[Message]) -> list[Message]:
    return [dict(message) for message in messages]


async def evaluate(  # noqa: PLR0913 - test seams for sleep, jitter and clock
    package: FrozenPackage,
    evaluator_a: EvaluatorAdapter,
    evaluator_b: EvaluatorAdapter,
    *,
    policy: EvaluationPolicy,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = time.perf_counter,
) -> JobEvaluation:
    """Run both evaluators on the same package and decide (AUTO_FINALIZED or MANUAL_REVIEW)."""
    if package.prompt_version != PROMPT_VERSION:
        msg = (
            f"package was frozen for prompt version {package.prompt_version!r}, "
            f"but this build uses {PROMPT_VERSION!r}"
        )
        raise ValueError(msg)
    boundary = new_boundary()
    messages = build_messages(package, boundary)

    def run(adapter: EvaluatorAdapter) -> Coroutine[Any, Any, EvaluatorRun]:
        return run_with_retries(
            adapter,
            _copy(messages),
            rubric=package.rubric,
            evidence_ids=package.evidence_ids,
            policy=policy.retry,
            sleep=sleep,
            clock=clock,
        )

    # A TaskGroup cancels the sibling if one run is cancelled, so no evaluator is left orphaned.
    # run_with_retries itself never raises for adapter failures.
    async with asyncio.TaskGroup() as group:
        task_a = group.create_task(run(evaluator_a))
        task_b = group.create_task(run(evaluator_b))
    run_a, run_b = task_a.result(), task_b.result()
    verification = decide(
        run_a.outcome,
        run_b.outcome,
        package.rubric,
        prescan_flags=package.prescan_flags,
        gap_limit=policy.gap_limit,
    )
    return JobEvaluation(
        package_hash=package_hash(package),
        rubric_fingerprint=rubric_fingerprint(package.rubric),
        prompt_version=PROMPT_VERSION,
        boundary=boundary,
        messages=tuple(messages),
        run_a=run_a,
        run_b=run_b,
        verification=verification,
    )
