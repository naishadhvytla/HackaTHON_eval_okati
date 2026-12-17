"""Asking for the judge's brief (DEC-127).

It happens after the result of the job is stored, in a transaction of its own. Whatever goes wrong
here, the result stays as it is and the judge works without a brief. It is asked for once.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Final

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.config import ModelPrice
from app.db.briefs import BriefStatus, StoredBrief, record_brief
from app.db.engine import describe_error
from app.db.jobs import hackathon_spending
from app.evaluation.adapters import CallResult, EvaluatorAdapter, EvaluatorCallError
from app.evaluation.budget import actual_cost, budget_allows
from app.evaluation.prompts import Message, new_boundary
from app.extensions.brief import Brief, Disagreement, brief_messages, read_brief

TIMEOUT_SECONDS: Final = 120.0

logger = logging.getLogger("dual_lens.worker")


@dataclass(frozen=True, slots=True)
class BriefRequest:
    """One project that a judge has to decide, with two valid answers about it."""

    job_id: uuid.UUID
    hackathon_id: uuid.UUID
    budget_cap: Decimal | None
    about: Disagreement


def _cost(
    advisor: EvaluatorAdapter,
    messages: list[Message],
    prices: Mapping[str, ModelPrice],
    result: CallResult | None = None,
) -> Decimal | None:
    """The real cost, or the estimate where the number of tokens is not known."""
    tokens = (None, None) if result is None else (result.prompt_tokens, result.completion_tokens)
    return actual_cost(
        [(advisor.model, *tokens)],
        prompt_chars=sum(len(message["content"]) for message in messages),
        prices=prices,
    )


async def _ask(
    advisor: EvaluatorAdapter,
    messages: list[Message],
    about: Disagreement,
    prices: Mapping[str, ModelPrice],
) -> StoredBrief:
    estimate = _cost(advisor, messages, prices)
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            result = await advisor.call(messages)
    except TimeoutError:
        return StoredBrief(BriefStatus.FAILED, advisor.model, problem="TIMEOUT", cost=estimate)
    except EvaluatorCallError as exc:
        return StoredBrief(BriefStatus.FAILED, advisor.model, problem=exc.kind.value, cost=estimate)
    found = read_brief(result.raw_text, about)
    is_ready = isinstance(found, Brief)
    return StoredBrief(
        status=BriefStatus.READY if is_ready else BriefStatus.REFUSED,
        model=advisor.model,
        problem=None if isinstance(found, Brief) else found.value,
        content=found.model_dump(mode="json") if isinstance(found, Brief) else None,
        raw_output=result.raw_text,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        cost=_cost(advisor, messages, prices, result),
    )


async def write_brief(
    engine: AsyncEngine,
    request: BriefRequest,
    advisor: EvaluatorAdapter,
    prices: Mapping[str, ModelPrice],
    clock: Callable[[AsyncConnection], Awaitable[datetime]],
) -> None:
    """It never raises: the judge can always work without it."""
    try:
        messages = brief_messages(request.about, new_boundary())
        async with engine.connect() as connection:
            spent = await hackathon_spending(connection, request.hackathon_id)
        estimate = _cost(advisor, messages, prices)
        budget = budget_allows(spent=spent, estimate=estimate, cap=request.budget_cap)
        if not budget.allowed:
            logger.warning("job %s: no brief: %s", request.job_id, budget.reason)
            return
        brief = await _ask(advisor, messages, request.about, prices)
        async with engine.begin() as connection:
            await record_brief(connection, request.job_id, brief, now=await clock(connection))
        logger.info("job %s: brief %s %s", request.job_id, brief.status.value, brief.problem or "")
    except Exception as exc:  # noqa: BLE001 - the result is stored, and nothing depends on this
        logger.error("job %s: no brief: %s", request.job_id, describe_error(exc))
