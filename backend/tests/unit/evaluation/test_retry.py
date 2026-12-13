"""The retry loop: transient and gate-1 failures only, at most 3 attempts, all logged (BR-09)."""

import asyncio
import logging
from collections.abc import Sequence

import pytest

from app.evaluation.adapters import CallResult, FixtureEvaluator, Scripted
from app.evaluation.prompts import Message, build_messages, new_boundary
from app.evaluation.retry import AttemptOutcome, EvaluatorRun, RetryPolicy, run_with_retries
from app.verification.outcomes import Completed, Failed, FailureKind
from tests.support.builders import A82, EVIDENCE_IDS, raw_output, sample_package, sample_rubric

RUBRIC = sample_rubric()
MESSAGES = build_messages(sample_package(), new_boundary())
VALID = raw_output(A82)
GATE_3_INVALID = raw_output({k: v for k, v in A82.items() if k != "C6"})
MALFORMED = '{"rubric_version": '


class Harness:
    def __init__(self) -> None:
        self.sleeps: list[float] = []
        self.now = 0.0

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)

    def clock(self) -> float:
        self.now += 0.25
        return self.now


async def run(
    script: Sequence[Scripted], policy: RetryPolicy | None = None
) -> tuple[EvaluatorRun, Harness, FixtureEvaluator]:
    harness = Harness()
    fixture = FixtureEvaluator("fixture-a", script)
    result = await run_with_retries(
        fixture,
        MESSAGES,
        rubric=RUBRIC,
        evidence_ids=EVIDENCE_IDS,
        policy=policy or RetryPolicy(),
        sleep=harness.sleep,
        jitter=lambda: 0.5,
        clock=harness.clock,
    )
    return result, harness, fixture


def outcomes(result: EvaluatorRun) -> list[str]:
    return [a.outcome for a in result.attempts]


async def test_valid_output_on_the_first_attempt_is_not_retried() -> None:
    result, harness, fixture = await run([VALID])
    assert isinstance(result.outcome, Completed)
    assert result.outcome.validation.is_valid
    assert outcomes(result) == ["OK"]
    assert harness.sleeps == []
    assert len(fixture.calls) == 1


async def test_tc16_timeout_after_all_attempts_fails_with_every_attempt_logged() -> None:
    result, harness, _ = await run([FailureKind.TIMEOUT] * 3)
    assert result.outcome == Failed(FailureKind.TIMEOUT, "3 attempts; last: fixture")
    assert outcomes(result) == ["TIMEOUT", "TIMEOUT", "TIMEOUT"]
    assert [a.detail for a in result.attempts] == ["fixture"] * 3
    assert [a.attempt for a in result.attempts] == [1, 2, 3]
    # Backoff is base * 2^(n-1) + jitter_max * 0.5; there is no sleep after the last attempt.
    assert harness.sleeps == [1.25, 2.25]


@pytest.mark.parametrize(
    "kind",
    [
        FailureKind.RATE_LIMITED,
        FailureKind.TRANSPORT,
        FailureKind.PROVIDER_ERROR,
        FailureKind.TIMEOUT,
    ],
)
async def test_transient_failure_then_success_recovers(kind: FailureKind) -> None:
    result, _, _ = await run([kind, VALID])
    assert isinstance(result.outcome, Completed)
    assert result.outcome.validation.is_valid
    assert outcomes(result) == [kind.value, "OK"]


async def test_client_error_is_never_retried() -> None:
    result, harness, fixture = await run([FailureKind.CLIENT_ERROR, VALID])
    assert result.outcome == Failed(FailureKind.CLIENT_ERROR, "1 attempts; last: fixture")
    assert harness.sleeps == []
    assert len(fixture.calls) == 1


async def test_schema_failure_is_retried_then_recovers() -> None:
    result, _, _ = await run([MALFORMED, VALID])
    assert isinstance(result.outcome, Completed)
    assert result.outcome.validation.is_valid
    assert outcomes(result) == ["SCHEMA_INVALID", "OK"]


async def test_schema_failure_every_time_ends_invalid_with_the_raw_text_kept() -> None:
    result, _, _ = await run([MALFORMED] * 3)
    assert isinstance(result.outcome, Completed)
    assert not result.outcome.validation.is_valid
    assert result.outcome.validation.raw == MALFORMED
    assert outcomes(result) == ["SCHEMA_INVALID"] * 3


async def test_gate_2_to_7_failure_is_never_retried() -> None:
    # DEC-19: an output that parses but fails a later gate is INVALID at once.
    result, harness, fixture = await run([GATE_3_INVALID, VALID])
    assert isinstance(result.outcome, Completed)
    assert not result.outcome.validation.is_valid
    assert outcomes(result) == ["OK"]
    assert len(fixture.calls) == 1
    assert harness.sleeps == []


async def test_last_attempt_decides_between_failed_and_invalid() -> None:
    result, _, _ = await run([MALFORMED, MALFORMED, FailureKind.TRANSPORT])
    assert result.outcome == Failed(FailureKind.TRANSPORT, "3 attempts; last: fixture")


async def test_single_attempt_policy_never_retries() -> None:
    result, harness, _ = await run([FailureKind.TIMEOUT, VALID], RetryPolicy(max_attempts=1))
    assert result.outcome == Failed(FailureKind.TIMEOUT, "1 attempts; last: fixture")
    assert harness.sleeps == []


async def test_attempts_record_latency_tokens_model_and_mode() -> None:
    result, _, _ = await run([VALID])
    record = result.attempts[0]
    assert record.latency_ms == 250
    assert record.reported_model == "fixture-a"
    assert (record.prompt_tokens, record.completion_tokens) == (0, 0)
    assert record.mode == "json_schema"
    assert record.fell_back is False


class Hanging:
    model = "hanging"

    async def call(self, messages: list[Message]) -> CallResult:
        await asyncio.sleep(10)
        msg = "never reached"
        raise AssertionError(msg)


async def test_hard_timeout_cancels_a_call_that_hangs() -> None:
    harness = Harness()
    result = await run_with_retries(
        Hanging(),
        MESSAGES,
        rubric=RUBRIC,
        evidence_ids=EVIDENCE_IDS,
        policy=RetryPolicy(max_attempts=1, timeout_seconds=0.05),
        sleep=harness.sleep,
        jitter=lambda: 0.0,
        clock=harness.clock,
    )
    assert result.outcome == Failed(FailureKind.TIMEOUT, "1 attempts; last: local timeout")


@pytest.mark.parametrize(
    "bad",
    [
        {"max_attempts": 0},
        {"max_attempts": 4},
        {"timeout_seconds": 0},
        {"timeout_seconds": 121},
        {"backoff_base_seconds": -1},
        {"backoff_jitter_seconds": -1},
    ],
)
def test_policy_refuses_values_outside_the_srs_limits(bad: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="retry policy"):
        RetryPolicy(**bad)  # type: ignore[arg-type]


class Exploding:
    model = "exploding"

    def __init__(self) -> None:
        self.calls = 0

    async def call(self, messages: list[Message]) -> CallResult:
        self.calls += 1
        msg = "adapter bug"
        raise RuntimeError(msg)


async def test_an_unexpected_adapter_exception_becomes_a_recorded_failure() -> None:
    harness = Harness()
    adapter = Exploding()
    result = await run_with_retries(
        adapter,
        MESSAGES,
        rubric=RUBRIC,
        evidence_ids=EVIDENCE_IDS,
        policy=RetryPolicy(),
        sleep=harness.sleep,
        jitter=lambda: 0.0,
        clock=harness.clock,
    )
    assert result.outcome == Failed(
        FailureKind.PROVIDER_ERROR, "3 attempts; last: unexpected RuntimeError"
    )
    assert adapter.calls == 3
    assert outcomes(result) == ["PROVIDER_ERROR"] * 3


async def test_attempts_keep_the_raw_text_of_every_output() -> None:
    result, _, _ = await run([MALFORMED, VALID])
    assert [a.raw_text for a in result.attempts] == [MALFORMED, VALID]
    assert result.attempts[0].outcome is AttemptOutcome.SCHEMA_INVALID


async def test_every_attempt_is_logged_without_any_content(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="dual_lens.evaluation")
    await run([FailureKind.RATE_LIMITED, MALFORMED, VALID])
    records = [r for r in caplog.records if r.name == "dual_lens.evaluation"]
    assert [r.__dict__["outcome"] for r in records] == ["RATE_LIMITED", "SCHEMA_INVALID", "OK"]
    for record in records:
        text = record.getMessage() + repr(record.__dict__)
        assert VALID not in text
        assert MALFORMED not in text
