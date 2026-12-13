"""Per-call cost from token counts and configured prices (BD-14 groundwork)."""

from decimal import Decimal

from app.config import ModelPrice
from app.evaluation.cost import call_cost

PRICES = {"model-a": ModelPrice(input=Decimal("3.00"), output=Decimal("15.00"))}


def test_cost_is_tokens_times_price_per_million() -> None:
    # 1,000 input tokens at $3/M plus 2,000 output tokens at $15/M = 0.003 + 0.030.
    assert call_cost(PRICES, "model-a", 1_000, 2_000) == Decimal("0.033")


def test_unknown_model_or_missing_tokens_has_no_cost_estimate() -> None:
    assert call_cost(PRICES, "unknown", 10, 10) is None
    assert call_cost(PRICES, "model-a", None, 10) is None
