"""The briefs for judges (DEC-127). One for each job, and it never changes."""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.models import judge_briefs
from app.extensions.brief import BRIEF_VERSION


class BriefStatus(StrEnum):
    READY = "READY"
    REFUSED = "REFUSED"  # it broke a rule, so no judge sees it
    FAILED = "FAILED"  # there was no answer


@dataclass(frozen=True, slots=True)
class StoredBrief:
    status: BriefStatus
    model: str
    problem: str | None = None
    content: Mapping[str, Any] | None = None
    raw_output: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost: Decimal | None = None


async def record_brief(
    connection: AsyncConnection, job_id: uuid.UUID, brief: StoredBrief, *, now: datetime
) -> None:
    await connection.execute(
        insert(judge_briefs).values(
            job_id=job_id,
            model=brief.model,
            prompt_version=BRIEF_VERSION,
            status=brief.status.value,
            problem=brief.problem,
            content=brief.content,
            raw_output=brief.raw_output,
            prompt_tokens=brief.prompt_tokens,
            completion_tokens=brief.completion_tokens,
            cost=brief.cost,
        )
    )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=None,
        actor_role="system",
        action="brief.recorded",
        entity_type="evaluation_job",
        entity_id=str(job_id),
        details={
            "status": brief.status.value,
            "problem": brief.problem,
            "model": brief.model,
            "prompt_version": BRIEF_VERSION,
        },
    )
