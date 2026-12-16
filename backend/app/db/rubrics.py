"""Rubric versions: writing a draft, approving it, and reading it back (FR-03, UC-06).

The fingerprint is computed from what ``load_rubric`` returns, both when a version is approved and
when it is used. Each change locks the hackathon first, so an approval and the start of the
evaluation wait for each other.
"""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.hackathons import own_hackathon
from app.db.models import rubric_criteria, rubrics
from app.domain.refusals import NoAccessError, RefusedError
from app.domain.roles import Role
from app.domain.states import HackathonState, RubricState
from app.package.hashing import rubric_fingerprint
from app.verification.models import RUBRIC_TOTAL, Band, Criterion, Rubric
from app.verification.numeric import exact_sum


async def load_criteria(connection: AsyncConnection, rubric_id: uuid.UUID) -> tuple[Criterion, ...]:
    stored = await connection.execute(
        select(rubric_criteria)
        .where(rubric_criteria.c.rubric_id == rubric_id)
        .order_by(rubric_criteria.c.position)
    )
    return tuple(
        Criterion(
            criterion_id=row.criterion_id,
            name=row.name,
            description=row.description,
            max_marks=row.max_marks,
            bands=tuple(Band(**band) for band in row.bands),
        )
        for row in stored
    )


async def load_rubric(connection: AsyncConnection, rubric_id: uuid.UUID) -> Rubric:
    """ValueError if the criteria are not a valid rubric, for example if they do not total 100."""
    version = await connection.scalar(select(rubrics.c.version).where(rubrics.c.id == rubric_id))
    return Rubric(
        rubric_id=str(rubric_id),
        version=str(version),
        criteria=await load_criteria(connection, rubric_id),
    )


async def list_rubrics(connection: AsyncConnection, hackathon_id: uuid.UUID) -> Sequence[Any]:
    """All versions this person may see, newest first."""
    found = await connection.execute(
        select(rubrics)
        .where(rubrics.c.hackathon_id == hackathon_id)
        .order_by(rubrics.c.created_at.desc(), rubrics.c.version.desc())
    )
    return found.all()


async def _lock_before_evaluation(
    connection: AsyncConnection, hackathon_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    """Lock the hackathon, and refuse once its evaluation has started: all of its teams are scored
    with the same rubric (DEC-100).
    """
    hackathon = await own_hackathon(connection, hackathon_id, owner_id)
    if hackathon.state in (HackathonState.EVALUATION, HackathonState.COMPLETED):
        msg = "The evaluation has started, so the rubric can no longer change."
        raise RefusedError(msg)


async def save_draft(
    connection: AsyncConnection,
    hackathon_id: uuid.UUID,
    owner_id: uuid.UUID,
    criteria: Sequence[Criterion],
) -> Any:
    """Replace the draft version, or begin a new one. An approved version stays as it is."""
    await _lock_before_evaluation(connection, hackathon_id, owner_id)
    of_hackathon = rubrics.c.hackathon_id == hackathon_id
    found = await connection.execute(
        select(rubrics).where(of_hackathon, rubrics.c.state == RubricState.DRAFT.value)
    )
    draft = found.one_or_none()
    if draft is None:
        count = await connection.scalar(
            select(func.count()).select_from(rubrics).where(of_hackathon)
        )
        made = await connection.execute(
            insert(rubrics)
            .values(hackathon_id=hackathon_id, version=f"v{(count or 0) + 1}")
            .returning(rubrics)
        )
        draft = made.one()
    await connection.execute(delete(rubric_criteria).where(rubric_criteria.c.rubric_id == draft.id))
    if criteria:
        await connection.execute(
            insert(rubric_criteria),
            [
                criterion.model_dump() | {"rubric_id": draft.id, "position": position}
                for position, criterion in enumerate(criteria)
            ],
        )
    return draft


async def approve_rubric(  # noqa: PLR0913 - who, which, what they saw and when
    connection: AsyncConnection,
    hackathon_id: uuid.UUID,
    rubric_id: uuid.UUID,
    owner_id: uuid.UUID,
    *,
    fingerprint: str,
    now: datetime,
) -> Any:
    """``fingerprint`` is the one the organizer saw: nobody approves what they have not read."""
    await _lock_before_evaluation(connection, hackathon_id, owner_id)
    found = await connection.execute(
        select(rubrics)
        .where(rubrics.c.id == rubric_id, rubrics.c.hackathon_id == hackathon_id)
        .with_for_update()
    )
    draft = found.one_or_none()
    if draft is None:
        raise NoAccessError
    if draft.state != RubricState.DRAFT:
        is_approved = draft.state == RubricState.APPROVED
        msg = "This version is already approved." if is_approved else "There is a newer version."
        raise RefusedError(msg)
    total = exact_sum(c.max_marks for c in await load_criteria(connection, rubric_id))
    if total != RUBRIC_TOTAL:
        msg = f"The marks must total exactly 100. They total {total}."
        raise RefusedError(msg)
    if rubric_fingerprint(await load_rubric(connection, rubric_id)) != fingerprint:
        msg = "The rubric has changed since you opened it. Please read it again."
        raise RefusedError(msg)
    superseded = await connection.execute(
        update(rubrics)
        .where(
            rubrics.c.hackathon_id == hackathon_id, rubrics.c.state == RubricState.APPROVED.value
        )
        .values(state=RubricState.SUPERSEDED.value)
        .returning(rubrics.c.version)
    )
    before = superseded.scalar_one_or_none()
    approved = await connection.execute(
        update(rubrics)
        .where(rubrics.c.id == rubric_id)
        .values(
            state=RubricState.APPROVED.value,
            fingerprint=fingerprint,
            approved_by=owner_id,
            approved_at=now,
        )
        .returning(rubrics)
    )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(owner_id),
        actor_role=Role.ORGANIZER.value,
        action="rubric.approved",
        entity_type="rubric",
        entity_id=str(rubric_id),
        details={
            "hackathon_id": str(hackathon_id),
            "version": draft.version,
            "fingerprint": fingerprint,
            "supersedes": before,
        },
    )
    return approved.one()
