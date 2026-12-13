"""Exact scoring: SA, SB, D, criterion gaps and the final score (FR-10, FR-12, §5.1, ADR-0004).

SA and SB are recomputed on the server from the criterion scores; the reported total is never
used as a score. D and the gaps use unrounded values. Rounding happens only in ``final_score``,
once, half-up to one decimal place.
"""

import decimal
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from app.verification.models import EvaluatorOutput, Rubric
from app.verification.numeric import EXACT_PRECISION, exact_abs_diff, exact_mul, exact_sum

DEFAULT_GAP_LIMIT: Final = Decimal("0.40")
FINAL_SCORE_METHOD: Final = "MEAN_OF_TWO"
FINAL_SCORE_QUANTUM: Final = Decimal("0.1")
_HALF: Final = Decimal("0.5")


@dataclass(frozen=True, slots=True)
class CriterionGap:
    """``gc = |ac - bc|`` for one criterion, with its limit ``gap_limit * mc``."""

    criterion_id: str
    score_a: Decimal
    score_b: Decimal
    gap: Decimal
    max_marks: Decimal
    limit: Decimal

    @property
    def above_limit(self) -> bool:
        """A gap of exactly the limit is still within it (SRS §5.1)."""
        return self.gap > self.limit


@dataclass(frozen=True, slots=True)
class Comparison:
    """SA, SB, D and the criterion gaps for two VALID outputs, all exact and unrounded."""

    sa: Decimal
    sb: Decimal
    d: Decimal
    gaps: tuple[CriterionGap, ...]

    @property
    def gaps_above_limit(self) -> tuple[CriterionGap, ...]:
        return tuple(g for g in self.gaps if g.above_limit)


def check_gap_limit(gap_limit: Decimal) -> None:
    """The criterion-gap limit is a share of the criterion maximum: ``0 < limit < 1``.

    A limit of 1 would switch the rule off, since no gap can exceed the maximum (DEC-49).
    """
    if not (gap_limit.is_finite() and Decimal(0) < gap_limit < Decimal(1)):
        msg = f"criterion gap limit must be greater than 0 and less than 1, got {gap_limit}"
        raise ValueError(msg)


def server_total(output: EvaluatorOutput) -> Decimal:
    """The server-recomputed total: the exact sum of the criterion scores."""
    return exact_sum(a.score for a in output.criteria)


def compare(
    a: EvaluatorOutput,
    b: EvaluatorOutput,
    rubric: Rubric,
    gap_limit: Decimal = DEFAULT_GAP_LIMIT,
) -> Comparison:
    """SA, SB, D and every criterion gap, in rubric order.

    Both outputs must have passed all seven gates against ``rubric``. Gate 3 guarantees that
    each criterion appears exactly once.
    """
    check_gap_limit(gap_limit)
    scores_a = {x.criterion_id: x.score for x in a.criteria}
    scores_b = {x.criterion_id: x.score for x in b.criteria}
    gaps = tuple(
        CriterionGap(
            criterion_id=c.criterion_id,
            score_a=scores_a[c.criterion_id],
            score_b=scores_b[c.criterion_id],
            gap=exact_abs_diff(scores_a[c.criterion_id], scores_b[c.criterion_id]),
            max_marks=c.max_marks,
            limit=exact_mul(gap_limit, c.max_marks),
        )
        for c in rubric.criteria
    )
    sa = server_total(a)
    sb = server_total(b)
    return Comparison(sa=sa, sb=sb, d=exact_abs_diff(sa, sb), gaps=gaps)


def final_score(sa: Decimal, sb: Decimal) -> Decimal:
    """``round_half_up((SA + SB) / 2, 1)``: the mean is exact, and it is rounded once (FR-12)."""
    mean = exact_mul(exact_sum((sa, sb)), _HALF)
    rounding_context = decimal.Context(
        prec=EXACT_PRECISION, traps=[decimal.InvalidOperation, decimal.Overflow]
    )
    return mean.quantize(
        FINAL_SCORE_QUANTUM, rounding=decimal.ROUND_HALF_UP, context=rounding_context
    )
