"""Exact decimal arithmetic for scores (ADR-0004, DEC-48).

Python's default decimal context rounds silently to 28 significant digits, which could turn a
D just above 5.00 into exactly 5.00. Every score sum and difference here runs in a context that
traps Inexact, Overflow and InvalidOperation, so any loss of precision raises instead of
rounding. Non-finite inputs (NaN, Infinity) are refused too, because quiet NaN would otherwise
propagate without raising. Only ``scoring.final_score`` rounds, once, half-up.

Every helper either returns the exact result or raises ``decimal.DecimalException``.
"""

import decimal
from collections.abc import Iterable
from decimal import Decimal
from typing import Final

EXACT_PRECISION: Final = 400


def exact_context() -> decimal.Context:
    """A fresh context that refuses to round: an inexact result raises ``decimal.Inexact``."""
    return decimal.Context(
        prec=EXACT_PRECISION,
        rounding=decimal.ROUND_HALF_EVEN,
        Emax=decimal.MAX_EMAX,
        Emin=decimal.MIN_EMIN,
        traps=[
            decimal.InvalidOperation,
            decimal.DivisionByZero,
            decimal.Overflow,
            decimal.Inexact,
        ],
    )


def _finite(values: Iterable[Decimal]) -> list[Decimal]:
    items = list(values)
    if not all(value.is_finite() for value in items):
        msg = "exact arithmetic refuses NaN and Infinity"
        raise decimal.InvalidOperation(msg)
    return items


def exact_sum(values: Iterable[Decimal]) -> Decimal:
    """Sum exactly, or raise ``decimal.DecimalException``."""
    items = _finite(values)
    with decimal.localcontext(exact_context()):
        return sum(items, Decimal(0))


def exact_abs_diff(a: Decimal, b: Decimal) -> Decimal:
    """``|a - b|`` exactly, or raise ``decimal.DecimalException``."""
    _finite((a, b))
    with decimal.localcontext(exact_context()):
        return abs(a - b)


def exact_mul(a: Decimal, b: Decimal) -> Decimal:
    """``a * b`` exactly, or raise ``decimal.DecimalException``."""
    _finite((a, b))
    with decimal.localcontext(exact_context()):
        return a * b
