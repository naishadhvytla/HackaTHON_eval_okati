"""Exact decimal arithmetic for scores (ADR-0004, DEC-48).

Python's default decimal context rounds silently to 28 significant digits, which could turn a
D just above 5.00 into exactly 5.00. Every score sum and difference here runs in a context that
traps Inexact, Overflow and InvalidOperation, so any loss of precision raises instead of
rounding. Only ``scoring.final_score`` rounds, once, half-up.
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


def exact_sum(values: Iterable[Decimal]) -> Decimal:
    """Sum exactly, or raise ``decimal.DecimalException``."""
    with decimal.localcontext(exact_context()):
        return sum(values, Decimal(0))


def exact_abs_diff(a: Decimal, b: Decimal) -> Decimal:
    """``|a - b|`` exactly, or raise ``decimal.DecimalException``."""
    with decimal.localcontext(exact_context()):
        return abs(a - b)


def exact_mul(a: Decimal, b: Decimal) -> Decimal:
    """``a * b`` exactly, or raise ``decimal.DecimalException``."""
    with decimal.localcontext(exact_context()):
        return a * b
