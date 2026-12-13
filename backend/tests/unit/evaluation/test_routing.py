"""Monotone, escalate-only routing (FR-05, FR-11, BD-14, DEC-07, DEC-24)."""

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

import pytest

from app.evaluation.routing import Route, RoutingDecision, route
from app.verification.decide import Decision, VerificationResult, decide
from app.verification.reasons import Reason, ReasonCode
from tests.support.builders import A80, A82, B85, B85_01, completed, sample_rubric

RUBRIC = sample_rubric()
QUOTE_FLAG = Reason(ReasonCode.INJECTION_PRESCAN, "extension-escalation")


def verified(a: Mapping[str, str], b: Mapping[str, str]) -> VerificationResult:
    return decide(completed(a), completed(b), RUBRIC)


def routed(verification: VerificationResult | None, **overrides: Any) -> RoutingDecision:
    options: dict[str, Any] = {
        "submission_supported": True,
        "budget_blocked": False,
        "auto_finalization_enabled": True,
    }
    options.update(overrides)
    return route(verification, **options)


def codes(decision: RoutingDecision) -> list[str]:
    return [str(r) for r in decision.reasons]


def test_auto_route_when_enabled_and_everything_holds() -> None:
    decision = routed(verified(A82, B85))
    assert decision.route is Route.AUTO_FINALIZE
    assert decision.reasons == ()
    assert decision.final_score == Decimal("83.5")
    assert decision.method == "MEAN_OF_TWO"


def test_auto_disabled_by_default_routes_to_review() -> None:
    verification = verified(A82, B85)
    assert verification.decision is Decision.AUTO_FINALIZED
    decision = routed(verification, auto_finalization_enabled=False)
    assert decision.route is Route.MANUAL_REVIEW
    assert codes(decision) == ["AUTO_FINALIZATION_DISABLED"]
    assert decision.final_score is None
    assert decision.method is None


def test_verification_reasons_are_carried_over_unchanged() -> None:
    decision = routed(verified(A80, B85_01), auto_finalization_enabled=False)
    assert codes(decision) == ["D_ABOVE_THRESHOLD"]


def test_unsupported_submission_never_gets_a_score() -> None:
    # TC-05 (routing part) and SRS 5.2 row 9: no marks assigned, routed to human review.
    decision = routed(None, submission_supported=False)
    assert decision.route is Route.MANUAL_REVIEW
    assert codes(decision) == ["UNSUPPORTED"]
    assert decision.final_score is None


def test_unsupported_with_a_verification_result_is_data_inconsistent() -> None:
    decision = routed(verified(A82, B85), submission_supported=False)
    assert codes(decision) == ["UNSUPPORTED", "DATA_INCONSISTENT"]
    assert decision.final_score is None


def test_budget_cap_routes_to_review_without_a_call() -> None:
    assert codes(routed(None, budget_blocked=True)) == ["BUDGET_CAP"]


def test_budget_cap_with_a_verification_result_is_data_inconsistent() -> None:
    assert codes(routed(verified(A82, B85), budget_blocked=True)) == [
        "BUDGET_CAP",
        "DATA_INCONSISTENT",
    ]


def test_unsupported_takes_precedence_over_budget_cap() -> None:
    assert codes(routed(None, submission_supported=False, budget_blocked=True)) == ["UNSUPPORTED"]


def test_missing_verification_fails_closed() -> None:
    decision = routed(None)
    assert decision.route is Route.MANUAL_REVIEW
    assert codes(decision) == ["VERIFICATION_MISSING"]


def test_any_escalation_forces_review() -> None:
    decision = routed(verified(A82, B85), escalations=(QUOTE_FLAG,))
    assert decision.route is Route.MANUAL_REVIEW
    assert decision.reasons == (QUOTE_FLAG,)
    assert decision.final_score is None


def test_escalations_follow_verification_reasons() -> None:
    decision = routed(verified(A80, B85_01), escalations=(QUOTE_FLAG,))
    assert codes(decision) == ["D_ABOVE_THRESHOLD", str(QUOTE_FLAG)]


@pytest.mark.parametrize(
    "flag", ["submission_supported", "budget_blocked", "auto_finalization_enabled"]
)
@pytest.mark.parametrize("value", ["false", "True", None, 0, 1])
def test_routing_flags_must_be_real_booleans(flag: str, value: object) -> None:
    # An unparsed config string such as "false" is truthy and would turn the switch on.
    with pytest.raises(TypeError, match="must be a bool"):
        routed(verified(A82, B85), **{flag: value})


def test_manual_review_route_without_reasons_is_impossible() -> None:
    with pytest.raises(ValueError, match="at least one reason"):
        RoutingDecision(route=Route.MANUAL_REVIEW, reasons=(), final_score=None, method=None)


def test_auto_finalize_route_without_score_is_impossible() -> None:
    with pytest.raises(ValueError, match="final score"):
        RoutingDecision(route=Route.AUTO_FINALIZE, reasons=(), final_score=None, method=None)


def test_auto_finalize_route_with_reasons_is_impossible() -> None:
    with pytest.raises(ValueError, match="no reasons"):
        RoutingDecision(
            route=Route.AUTO_FINALIZE,
            reasons=(QUOTE_FLAG,),
            final_score=Decimal("80.0"),
            method="MEAN_OF_TWO",
        )


def test_manual_review_route_with_score_is_impossible() -> None:
    with pytest.raises(ValueError, match="final score"):
        RoutingDecision(
            route=Route.MANUAL_REVIEW,
            reasons=(QUOTE_FLAG,),
            final_score=Decimal("80.0"),
            method="MEAN_OF_TWO",
        )
