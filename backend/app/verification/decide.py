"""FR-11 decision: AUTO_FINALIZED only if everything holds; anything else is MANUAL_REVIEW.

AUTO_FINALIZED requires all of these:
- both outputs are VALID against the job's rubric version
- no injection flag from the pre-scan or from either evaluator
- every criterion gap is within the limit (``gc <= limit * mc``)
- ``D <= 5.00``, including exactly 5.00

Every applicable reason is collected, with no short-circuit, in a fixed order: A's outcome,
B's outcome, data consistency, injection, criterion gaps (in rubric order), D.
"""

from dataclasses import dataclass
from decimal import Decimal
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
    final_score,
)

# The 5-mark rule is a business rule (BR-04), not a setting (DEC-35).
D_THRESHOLD: Final = Decimal("5.00")


class Decision(StrEnum):
    AUTO_FINALIZED = "AUTO_FINALIZED"
    MANUAL_REVIEW = "MANUAL_REVIEW"


@dataclass(frozen=True, slots=True)
class _SlotCodes:
    missing: ReasonCode
    failed: ReasonCode
    invalid: ReasonCode
    injection: ReasonCode


_SLOTS: Final = {
    "A": _SlotCodes(
        ReasonCode.EVALUATOR_A_MISSING,
        ReasonCode.EVALUATOR_A_FAILED,
        ReasonCode.EVALUATOR_A_INVALID,
        ReasonCode.INJECTION_FLAG_A,
    ),
    "B": _SlotCodes(
        ReasonCode.EVALUATOR_B_MISSING,
        ReasonCode.EVALUATOR_B_FAILED,
        ReasonCode.EVALUATOR_B_INVALID,
        ReasonCode.INJECTION_FLAG_B,
    ),
}


@dataclass(frozen=True, slots=True)
class VerificationResult:
    """The outcome of verifying one evaluation job. Its invariants are checked on construction."""

    decision: Decision
    reasons: tuple[Reason, ...]
    rubric_version: str
    comparison: Comparison | None
    final_score: Decimal | None
    method: str | None
    prescan_flags: tuple[str, ...]
    insufficient_evidence: tuple[str, ...]

    def __post_init__(self) -> None:
        auto = self.decision is Decision.AUTO_FINALIZED
        if auto == bool(self.reasons):
            msg = "a result is AUTO_FINALIZED if and only if it has no reasons"
            raise ValueError(msg)
        scored = (
            self.final_score is not None and self.method is not None and self.comparison is not None
        )
        unscored = self.final_score is None and self.method is None
        if (auto and not scored) or (not auto and not unscored):
            msg = "a final score and method exist only for an AUTO_FINALIZED result"
            raise ValueError(msg)


def _outcome_issue(slot: str, outcome: EvaluatorOutcome) -> Reason | None:
    codes = _SLOTS[slot]
    if isinstance(outcome, Missing):
        return Reason(codes.missing)
    if isinstance(outcome, Failed):
        return Reason(codes.failed, outcome.kind.value)
    if not outcome.validation.is_valid:
        return Reason(codes.invalid)
    return None


def _usable_output(outcome: EvaluatorOutcome, rubric: Rubric) -> EvaluatorOutput | None:
    """The output, only if it is VALID and was validated against exactly this rubric."""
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
    outcomes = (("A", a), ("B", b))
    reasons = [issue for slot, o in outcomes if (issue := _outcome_issue(slot, o)) is not None]

    completed = [(slot, o.validation) for slot, o in outcomes if isinstance(o, Completed)]
    # Compare whole rubrics, not version strings: same version with other content is inconsistent.
    if any(v.rubric != rubric for _, v in completed):
        reasons.append(Reason(ReasonCode.DATA_INCONSISTENT))

    if prescan_flags:
        reasons.append(Reason(ReasonCode.INJECTION_PRESCAN))
    parsed = [(slot, v.output) for slot, v in completed if v.output is not None]
    reasons += [Reason(_SLOTS[slot].injection) for slot, out in parsed if out.suspected_injection]

    output_a = _usable_output(a, rubric)
    output_b = _usable_output(b, rubric)
    comparison = None
    if output_a is not None and output_b is not None:
        comparison = compare(output_a, output_b, rubric, gap_limit)
        reasons += [
            Reason(ReasonCode.CRITERION_GAP, g.criterion_id) for g in comparison.gaps_above_limit
        ]
        if comparison.d > D_THRESHOLD:
            reasons.append(Reason(ReasonCode.D_ABOVE_THRESHOLD))

    auto = not reasons and comparison is not None
    return VerificationResult(
        decision=Decision.AUTO_FINALIZED if auto else Decision.MANUAL_REVIEW,
        reasons=tuple(reasons),
        rubric_version=rubric.version,
        comparison=comparison,
        final_score=final_score(comparison.sa, comparison.sb) if auto and comparison else None,
        method=FINAL_SCORE_METHOD if auto else None,
        prescan_flags=prescan_flags,
        insufficient_evidence=tuple(
            f"{slot}:{x.criterion_id}"
            for slot, out in parsed
            for x in out.criteria
            if x.insufficient_evidence
        ),
    )
