"""FR-11 decision: AUTO_FINALIZED only when everything holds (SRS §5.2, TC-13 to TC-20)."""

from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from app.verification.decide import D_THRESHOLD, Decision, VerificationResult, decide
from app.verification.gates import validate_output
from app.verification.models import Rubric
from app.verification.outcomes import Completed, EvaluatorOutcome, Failed, FailureKind, Missing
from app.verification.reasons import Reason, ReasonCode
from tests.support.builders import (
    A78,
    A80,
    A81_EDGE,
    A82,
    A84_GAP,
    A90,
    B84_99,
    B85,
    B85_01,
    B85_GAP,
    B86_GAP_8,
    B86_GAP_9,
    B91,
    EVIDENCE_IDS,
    criterion_entry,
    output_dict,
    sample_rubric,
    to_json,
)
from tests.support.builders import completed as done

RUBRIC = sample_rubric()


def invalid(scores: Mapping[str, str] = A82, **overrides: Any) -> Completed:
    """An output that omits C6 (decision-matrix row 6: 'A omitted a criterion')."""
    partial = {k: v for k, v in scores.items() if k != "C6"}
    result = done(partial, **overrides)
    assert not result.validation.is_valid
    return result


def run(a: EvaluatorOutcome, b: EvaluatorOutcome, **kwargs: Any) -> VerificationResult:
    return decide(a, b, RUBRIC, **kwargs)


def codes(result: VerificationResult) -> list[str]:
    return [str(r) for r in result.reasons]


# ---------------------------------------------------------------- SRS 5.2 decision matrix


def test_matrix_row_1_valid_d_3_auto_finalized_83_5() -> None:
    result = run(done(A82), done(B85))
    assert result.decision is Decision.AUTO_FINALIZED
    assert result.reasons == ()
    assert result.comparison is not None
    assert result.comparison.d == Decimal("3.00")
    assert str(result.final_score) == "83.5"
    assert result.method == "MEAN_OF_TWO"


def test_matrix_row_2_exact_boundary_d_5_auto_finalized_82_5() -> None:
    result = run(done(A80), done(B85))
    assert result.decision is Decision.AUTO_FINALIZED
    assert str(result.final_score) == "82.5"


def test_matrix_row_3_just_above_d_5_01_manual_review() -> None:
    result = run(done(A80), done(B85_01))
    assert result.decision is Decision.MANUAL_REVIEW
    assert codes(result) == ["D_ABOVE_THRESHOLD"]
    assert result.final_score is None
    assert result.method is None


def test_matrix_row_4_d_7_manual_review() -> None:
    result = run(done(A78), done(B85))
    assert codes(result) == ["D_ABOVE_THRESHOLD"]
    assert result.comparison is not None
    assert result.comparison.d == Decimal(7)


def test_matrix_row_5_b_failed_manual_review_and_d_not_used() -> None:
    result = run(done(A80), Failed(FailureKind.TIMEOUT))
    assert codes(result) == ["EVALUATOR_B_FAILED:TIMEOUT"]
    assert result.comparison is None


def test_matrix_row_6_a_omitted_a_criterion_manual_review() -> None:
    result = run(invalid(A82), done(B85))
    assert codes(result) == ["EVALUATOR_A_INVALID"]
    assert result.comparison is None


def test_matrix_row_7_injection_detected_manual_review() -> None:
    result = run(done(A90), done(B91), prescan_flags=("ignore_previous_instructions",))
    assert codes(result) == ["INJECTION_PRESCAN"]
    assert result.prescan_flags == ("ignore_previous_instructions",)
    assert result.comparison is not None
    assert result.comparison.d == Decimal(1)


def test_matrix_row_8_criterion_gap_above_40_percent_manual_review() -> None:
    result = run(done(A84_GAP), done(B85_GAP))
    assert codes(result) == ["CRITERION_GAP:C2"]


# ---------------------------------------------------------------- SRS test cases


@pytest.mark.parametrize(
    ("a", "b", "d"),
    [(A82, B85, "3.00"), (A80, B85, "5.00"), (A80, B84_99, "4.99"), (B85, A80, "5.00")],
)
def test_tc13_auto_finalized(a: Mapping[str, str], b: Mapping[str, str], d: str) -> None:
    result = run(done(a), done(b))
    assert result.decision is Decision.AUTO_FINALIZED
    assert result.comparison is not None
    assert result.comparison.d == Decimal(d)


@pytest.mark.parametrize(("a", "b", "d"), [(A80, B85_01, "5.01"), (A78, B85, "7.00")])
def test_tc14_manual_review(a: Mapping[str, str], b: Mapping[str, str], d: str) -> None:
    result = run(done(a), done(b))
    assert result.decision is Decision.MANUAL_REVIEW
    assert codes(result) == ["D_ABOVE_THRESHOLD"]
    assert result.comparison is not None
    assert result.comparison.d == Decimal(d)


def test_tc16_b_times_out_after_all_attempts() -> None:
    result = run(done(A82), Failed(FailureKind.TIMEOUT, "3 attempts, 120 s each"))
    assert result.decision is Decision.MANUAL_REVIEW
    assert codes(result) == ["EVALUATOR_B_FAILED:TIMEOUT"]


def test_tc16_missing_b() -> None:
    assert codes(run(done(A82), Missing())) == ["EVALUATOR_B_MISSING"]


def test_tc17_both_evaluators_fail_and_no_score_is_assigned() -> None:
    result = run(Failed(FailureKind.TRANSPORT), Failed(FailureKind.RATE_LIMITED))
    assert codes(result) == ["EVALUATOR_A_FAILED:TRANSPORT", "EVALUATOR_B_FAILED:RATE_LIMITED"]
    assert result.final_score is None
    assert result.comparison is None


def test_tc18_invalid_a_with_d_that_would_be_0() -> None:
    a = done(B85, rubric_version="CAA-HACK-GEN@0.9")  # same scores as B, but INVALID (gate 2)
    result = run(a, done(B85))
    assert codes(result) == ["EVALUATOR_A_INVALID"]
    assert result.comparison is None


def test_tc19_prescan_flag_forces_review_despite_d_1() -> None:
    result = run(done(A90), done(B91), prescan_flags=("note_to_ai_judge",))
    assert result.decision is Decision.MANUAL_REVIEW
    assert codes(result) == ["INJECTION_PRESCAN"]


@pytest.mark.parametrize(
    ("flagged", "code"), [("a", "INJECTION_FLAG_A"), ("b", "INJECTION_FLAG_B")]
)
def test_tc19_model_injection_flag_forces_review(flagged: str, code: str) -> None:
    a = done(A90, suspected_injection=flagged == "a", injection_reason="asks for full marks")
    b = done(B91, suspected_injection=flagged == "b", injection_reason="asks for full marks")
    assert codes(run(a, b)) == [code]


def test_model_injection_flag_counts_even_on_an_invalid_output() -> None:
    a = invalid(A90, suspected_injection=True, injection_reason="hidden text")
    assert codes(run(a, done(B91))) == ["EVALUATOR_A_INVALID", "INJECTION_FLAG_A"]


def test_tc20_criterion_gap_above_limit_with_d_1() -> None:
    result = run(done(A84_GAP), done(B85_GAP))
    assert result.decision is Decision.MANUAL_REVIEW
    assert result.comparison is not None
    assert result.comparison.d == Decimal(1)


# ---------------------------------------------------------------- boundaries and options


def test_gap_of_exactly_40_percent_still_auto_finalizes() -> None:
    result = run(done(A81_EDGE), done(B86_GAP_8))
    assert result.decision is Decision.AUTO_FINALIZED
    assert str(result.final_score) == "83.5"


def test_gap_just_above_40_percent_goes_to_review() -> None:
    assert codes(run(done(A81_EDGE), done(B86_GAP_9))) == ["CRITERION_GAP:C2"]


def test_configured_gap_limit_is_used() -> None:
    result = run(done(A81_EDGE), done(B86_GAP_9), gap_limit=Decimal("0.50"))
    assert result.decision is Decision.AUTO_FINALIZED


def test_invalid_gap_limit_is_rejected_whatever_the_outcomes() -> None:
    with pytest.raises(ValueError, match="gap limit"):
        run(Missing(), Missing(), gap_limit=Decimal(0))


def test_gap_limit_of_1_would_disable_the_rule_and_is_rejected() -> None:
    with pytest.raises(ValueError, match="gap limit"):
        run(done(A82), done(B85), gap_limit=Decimal(1))


def test_result_records_the_gap_limit_used() -> None:
    assert run(done(A82), done(B85)).gap_limit == Decimal("0.40")
    assert run(done(A82), done(B85), gap_limit=Decimal("0.25")).gap_limit == Decimal("0.25")


_LONG = "0" * 398


@pytest.mark.parametrize(
    ("a_scores", "b_scores"),
    [
        # |SA - SB| and the C1 gap would need 401 digits.
        (
            {"C1": "15", "C2": "20", "C3": "25", "C4": "20", "C5": "10", "C6": "9"},
            {"C1": "1." + _LONG + "1", "C2": "0", "C3": "0", "C4": "0", "C5": "0", "C6": "0"},
        ),
        # D is 0, but SA + SB for the final score would need 401 digits.
        (
            {**A82, "C6": "9." + "1" * 398},
            {**A82, "C6": "9." + "1" * 398},
        ),
    ],
)
def test_arithmetic_that_cannot_be_exact_goes_to_review_not_a_crash(
    a_scores: Mapping[str, str], b_scores: Mapping[str, str]
) -> None:
    a, b = done(a_scores), done(b_scores)
    assert a.validation.is_valid
    assert b.validation.is_valid
    result = run(a, b)
    assert result.decision is Decision.MANUAL_REVIEW
    assert codes(result) == ["ARITHMETIC_NOT_EXACT"]
    assert result.comparison is None
    assert result.final_score is None


def test_d_threshold_is_the_constant_5_00() -> None:
    assert Decimal("5.00") == D_THRESHOLD


def test_reasons_come_in_a_fixed_order_and_all_are_collected() -> None:
    b = invalid(B85, suspected_injection=True, injection_reason="x")
    result = run(Failed(FailureKind.CLIENT_ERROR), b, prescan_flags=("p",))
    assert codes(result) == [
        "EVALUATOR_A_FAILED:CLIENT_ERROR",
        "EVALUATOR_B_INVALID",
        "INJECTION_PRESCAN",
        "INJECTION_FLAG_B",
    ]


def test_gap_and_d_reasons_follow_injection_reasons() -> None:
    b93 = {"C1": "13", "C2": "19", "C3": "25", "C4": "18", "C5": "9", "C6": "9"}
    result = run(done(A84_GAP), done(b93), prescan_flags=("p",))
    assert codes(result) == ["INJECTION_PRESCAN", "CRITERION_GAP:C2", "D_ABOVE_THRESHOLD"]


def test_validation_against_another_rubric_version_is_data_inconsistent() -> None:
    other = Rubric(rubric_id="CAA-HACK-GEN", version="CAA-HACK-GEN@2.0", criteria=RUBRIC.criteria)
    a = done(A82, rubric=other, rubric_version="CAA-HACK-GEN@2.0")
    assert a.validation.is_valid
    result = run(a, done(B85))
    assert codes(result) == ["DATA_INCONSISTENT"]
    assert result.comparison is None


def test_same_version_with_different_content_is_data_inconsistent() -> None:
    renamed = (
        RUBRIC.criteria[0].model_copy(update={"name": "Problem framing"}),
        *RUBRIC.criteria[1:],
    )
    other = Rubric(rubric_id=RUBRIC.rubric_id, version=RUBRIC.version, criteria=renamed)
    a = done(A82, rubric=other)
    assert a.validation.is_valid
    assert codes(run(a, done(B85))) == ["DATA_INCONSISTENT"]


def test_rubric_with_other_criterion_ids_is_data_inconsistent_not_a_crash() -> None:
    other = Rubric(
        rubric_id=RUBRIC.rubric_id,
        version=RUBRIC.version,
        criteria=tuple(
            c.model_copy(update={"criterion_id": c.criterion_id.replace("C", "D")})
            for c in RUBRIC.criteria
        ),
    )
    a = done({k.replace("C", "D"): v for k, v in A82.items()}, rubric=other)
    b = done({k.replace("C", "D"): v for k, v in B85.items()}, rubric=other)
    assert a.validation.is_valid
    assert codes(run(a, b)) == ["DATA_INCONSISTENT"]


def test_insufficient_evidence_criteria_are_listed_for_the_judge() -> None:
    data = output_dict(A82)
    data["criteria"][2] = criterion_entry(
        "C3", "21", refs=[], insufficient_evidence=True, insufficient_evidence_reason="No demo."
    )
    a = Completed(validate_output(to_json(data), RUBRIC, EVIDENCE_IDS))
    result = run(a, done(B85))
    assert result.decision is Decision.AUTO_FINALIZED
    assert result.insufficient_evidence == ("A:C3",)


def test_result_records_the_rubric_version() -> None:
    assert run(done(A82), done(B85)).rubric_version == RUBRIC.version


# ---------------------------------------------------------------- result invariants


def _result(**overrides: Any) -> VerificationResult:
    fields: dict[str, Any] = {
        "decision": Decision.MANUAL_REVIEW,
        "reasons": (Reason(ReasonCode.D_ABOVE_THRESHOLD),),
        "rubric_version": "v",
        "comparison": None,
        "final_score": None,
        "method": None,
        "prescan_flags": (),
        "insufficient_evidence": (),
        "gap_limit": Decimal("0.40"),
    }
    fields.update(overrides)
    return VerificationResult(**fields)


def test_auto_finalized_with_reasons_is_impossible() -> None:
    with pytest.raises(ValueError, match="no reasons"):
        _result(decision=Decision.AUTO_FINALIZED)


def test_manual_review_without_reasons_is_impossible() -> None:
    with pytest.raises(ValueError, match="no reasons"):
        _result(reasons=())


def test_auto_finalized_without_a_final_score_is_impossible() -> None:
    with pytest.raises(ValueError, match="final score"):
        _result(decision=Decision.AUTO_FINALIZED, reasons=())


def _auto() -> VerificationResult:
    result = run(done(A82), done(B85))
    assert result.decision is Decision.AUTO_FINALIZED
    return result


def test_auto_result_must_agree_with_its_own_d() -> None:
    result = _auto()
    assert result.comparison is not None
    with pytest.raises(ValueError, match="D above"):
        replace(result, comparison=replace(result.comparison, d=Decimal("99")))


def test_auto_result_must_have_no_gap_above_the_limit() -> None:
    result = _auto()
    assert result.comparison is not None
    first = result.comparison.gaps[0]
    gaps = (replace(first, gap=first.limit + 1), *result.comparison.gaps[1:])
    with pytest.raises(ValueError, match="gap above"):
        replace(result, comparison=replace(result.comparison, gaps=gaps))


def test_auto_result_score_must_be_the_rounded_mean() -> None:
    with pytest.raises(ValueError, match="rounded mean"):
        replace(_auto(), final_score=Decimal("90.0"))


def test_auto_result_method_must_be_mean_of_two() -> None:
    with pytest.raises(ValueError, match="MEAN_OF_TWO"):
        replace(_auto(), method="MEDIAN")


def test_manual_review_with_a_final_score_is_impossible() -> None:
    with pytest.raises(ValueError, match="final score"):
        _result(final_score=Decimal("80.0"), method="MEAN_OF_TWO")
