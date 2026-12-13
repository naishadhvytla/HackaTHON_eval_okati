"""Exact decimal helpers refuse to round (DEC-48, ADR-0004)."""

import decimal
from decimal import Decimal

import pytest

from app.verification.numeric import EXACT_PRECISION, exact_abs_diff, exact_mul, exact_sum


def test_exact_sum_adds_without_rounding() -> None:
    assert exact_sum([Decimal("80"), Decimal("4.99")]) == Decimal("84.99")
    assert exact_sum([]) == Decimal(0)


def test_float_trap_is_absent_in_decimal() -> None:
    assert 85.01 - 80.0 != 5.01  # the float trap this module exists to avoid
    assert exact_abs_diff(Decimal("85.01"), Decimal("80.0")) == Decimal("5.01")
    assert exact_abs_diff(Decimal("80"), Decimal("85")) == Decimal("5")


def test_exact_mul_is_exact() -> None:
    assert exact_mul(Decimal("0.40"), Decimal("20")) == Decimal("8.00")


def test_default_context_would_round_but_exact_sum_raises() -> None:
    tiny = Decimal("1E-450")
    assert Decimal(100) + tiny == Decimal(100)  # default 28-digit context rounds silently
    with pytest.raises(decimal.Inexact):
        exact_sum([Decimal(100), tiny])


def test_exact_helpers_raise_on_precision_loss() -> None:
    long_value = Decimal("1." + "1" * EXACT_PRECISION)
    with pytest.raises(decimal.Inexact):
        exact_abs_diff(long_value, Decimal("1E+5"))
    with pytest.raises(decimal.Inexact):
        exact_mul(long_value, long_value)


def test_exact_helpers_raise_on_invalid_operations() -> None:
    with pytest.raises(decimal.InvalidOperation):
        exact_sum([Decimal("Infinity"), Decimal("-Infinity")])


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity"])
def test_exact_helpers_reject_non_finite_inputs(bad: str) -> None:
    # Quiet NaN and Infinity would otherwise propagate silently instead of raising.
    with pytest.raises(decimal.InvalidOperation):
        exact_sum([Decimal(1), Decimal(bad)])
    with pytest.raises(decimal.InvalidOperation):
        exact_abs_diff(Decimal(bad), Decimal(1))
    with pytest.raises(decimal.InvalidOperation):
        exact_mul(Decimal(1), Decimal(bad))


def test_exact_context_leaves_the_caller_context_untouched() -> None:
    before = decimal.getcontext().prec
    exact_sum([Decimal(1)])
    assert decimal.getcontext().prec == before
