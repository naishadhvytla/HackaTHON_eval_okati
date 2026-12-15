"""Job support rules: idempotency key (DEC-38, TC-08) and budget cap (BD-14, DEC-61)."""

from decimal import Decimal

import pytest

from app.config import ModelPrice
from app.evaluation.budget import (
    BudgetCheck,
    actual_cost,
    budget_allows,
    estimate_job_cost,
)
from app.evaluation.idempotency import job_key

KEY_PARTS = {
    "submission_id": "sub-1",
    "package_hash": "sha256:" + "a" * 64,
    "rubric_version": "CAA-HACK-GEN@1.0",
    "prompt_version": "dual-lens-eval-1.0",
}
PRICES = {
    "model-a": ModelPrice(input=Decimal("3.00"), output=Decimal("15.00")),
    "model-b": ModelPrice(input=Decimal("1.00"), output=Decimal("4.00")),
}


def test_the_same_job_always_gets_the_same_key() -> None:
    assert job_key(**KEY_PARTS) == job_key(**KEY_PARTS)
    assert job_key(**KEY_PARTS).startswith("job:")


@pytest.mark.parametrize("field", sorted(KEY_PARTS))
def test_any_part_changes_the_key(field: str) -> None:
    assert job_key(**{**KEY_PARTS, field: KEY_PARTS[field] + "x"}) != job_key(**KEY_PARTS)


def test_key_parts_cannot_run_together() -> None:
    # "ab" + "c" must not collide with "a" + "bc".
    first = job_key(**{**KEY_PARTS, "submission_id": "ab", "package_hash": "c"})
    second = job_key(**{**KEY_PARTS, "submission_id": "a", "package_hash": "bc"})
    assert first != second


@pytest.mark.parametrize("field", sorted(KEY_PARTS))
def test_blank_key_parts_are_refused(field: str) -> None:
    with pytest.raises(ValueError, match="blank"):
        job_key(**{**KEY_PARTS, field: "  "})


def test_estimate_is_worst_case_for_both_evaluators_and_all_attempts() -> None:
    # 40,000 characters = 10,000 prompt tokens; 2,000 output tokens; 3 attempts each.
    # A: (10,000 * 3 + 2,000 * 15) / 1e6 = 0.06; B: (10,000 * 1 + 2,000 * 4) / 1e6 = 0.018.
    estimate = estimate_job_cost(
        prompt_chars=40_000, prices=PRICES, models=("model-a", "model-b"), max_attempts=3
    )
    assert estimate == Decimal("0.234")


def test_estimate_is_unknown_when_a_price_is_missing() -> None:
    estimate = estimate_job_cost(
        prompt_chars=10, prices=PRICES, models=("model-a", "x"), max_attempts=1
    )
    assert estimate is None


@pytest.mark.parametrize(
    ("spent", "estimate", "cap", "allowed", "reason"),
    [
        ("9.00", "1.00", "10.00", True, "within budget"),
        ("9.00", "1.01", "10.00", False, "BUDGET_CAP"),
        ("0", "5", None, True, "no budget cap set"),
        ("0", None, "10.00", False, "BUDGET_CAP"),
    ],
)
def test_budget_check(
    spent: str, estimate: str | None, cap: str | None, allowed: bool, reason: str
) -> None:
    check = budget_allows(
        spent=Decimal(spent),
        estimate=None if estimate is None else Decimal(estimate),
        cap=None if cap is None else Decimal(cap),
    )
    assert isinstance(check, BudgetCheck)
    assert check.allowed is allowed
    assert reason in check.reason


def test_unknown_earlier_spending_blocks_a_capped_hackathon() -> None:
    check = budget_allows(spent=None, estimate=Decimal(1), cap=Decimal(10))
    assert not check.allowed
    assert "BUDGET_CAP" in check.reason
    assert budget_allows(spent=None, estimate=Decimal(1), cap=None).allowed


def test_actual_cost_uses_token_counts_and_the_worst_case_when_they_are_missing() -> None:
    # A answered with known counts: (1,000 * 3 + 100 * 15) / 1e6 = 0.0045.
    # B timed out, and may still be billed: (10,000 * 1 + 2,000 * 4) / 1e6 = 0.018.
    cost = actual_cost(
        [("model-a", 1_000, 100), ("model-b", None, None)], prompt_chars=40_000, prices=PRICES
    )
    assert cost == Decimal("0.0225")


def test_actual_cost_is_unknown_without_a_price_and_zero_without_calls() -> None:
    assert actual_cost([("x", 1, 1)], prompt_chars=4, prices=PRICES) is None
    assert actual_cost([], prompt_chars=4, prices=PRICES) == 0
