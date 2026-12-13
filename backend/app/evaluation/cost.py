"""Cost of one evaluator call, from its token counts and the configured prices (BD-14)."""

from collections.abc import Mapping
from decimal import Decimal
from typing import Final

from app.config import ModelPrice

_PER_MILLION: Final = Decimal(1_000_000)


def call_cost(
    prices: Mapping[str, ModelPrice],
    model: str,
    prompt_tokens: int | None,
    completion_tokens: int | None,
) -> Decimal | None:
    """Return the US-dollar cost of one call, or None if the price or token counts are unknown."""
    price = prices.get(model)
    if price is None or prompt_tokens is None or completion_tokens is None:
        return None
    total = Decimal(prompt_tokens) * price.input + Decimal(completion_tokens) * price.output
    return total / _PER_MILLION
