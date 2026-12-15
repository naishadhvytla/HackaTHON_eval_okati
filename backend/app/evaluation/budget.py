"""Per-hackathon budget cap (BD-14, DEC-61).

Before a job is sent, its worst-case cost is estimated:
- prompt tokens are estimated from the package's character count;
- a fixed output allowance is added;
- the total is priced for both evaluators, times the maximum number of attempts.

The job is sent only if the amount already spent plus this estimate stays within the cap.
Exactly at the cap is allowed.

If the cost, or what was already spent, is unknown because a price is missing, the job is not
sent. It goes to manual review with BUDGET_CAP (fail closed).

When the job ends, the estimate is replaced by its actual cost. A call with no token counts,
such as a timeout, may still be billed, so it is counted at the worst case.
"""

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from app.config import ModelPrice
from app.evaluation.cost import call_cost

CHARS_PER_TOKEN: Final = 4
OUTPUT_TOKENS_PER_CALL: Final = 2_000


@dataclass(frozen=True, slots=True)
class BudgetCheck:
    allowed: bool
    estimate: Decimal | None
    reason: str


def _prompt_tokens(prompt_chars: int) -> int:
    return math.ceil(prompt_chars / CHARS_PER_TOKEN)


def estimate_job_cost(
    *,
    prompt_chars: int,
    prices: Mapping[str, ModelPrice],
    models: tuple[str, str],
    max_attempts: int,
    output_tokens: int = OUTPUT_TOKENS_PER_CALL,
) -> Decimal | None:
    """Return the worst-case cost of one job, or None if any price is unknown."""
    total = Decimal(0)
    for model in models:
        cost = call_cost(prices, model, _prompt_tokens(prompt_chars), output_tokens)
        if cost is None:
            return None
        total += cost * max_attempts
    return total


def actual_cost(
    calls: Iterable[tuple[str, int | None, int | None]],
    *,
    prompt_chars: int,
    prices: Mapping[str, ModelPrice],
) -> Decimal | None:
    """Cost of the calls made, as (model, prompt tokens, completion tokens). None: no price."""
    total = Decimal(0)
    for model, prompt_tokens, completion_tokens in calls:
        cost = call_cost(
            prices,
            model,
            _prompt_tokens(prompt_chars) if prompt_tokens is None else prompt_tokens,
            OUTPUT_TOKENS_PER_CALL if completion_tokens is None else completion_tokens,
        )
        if cost is None:
            return None
        total += cost
    return total


def budget_allows(
    *, spent: Decimal | None, estimate: Decimal | None, cap: Decimal | None
) -> BudgetCheck:
    if cap is None:
        return BudgetCheck(True, estimate, "no budget cap set for this hackathon")
    if spent is None:
        return BudgetCheck(False, estimate, "BUDGET_CAP: earlier spending is unknown")
    if estimate is None:
        return BudgetCheck(False, None, "BUDGET_CAP: the cost cannot be estimated")
    if spent + estimate > cap:
        return BudgetCheck(False, estimate, "BUDGET_CAP: the job would exceed the cap")
    return BudgetCheck(True, estimate, "within budget")
