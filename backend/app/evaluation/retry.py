"""The retry loop for one evaluator (FR-07, BR-09, BD-06, DEC-18, DEC-19).

Retried:
- transient failures: TIMEOUT, RATE_LIMITED, TRANSPORT, PROVIDER_ERROR;
- gate-1 failures (the output does not parse or does not match the schema).

Never retried:
- CLIENT_ERROR;
- an output that parses but fails any of gates 2 to 7. It is INVALID at once, so a valid output
  is never re-run (no score shopping).

Any unexpected exception from an adapter is recorded as a PROVIDER_ERROR attempt rather than
escaping, so the job always reaches a decision (fail closed). Cancellation still propagates.

Each attempt runs under a hard timeout. Backoff is exponential with jitter. Every attempt is
recorded with its raw output, and logged without any content.
"""

import asyncio
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from app.evaluation.adapters import CallResult, EvaluatorAdapter, EvaluatorCallError
from app.evaluation.prompts import Message
from app.verification.gates import validate_output
from app.verification.models import Rubric
from app.verification.outcomes import Completed, EvaluatorOutcome, Failed, FailureKind
from app.verification.reasons import GateStatus

MAX_ATTEMPTS: Final = 3
MAX_TIMEOUT_SECONDS: Final = 120.0

logger = logging.getLogger("dual_lens.evaluation")
_system_random = secrets.SystemRandom()


class AttemptOutcome(StrEnum):
    """What one attempt produced. Failure values equal the matching ``FailureKind``."""

    OK = "OK"
    SCHEMA_INVALID = "SCHEMA_INVALID"
    TIMEOUT = "TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    TRANSPORT = "TRANSPORT"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    CLIENT_ERROR = "CLIENT_ERROR"


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = MAX_ATTEMPTS
    timeout_seconds: float = MAX_TIMEOUT_SECONDS
    backoff_base_seconds: float = 1.0
    backoff_jitter_seconds: float = 0.5

    def __post_init__(self) -> None:
        if not 1 <= self.max_attempts <= MAX_ATTEMPTS:
            msg = f"retry policy allows 1 to {MAX_ATTEMPTS} attempts"
            raise ValueError(msg)
        if not 0 < self.timeout_seconds <= MAX_TIMEOUT_SECONDS:
            msg = f"retry policy timeout must be above 0 and at most {MAX_TIMEOUT_SECONDS} s"
            raise ValueError(msg)
        if self.backoff_base_seconds < 0 or self.backoff_jitter_seconds < 0:
            msg = "retry policy backoff cannot be negative"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class AttemptRecord:
    """One attempt, as stored for audit. ``raw_text`` is the unchanged output, if any."""

    attempt: int
    outcome: AttemptOutcome
    latency_ms: int
    detail: str = ""
    raw_text: str | None = None
    reported_model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    mode: str | None = None
    fell_back: bool = False
    fallback_detail: str = ""
    finish_reason: str | None = None


@dataclass(frozen=True, slots=True)
class EvaluatorRun:
    outcome: EvaluatorOutcome
    attempts: tuple[AttemptRecord, ...]


async def _attempt(
    adapter: EvaluatorAdapter, messages: list[Message], timeout_seconds: float
) -> CallResult | EvaluatorCallError:
    """One call. Every failure comes back as an ``EvaluatorCallError``; nothing escapes."""
    try:
        async with asyncio.timeout(timeout_seconds):
            return await adapter.call(messages)
    except EvaluatorCallError as exc:
        return exc
    except TimeoutError:
        return EvaluatorCallError(FailureKind.TIMEOUT, "local timeout")
    except Exception as exc:  # noqa: BLE001 - fail closed: a buggy adapter is a recorded failure
        return EvaluatorCallError(FailureKind.PROVIDER_ERROR, f"unexpected {type(exc).__name__}")


async def run_with_retries(  # noqa: PLR0913 - every dependency is injected for testing
    adapter: EvaluatorAdapter,
    messages: list[Message],
    *,
    rubric: Rubric,
    evidence_ids: frozenset[str],
    policy: RetryPolicy,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    jitter: Callable[[], float] = _system_random.random,
    clock: Callable[[], float] = time.perf_counter,
) -> EvaluatorRun:
    """Call one evaluator until it returns a parseable output or the attempts run out."""
    attempts: list[AttemptRecord] = []
    last: EvaluatorOutcome = Failed(FailureKind.TRANSPORT, "no attempt made")
    for number in range(1, policy.max_attempts + 1):
        started = clock()
        result = await _attempt(adapter, messages, policy.timeout_seconds)
        latency = round((clock() - started) * 1000)
        if isinstance(result, EvaluatorCallError):
            record = AttemptRecord(
                number, AttemptOutcome(result.kind.value), latency, result.detail
            )
            last = Failed(result.kind, f"{number} attempts; last: {result.detail}")
            stop = result.kind is FailureKind.CLIENT_ERROR
        else:
            validation = validate_output(result.raw_text, rubric, evidence_ids)
            schema_failed = validation.gates[0].status is GateStatus.FAILED
            record = AttemptRecord(
                attempt=number,
                outcome=AttemptOutcome.SCHEMA_INVALID if schema_failed else AttemptOutcome.OK,
                latency_ms=latency,
                raw_text=result.raw_text,
                reported_model=result.reported_model,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                mode=result.mode,
                fell_back=result.fell_back,
                fallback_detail=result.fallback_detail,
                finish_reason=result.finish_reason,
            )
            last = Completed(validation)
            stop = not schema_failed
        attempts.append(record)
        _log(adapter.model, record)
        if stop:
            break
        if number < policy.max_attempts:
            backoff = policy.backoff_base_seconds * 2 ** (number - 1)
            await sleep(backoff + policy.backoff_jitter_seconds * jitter())
    return EvaluatorRun(outcome=last, attempts=tuple(attempts))


def _log(model: str, record: AttemptRecord) -> None:
    """One structured line per attempt. No prompt or output text is ever logged."""
    logger.info(
        "evaluator attempt %s: %s",
        record.attempt,
        record.outcome.value,
        extra={
            "model": model,
            "attempt": record.attempt,
            "outcome": record.outcome.value,
            "latency_ms": record.latency_ms,
            "detail": record.detail,
            "reported_model": record.reported_model,
            "fallback_detail": record.fallback_detail,
            "finish_reason": record.finish_reason,
        },
    )
