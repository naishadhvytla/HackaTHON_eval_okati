"""The retry loop for one evaluator (FR-07, BR-09, BD-06, DEC-18, DEC-19).

Retried:
- transient failures: TIMEOUT, RATE_LIMITED, TRANSPORT and PROVIDER_ERROR;
- gate-1 failures, where the output does not parse or does not match the schema.

Never retried:
- CLIENT_ERROR;
- an output that parses but fails any of gates 2 to 7. It is INVALID at once.

So a valid output is never re-run: there is no score shopping.

Each attempt runs under a hard timeout. Backoff is exponential with jitter. Every attempt is
recorded with its outcome, latency, tokens, reported model and response mode.
"""

import asyncio
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final

from app.evaluation.adapters import EvaluatorAdapter, EvaluatorCallError
from app.evaluation.prompts import Message
from app.verification.gates import validate_output
from app.verification.models import Rubric
from app.verification.outcomes import Completed, EvaluatorOutcome, Failed, FailureKind
from app.verification.reasons import GateStatus

MAX_ATTEMPTS: Final = 3
MAX_TIMEOUT_SECONDS: Final = 120.0
OK: Final = "OK"
SCHEMA_INVALID: Final = "SCHEMA_INVALID"

_system_random = secrets.SystemRandom()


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
    attempt: int
    outcome: str  # OK, SCHEMA_INVALID, or a FailureKind value
    latency_ms: int
    reported_model: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    mode: str | None = None
    fell_back: bool = False


@dataclass(frozen=True, slots=True)
class EvaluatorRun:
    outcome: EvaluatorOutcome
    attempts: tuple[AttemptRecord, ...]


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
        try:
            async with asyncio.timeout(policy.timeout_seconds):
                result = await adapter.call(messages)
        except (EvaluatorCallError, TimeoutError) as exc:
            kind = exc.kind if isinstance(exc, EvaluatorCallError) else FailureKind.TIMEOUT
            attempts.append(AttemptRecord(number, kind.value, _ms(clock() - started)))
            last = Failed(kind, f"{number} attempts")
            if kind is FailureKind.CLIENT_ERROR:
                break
        else:
            validation = validate_output(result.raw_text, rubric, evidence_ids)
            schema_failed = validation.gates[0].status is GateStatus.FAILED
            attempts.append(
                AttemptRecord(
                    attempt=number,
                    outcome=SCHEMA_INVALID if schema_failed else OK,
                    latency_ms=_ms(clock() - started),
                    reported_model=result.reported_model,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    mode=result.mode,
                    fell_back=result.fell_back,
                )
            )
            last = Completed(validation)
            if not schema_failed:
                break
        if number < policy.max_attempts:
            backoff = policy.backoff_base_seconds * 2 ** (number - 1)
            await sleep(backoff + policy.backoff_jitter_seconds * jitter())
    return EvaluatorRun(outcome=last, attempts=tuple(attempts))


def _ms(seconds: float) -> int:
    return round(seconds * 1000)
