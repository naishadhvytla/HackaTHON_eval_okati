"""Exact scoring: SA, SB, D, criterion gaps and the final score (FR-10, FR-12, BD-01, BD-02)."""

from collections.abc import Mapping
from decimal import Decimal

import pytest

from app.verification.models import EvaluatorOutput
from app.verification.parsing import parse_evaluator_output
from app.verification.scoring import (
    DEFAULT_GAP_LIMIT,
    FINAL_SCORE_METHOD,
    check_gap_limit,
    compare,
    final_score,
    server_total,
)
from tests.support.builders import (
    A78,
    A80,
    A81_EDGE,
    A82,
    B85,
    B85_01,
    B86_GAP_8,
    B86_GAP_9,
    raw_output,
    sample_rubric,
)

RUBRIC = sample_rubric()


def _output(scores: Mapping[str, str]) -> EvaluatorOutput:
    output = parse_evaluator_output(raw_output(scores)).output
    assert output is not None
    return output


def test_server_total_is_the_exact_sum_of_criterion_scores() -> None:
    assert server_total(_output(A82)) == Decimal(82)
    assert server_total(_output(B85_01)) == Decimal("85.01")


def test_server_total_ignores_the_reported_total() -> None:
    output = parse_evaluator_output(raw_output(A82, reported_total="82.01")).output
    assert output is not None
    assert server_total(output) == Decimal(82)


@pytest.mark.parametrize(
    ("a", "b", "d"),
    [
        (A82, B85, "3.00"),
        (A80, B85, "5.00"),
        (A80, B85_01, "5.01"),
        (A78, B85, "7.00"),
        (B85, A80, "5.00"),
    ],
)
def test_fr10_d_examples(a: Mapping[str, str], b: Mapping[str, str], d: str) -> None:
    assert compare(_output(a), _output(b), RUBRIC).d == Decimal(d)


def test_float_trap_85_minus_80_is_exactly_5() -> None:
    assert 85.01 - 80.0 != 5.01  # what binary floats would get wrong
    comparison = compare(_output(A80), _output(B85), RUBRIC)
    assert comparison.d == Decimal("5.00")
    assert compare(_output(A80), _output(B85_01), RUBRIC).d == Decimal("5.01")


def test_compare_records_every_criterion_gap_in_rubric_order() -> None:
    comparison = compare(_output(A82), _output(B85), RUBRIC)
    assert comparison.sa == Decimal(82)
    assert comparison.sb == Decimal(85)
    assert [g.criterion_id for g in comparison.gaps] == ["C1", "C2", "C3", "C4", "C5", "C6"]
    c1 = comparison.gaps[0]
    assert (c1.score_a, c1.score_b, c1.gap, c1.max_marks) == tuple(map(Decimal, (12, 13, 1, 15)))
    assert c1.limit == Decimal("6.00")
    assert comparison.gaps_above_limit == ()


def test_gap_of_exactly_40_percent_is_within_the_limit() -> None:
    comparison = compare(_output(A81_EDGE), _output(B86_GAP_8), RUBRIC)
    c2 = comparison.gaps[1]
    assert (c2.gap, c2.limit) == (Decimal(8), Decimal("8.00"))
    assert not c2.above_limit
    assert comparison.gaps_above_limit == ()


def test_gap_above_40_percent_is_above_the_limit() -> None:
    comparison = compare(_output(A81_EDGE), _output(B86_GAP_9), RUBRIC)
    assert [g.criterion_id for g in comparison.gaps_above_limit] == ["C2"]
    assert comparison.d == Decimal(5)


def test_gap_limit_is_applied_exactly() -> None:
    comparison = compare(_output(A82), _output(B85), RUBRIC, gap_limit=Decimal("0.0667"))
    # C1: limit 0.0667 * 15 = 1.0005, so a gap of 1 is within it.
    # C6: limit 0.0667 * 10 = 0.667, so a gap of 1 (9 against 8) is above it.
    assert comparison.gaps[0].limit == Decimal("1.0005")
    assert comparison.gaps[5].limit == Decimal("0.667")
    assert [g.criterion_id for g in comparison.gaps_above_limit] == ["C6"]


@pytest.mark.parametrize("bad", ["0", "-0.1", "1", "1.01", "NaN", "Infinity"])
def test_gap_limit_must_be_above_0_and_below_1(bad: str) -> None:
    # A limit of 1 would switch the rule off: no gap can exceed the criterion maximum (DEC-49).
    with pytest.raises(ValueError, match="gap limit"):
        check_gap_limit(Decimal(bad))
    with pytest.raises(ValueError, match="gap limit"):
        compare(_output(A82), _output(B85), RUBRIC, gap_limit=Decimal(bad))


@pytest.mark.parametrize("good", ["0.99", "0.40", "0.0001"])
def test_gap_limit_accepts_values_in_range(good: str) -> None:
    check_gap_limit(Decimal(good))


def test_default_gap_limit_is_40_percent() -> None:
    assert Decimal("0.40") == DEFAULT_GAP_LIMIT


@pytest.mark.parametrize(
    ("sa", "sb", "expected"),
    [("82", "85", "83.5"), ("80", "85", "82.5"), ("0", "0", "0.0"), ("100", "100", "100.0")],
)
def test_tc15_final_score_is_the_mean_rounded_half_up(sa: str, sb: str, expected: str) -> None:
    score = final_score(Decimal(sa), Decimal(sb))
    assert str(score) == expected


@pytest.mark.parametrize(
    ("sa", "sb", "expected"),
    [("82", "82.5", "82.3"), ("82.2", "82.5", "82.4"), ("80", "80.1", "80.1")],
)
def test_half_up_not_bankers(sa: str, sb: str, expected: str) -> None:
    assert round(82.25, 1) == 82.2  # Python's round() is banker's rounding
    assert str(final_score(Decimal(sa), Decimal(sb))) == expected


def test_final_score_is_rounded_once_not_twice() -> None:
    # The mean 82.2451 rounds to 82.2. Rounding to 82.25 first and then to 82.3 would be wrong.
    assert str(final_score(Decimal("82.2451"), Decimal("82.2451"))) == "82.2"


def test_final_score_method_is_mean_of_two() -> None:
    assert FINAL_SCORE_METHOD == "MEAN_OF_TWO"
