"""Asking for the judge's brief (DEC-127).

It happens after the result of the job is stored, in a transaction of its own. Whatever goes wrong
here, the result stays as it is and the judge works without a brief. It is asked for once.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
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
from app.extensions.brief import (
    MAX_BRIEF_CHARS,
    Brief,
    Disagreement,
    brief_messages,
    read_brief,
)

TIMEOUT_SECONDS: Final = 120.0

type Clock = Callable[[AsyncConnection], Awaitable[datetime]]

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
    """Whatever happens, the answer says what it has cost."""
    estimate = _cost(advisor, messages, prices)

    def failed(problem: str) -> StoredBrief:
        return StoredBrief(BriefStatus.FAILED, advisor.model, problem=problem, cost=estimate)

    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            result = await advisor.call(messages)
        found = read_brief(result.raw_text, about)
        cost = _cost(advisor, messages, prices, result)
    except TimeoutError:
        return failed("TIMEOUT")
    except EvaluatorCallError as exc:
        return failed(exc.kind.value)
    except asyncio.CancelledError:
        logger.error("a brief for up to %s US dollars was cut off and is not recorded", estimate)
        raise
    except Exception as exc:  # noqa: BLE001 - it may have been paid for, so it is recorded
        logger.error("a brief failed: %s", type(exc).__name__)
        return failed("DEFECT")
    is_ready = isinstance(found, Brief)
    return StoredBrief(
        status=BriefStatus.READY if is_ready else BriefStatus.REFUSED,
        model=advisor.model,
        problem=None if isinstance(found, Brief) else found.value,
        content=found.model_dump(mode="json") if isinstance(found, Brief) else None,
        raw_output=result.raw_text[:MAX_BRIEF_CHARS],
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        cost=cost,
    )


async def _store(engine: AsyncEngine, job_id: uuid.UUID, brief: StoredBrief, clock: Clock) -> None:
    async with engine.begin() as connection:
        await record_brief(connection, job_id, brief, now=await clock(connection))
    logger.info("job %s: brief %s %s", job_id, brief.status.value, brief.problem or "")


async def write_brief(
    engine: AsyncEngine,
    request: BriefRequest,
    advisor: EvaluatorAdapter,
    prices: Mapping[str, ModelPrice],
    clock: Clock,
) -> None:
    """It never raises: the judge can always work without it."""
    job_id = request.job_id
    brief = StoredBrief(BriefStatus.FAILED, advisor.model, problem="DEFECT", cost=Decimal(0))
    try:
        messages = brief_messages(request.about, new_boundary())
        async with engine.connect() as connection:
            spent = await hackathon_spending(connection, request.hackathon_id)
        estimate = _cost(advisor, messages, prices)
        budget = budget_allows(spent=spent, estimate=estimate, cap=request.budget_cap)
        if estimate is None or not budget.allowed:
            # Without a price the spending of the whole hackathon would be unknown afterwards.
            problem = "NO_PRICE" if estimate is None else "BUDGET"
            brief = replace(brief, problem=problem)
        else:
            brief = await _ask(advisor, messages, request.about, prices)
        await _store(engine, job_id, brief, clock)
    except Exception as exc:  # noqa: BLE001 - the result is stored, and nothing depends on this
        logger.error("job %s: the brief was not stored: %s", job_id, describe_error(exc))
        bare = StoredBrief(BriefStatus.FAILED, advisor.model, problem="NOT_STORED", cost=brief.cost)
        try:
            await _store(engine, job_id, bare, clock)
        except Exception as again:  # noqa: BLE001 - only the log is left
            logger.error(
                "job %s: a brief for %s US dollars is not recorded: %s",
                job_id,
                brief.cost,
                describe_error(again),
            )
