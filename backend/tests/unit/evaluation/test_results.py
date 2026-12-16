"""What one job produced: its state path, its route and its audit record (FR-11, FR-18, DEC-28)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.audit.chain import AuditEvent, canonical_event_json
from app.domain.states import JobState, SubmissionState
from app.evaluation.adapters import FixtureEvaluator, Scripted
from app.evaluation.orchestrator import EvaluationPolicy, evaluate
from app.evaluation.results import (
    JobResult,
    blocked_by_budget,
    evaluated,
    not_verified,
    recovery_exhausted,
    unsupported,
)
from app.evaluation.retry import RetryPolicy
from app.evaluation.routing import Route
from app.verification.outcomes import FailureKind
from tests.support.builders import A80, A82, B85, B85_01, raw_output, sample_package

FAST = EvaluationPolicy(retry=RetryPolicy(backoff_base_seconds=0, backoff_jitter_seconds=0))
T0 = datetime(2026, 12, 15, tzinfo=UTC)
J = JobState


async def _evaluated(a: Scripted, b: Scripted, *, enabled: bool = True) -> JobResult:
    evaluation = await evaluate(
        sample_package(),
        FixtureEvaluator("model-a", [a] * 3),
        FixtureEvaluator("model-b", [b] * 3),
        policy=FAST,
    )
    return evaluated(evaluation, auto_finalization_enabled=enabled, issues=())


async def test_an_agreeing_pair_is_verified_then_auto_finalized() -> None:
    result = await _evaluated(raw_output(A82), raw_output(B85))
    assert result.path == (J.A_DONE, J.B_DONE, J.VERIFIED, J.AUTO_FINALIZED)
    assert result.submission_state is SubmissionState.AUTO_FINALIZED
    assert result.routing.final_score == Decimal("83.5")


async def test_a_difference_above_five_is_verified_then_sent_for_review() -> None:
    result = await _evaluated(raw_output(A80), raw_output(B85_01))
    assert result.path == (J.A_DONE, J.B_DONE, J.VERIFIED, J.SENT_FOR_REVIEW)
    assert result.submission_state is SubmissionState.PENDING_HUMAN_REVIEW
    assert result.reasons == ("D_ABOVE_THRESHOLD",)


async def test_auto_finalization_switched_off_sends_an_agreeing_pair_for_review() -> None:
    result = await _evaluated(raw_output(A82), raw_output(B85), enabled=False)
    assert result.path[-1] is J.SENT_FOR_REVIEW
    assert result.reasons == ("AUTO_FINALIZATION_DISABLED",)
    assert result.routing.final_score is None


async def test_an_invalid_output_is_done_but_never_verified() -> None:
    result = await _evaluated("not json", raw_output(B85))
    assert result.path == (J.A_DONE, J.B_DONE, J.SENT_FOR_REVIEW)


async def test_a_failed_evaluator_is_recorded_as_failed() -> None:
    result = await _evaluated(raw_output(A82), FailureKind.TIMEOUT)
    assert result.path == (J.A_DONE, J.B_FAILED, J.SENT_FOR_REVIEW)
    assert result.reasons == ("EVALUATOR_B_FAILED:TIMEOUT",)


@pytest.mark.parametrize(
    ("result", "reasons"),
    [
        (blocked_by_budget("the job would exceed the cap"), ("BUDGET_CAP",)),
        (unsupported(()), ("UNSUPPORTED",)),
        (
            not_verified("a reason", ("F1:MISSING",)),
            ("VERIFICATION_MISSING", "EVIDENCE_INCOMPLETE:F1:MISSING"),
        ),
        (
            unsupported(("F1:ENCRYPTED",)),
            ("UNSUPPORTED", "EVIDENCE_INCOMPLETE:F1:ENCRYPTED"),
        ),
        (not_verified("ValueError"), ("VERIFICATION_MISSING",)),
        (
            recovery_exhausted(),
            (
                "VERIFICATION_MISSING",
                "EVALUATOR_A_FAILED:RECOVERY_EXHAUSTED",
                "EVALUATOR_B_FAILED:RECOVERY_EXHAUSTED",
            ),
        ),
    ],
)
def test_a_job_that_was_not_evaluated_goes_to_review_without_a_score(
    result: JobResult, reasons: tuple[str, ...]
) -> None:
    assert result.reasons == reasons
    assert result.routing.route is Route.MANUAL_REVIEW
    assert result.routing.final_score is None
    assert result.path == (J.A_FAILED, J.B_FAILED, J.SENT_FOR_REVIEW)
    assert result.submission_state is SubmissionState.PENDING_HUMAN_REVIEW


async def test_the_audit_record_traces_the_decision_but_holds_no_model_text() -> None:
    result = await _evaluated(raw_output(A82), raw_output(B85))
    details = result.audit_details()
    assert details["path"] == ["A_DONE", "B_DONE", "VERIFIED", "AUTO_FINALIZED"]
    assert details["final_score"] == Decimal("83.5")
    assert details["sa"] == Decimal(82)
    assert details["sb"] == Decimal(85)
    assert details["d"] == Decimal(3)
    assert details["evaluators"] == {
        "A": {"outcome": "COMPLETED", "status": "VALID", "failure": None, "attempts": ["OK"]},
        "B": {"outcome": "COMPLETED", "status": "VALID", "failure": None, "attempts": ["OK"]},
    }
    written = canonical_event_json(AuditEvent(1, T0, None, "system", "x", "job", "j", details))
    assert "The evidence shows this clearly" not in written


def test_the_audit_record_of_an_unsent_job_says_why() -> None:
    details = blocked_by_budget("the job would exceed the cap").audit_details()
    assert details["note"] == "the job would exceed the cap"
    assert details["sa"] is None
    assert details["evaluators"] == {
        "A": {"outcome": "MISSING", "status": None, "failure": None, "attempts": []},
        "B": {"outcome": "MISSING", "status": None, "failure": None, "attempts": []},
    }


async def test_incomplete_evidence_always_goes_to_a_judge() -> None:
    """Both evaluators can agree on a low score because neither saw the missing part (DEC-79)."""
    evaluation = await evaluate(
        sample_package(),
        FixtureEvaluator("model-a", [raw_output(A82)]),
        FixtureEvaluator("model-b", [raw_output(B85)]),
        policy=FAST,
    )
    issues = ("F2:CORRUPT", "TRUNCATED")
    result = evaluated(evaluation, auto_finalization_enabled=True, issues=issues)
    assert result.path[-1] is JobState.SENT_FOR_REVIEW
    assert result.reasons == ("EVIDENCE_INCOMPLETE:F2:CORRUPT", "EVIDENCE_INCOMPLETE:TRUNCATED")
    assert result.routing.final_score is None
