"""FR-11 decision: AUTO_FINALIZED only if everything holds; anything else is MANUAL_REVIEW.

AUTO_FINALIZED requires all of these:
- both outputs are VALID against exactly this rubric
- no injection flag from the pre-scan or from either evaluator
- every criterion gap is within the limit (``gc <= limit * mc``)
- ``D <= 5.00``, including exactly 5.00

Every applicable reason is collected, with no short-circuit, in a fixed order:
1. A's outcome
2. B's outcome
3. data consistency
4. injection
5. the comparison: criterion gaps in rubric order, then D

If the comparison cannot be computed exactly, it records ARITHMETIC_NOT_EXACT instead and the
job goes to review. It never raises (DEC-48).
"""

from dataclasses import dataclass
from decimal import Decimal, DecimalException
from enum import StrEnum
from typing import Final

from app.verification.models import EvaluatorOutput, Rubric
from app.verification.outcomes import Completed, EvaluatorOutcome, Failed, Missing
from app.verification.reasons import Reason, ReasonCode
from app.verification.scoring import (
    DEFAULT_GAP_LIMIT,
    FINAL_SCORE_METHOD,
    Comparison,
    check_gap_limit,
    compare,
)
from app.verification.scoring import final_score as rounded_mean

# The 5-mark rule is a business rule (BR-04), not a setting (DEC-35).
D_THRESHOLD: Final = Decimal("5.00")


class Decision(StrEnum):
    """The verification decision for one job (FR-11)."""

    AUTO_FINALIZED = "AUTO_FINALIZED"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class Slot(StrEnum):
    """Which evaluator an outcome came from."""

    A = "A"
    B = "B"


@dataclass(frozen=True, slots=True)
class _SlotCodes:
    missing: ReasonCode
    failed: ReasonCode
    invalid: ReasonCode
    injection: ReasonCode


_SLOT_CODES: Final = {
    Slot.A: _SlotCodes(
        ReasonCode.EVALUATOR_A_MISSING,
        ReasonCode.EVALUATOR_A_FAILED,
        ReasonCode.EVALUATOR_A_INVALID,
        ReasonCode.INJECTION_FLAG_A,
    ),
    Slot.B: _SlotCodes(
        ReasonCode.EVALUATOR_B_MISSING,
        ReasonCode.EVALUATOR_B_FAILED,
        ReasonCode.EVALUATOR_B_INVALID,
        ReasonCode.INJECTION_FLAG_B,
    ),
}


@dataclass(frozen=True, slots=True)
class VerificationResult:
    """The outcome of verifying one evaluation job. Its invariants are checked on construction.

    An AUTO_FINALIZED result must agree with its own comparison: D within 5.00, no gap above the
    limit, and a final score equal to the half-up mean. This holds even when the result is
    reloaded or built by hand.
    """

    decision: Decision
    reasons: tuple[Reason, ...]
    rubric_version: str
    comparison: Comparison | None
    final_score: Decimal | None
    method: str | None
    prescan_flags: tuple[str, ...]
    insufficient_evidence: tuple[str, ...]
    gap_limit: Decimal

    def __post_init__(self) -> None:
        auto = self.decision is Decision.AUTO_FINALIZED
        if auto == bool(self.reasons):
            msg = "a result is AUTO_FINALIZED if and only if it has no reasons"
            raise ValueError(msg)
        if auto:
            self._check_auto()
        elif self.final_score is not None or self.method is not None:
            msg = "a final score and method exist only for an AUTO_FINALIZED result"
            raise ValueError(msg)

    def _check_auto(self) -> None:
        comparison = self.comparison
        if comparison is None or self.final_score is None:
            msg = "an AUTO_FINALIZED result needs its comparison and its final score"
            raise ValueError(msg)
        if self.method != FINAL_SCORE_METHOD:
            msg = f"an AUTO_FINALIZED result's method must be {FINAL_SCORE_METHOD}"
            raise ValueError(msg)
        if comparison.d > D_THRESHOLD:
            msg = "an AUTO_FINALIZED result cannot have D above 5.00"
            raise ValueError(msg)
        if comparison.gaps_above_limit:
            msg = "an AUTO_FINALIZED result cannot have a criterion gap above the limit"
            raise ValueError(msg)
        if self.final_score != rounded_mean(comparison.sa, comparison.sb):
            msg = "an AUTO_FINALIZED score must be the rounded mean of SA and SB"
            raise ValueError(msg)


def _outcome_issue(slot: Slot, outcome: EvaluatorOutcome) -> Reason | None:
    codes = _SLOT_CODES[slot]
    if isinstance(outcome, Missing):
        return Reason(codes.missing)
    if isinstance(outcome, Failed):
        # Only the kind is recorded. Failed.detail is free text and never becomes a reason.
        return Reason(codes.failed, outcome.kind.value)
    if not outcome.validation.is_valid:
        return Reason(codes.invalid)
    return None


def _usable_output(outcome: EvaluatorOutcome, rubric: Rubric) -> EvaluatorOutput | None:
    """Return the output only if it is VALID and was validated against exactly this rubric."""
    if not isinstance(outcome, Completed):
        return None
    validation = outcome.validation
    if not validation.is_valid or validation.rubric != rubric:
        return None
    return validation.output


def decide(
    a: EvaluatorOutcome,
    b: EvaluatorOutcome,
    rubric: Rubric,
    *,
    prescan_flags: tuple[str, ...] = (),
    gap_limit: Decimal = DEFAULT_GAP_LIMIT,
) -> VerificationResult:
    """Route one job: AUTO_FINALIZED with the mean score, or MANUAL_REVIEW with every reason."""
    check_gap_limit(gap_limit)
    outcomes = ((Slot.A, a), (Slot.B, b))
    reasons = [issue for slot, o in outcomes if (issue := _outcome_issue(slot, o)) is not None]

    completed = [(slot, o.validation) for slot, o in outcomes if isinstance(o, Completed)]
    # Compare whole rubrics, not version strings: the same version with other content is
    # inconsistent.
    if any(v.rubric != rubric for _, v in completed):
        reasons.append(Reason(ReasonCode.DATA_INCONSISTENT))

    if prescan_flags:
        reasons.append(Reason(ReasonCode.INJECTION_PRESCAN))
    parsed = [(slot, v.output) for slot, v in completed if v.output is not None]
    reasons += [
        Reason(_SLOT_CODES[slot].injection) for slot, out in parsed if out.suspected_injection
    ]

    comparison: Comparison | None = None
    score: Decimal | None = None
    output_a = _usable_output(a, rubric)
    output_b = _usable_output(b, rubric)
    if output_a is not None and output_b is not None:
        try:
            comparison = compare(output_a, output_b, rubric, gap_limit)
            mean = rounded_mean(comparison.sa, comparison.sb)
        except DecimalException:
            comparison = None
            reasons.append(Reason(ReasonCode.ARITHMETIC_NOT_EXACT))
        else:
            reasons += [
                Reason(ReasonCode.CRITERION_GAP, g.criterion_id)
                for g in comparison.gaps_above_limit
            ]
            if comparison.d > D_THRESHOLD:
                reasons.append(Reason(ReasonCode.D_ABOVE_THRESHOLD))
            if not reasons:
                score = mean

    auto = score is not None
    return VerificationResult(
        decision=Decision.AUTO_FINALIZED if auto else Decision.MANUAL_REVIEW,
        reasons=tuple(reasons),
        rubric_version=rubric.version,
        comparison=comparison,
        final_score=score,
        method=FINAL_SCORE_METHOD if auto else None,
        prescan_flags=prescan_flags,
        insufficient_evidence=tuple(
            f"{slot}:{x.criterion_id}"
            for slot, out in parsed
            for x in out.criteria
            if x.insufficient_evidence
        ),
        gap_limit=gap_limit,
    )
