"""Releasing results to the teams, and correcting a score (FR-15, FR-16, UC-17, UC-18).

The database says what a result still waits for (``release_waits_for``) and which score counts
(``current_score``). Both are also asked by its own rules, so they exist only once.
"""

import uuid
from collections.abc import Collection, Iterable, Sequence
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Final

from sqlalchemy import Select, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.models import corrections, hackathons, submissions, team_members, user_profiles
from app.db.submissions import is_member
from app.domain.refusals import NoAccessError, RefusedError
from app.domain.roles import Role
from app.domain.states import SubmissionState
from app.notifications.outbox import queue_emails

_DECIDED: Final = frozenset({SubmissionState.AUTO_FINALIZED, SubmissionState.FINALIZED})
_FINAL: Final = _DECIDED | {SubmissionState.RELEASED}


class WaitingFor(StrEnum):
    """The answers of the database function ``release_waits_for``."""

    EVALUATION = "EVALUATION"
    JUDGE = "JUDGE"
    SPOT_CHECK_DRAW = "SPOT_CHECK_DRAW"
    SPOT_CHECK = "SPOT_CHECK"
    CORRECTION = "CORRECTION"


WAITS_FOR: Final = {
    WaitingFor.EVALUATION: "This project has no final score yet: it has not been evaluated.",
    WaitingFor.JUDGE: "This project has no final score yet: a judge has to decide.",
    WaitingFor.SPOT_CHECK_DRAW: "Draw the spot check first.",
    WaitingFor.SPOT_CHECK: "This result was drawn for the spot check and has not been checked.",
    WaitingFor.CORRECTION: "The judge disagrees with this result. Answer with a correction first.",
}


async def release_results(  # noqa: PLR0913 - which results, by whom and how many
    connection: AsyncConnection,
    hackathon: Any,
    organizer_id: uuid.UUID,
    wanted: Sequence[uuid.UUID] | None,
    *,
    most: int,
    now: datetime,
) -> tuple[int, int]:
    """``(released, waiting)``. Without ``wanted``, every result that is ready. The hackathon must
    be locked.
    """
    hidden = (
        select(submissions.c.id, submissions.c.team_id, submissions.c.state)
        .where(submissions.c.hackathon_id == hackathon.id)
        .where(submissions.c.state != SubmissionState.DRAFT.value)
        .order_by(submissions.c.submitted_at, submissions.c.id)
    )
    if wanted is not None:
        hidden = hidden.where(submissions.c.id.in_(wanted))
        if len((await connection.execute(hidden)).all()) < len(set(wanted)):
            raise NoAccessError
    hidden = hidden.where(submissions.c.state != SubmissionState.RELEASED.value)
    waits_for = func.release_waits_for(submissions.c.id)
    if wanted is not None:
        obstacle = await connection.scalar(
            hidden.with_only_columns(waits_for).where(waits_for.is_not(None)).limit(1)
        )
        if obstacle is not None:
            raise RefusedError(WAITS_FOR[WaitingFor(obstacle)])
    ready = await _ready(connection, hidden, most)
    if ready:
        await _release(connection, hackathon.title, organizer_id, ready, now)
    waiting = await connection.scalar(select(func.count()).select_from(hidden.subquery()))
    return len(ready), waiting or 0


async def _ready(connection: AsyncConnection, hidden: Select[Any], most: int) -> list[Any]:
    """Up to ``most`` results that wait for nothing. They are looked at in portions, because asking
    the two functions about every submission of a large hackathon takes long.
    """
    decided = hidden.where(submissions.c.state.in_([state.value for state in _DECIDED]))
    ids = [row.id for row in await connection.execute(decided)]
    ready: list[Any] = []
    for start in range(0, len(ids), most):
        found = await connection.execute(
            hidden.add_columns(func.current_score(submissions.c.id).label("score"))
            .where(submissions.c.id.in_(ids[start : start + most]))
            .where(func.release_waits_for(submissions.c.id).is_(None))
        )
        ready += found.all()
        if len(ready) >= most:
            break
    return ready[:most]


async def _release(
    connection: AsyncConnection,
    hackathon_title: str,
    organizer_id: uuid.UUID,
    ready: Sequence[Any],
    now: datetime,
) -> None:
    await connection.execute(
        update(submissions)
        .where(submissions.c.id.in_([row.id for row in ready]))
        .values(state=SubmissionState.RELEASED.value, updated_at=now)
    )
    teams = [row.team_id for row in ready]
    await _tell(connection, teams, "results_released", hackathon_title, now)
    for row in ready:
        await append_audit(
            connection,
            occurred_at=now,
            actor_id=str(organizer_id),
            actor_role=Role.ORGANIZER.value,
            action="result.released",
            entity_type="submission",
            entity_id=str(row.id),
            details={"from": row.state, "score": row.score},
        )


async def _tell(
    connection: AsyncConnection,
    teams: Iterable[uuid.UUID],
    template: str,
    hackathon_title: str,
    now: datetime,
) -> None:
    members = await connection.scalars(
        select(team_members.c.user_id)
        .join(user_profiles, user_profiles.c.user_id == team_members.c.user_id)  # not if deleted
        .where(team_members.c.team_id.in_(teams))
    )
    await queue_emails(
        connection,
        recipients=members.all(),
        template=template,
        hackathon=hackathon_title,
        now=now,
    )


async def correct_score(  # noqa: PLR0913 - which score, from what to what, why and by whom
    connection: AsyncConnection,
    submission_id: uuid.UUID,
    actor_id: uuid.UUID,
    roles: Collection[Role],
    *,
    previous_score: Decimal | None,
    new_score: Decimal,
    justification: str,
    now: datetime,
) -> None:
    """A new record. ``previous_score`` is what the person saw, so nobody overwrites a correction
    they do not know about.
    """
    found = await connection.execute(
        select(submissions, hackathons.c.owner_id, hackathons.c.title.label("hackathon"))
        .join(hackathons, hackathons.c.id == submissions.c.hackathon_id)
        .where(submissions.c.id == submission_id)
        .with_for_update(key_share=True, of=submissions)
    )
    project = found.one_or_none()
    is_owner = project is not None and project.owner_id == actor_id and Role.ORGANIZER in roles
    if project is None or not (is_owner or Role.ADMINISTRATOR in roles):
        raise NoAccessError
    if await is_member(connection, project.team_id, actor_id):
        msg = "You cannot correct the score of your own team."
        raise RefusedError(msg)
    if project.state not in _FINAL:
        msg = "This project has no final score yet."
        raise RefusedError(msg)
    current = await connection.scalar(select(func.current_score(submission_id)))
    if current != previous_score:
        now_it_is = "empty" if current is None else current
        msg = f"The score is now {now_it_is}. Look at it again before you change it."
        raise RefusedError(msg)
    waits_for = await connection.scalar(select(func.release_waits_for(submission_id)))
    if new_score == current and waits_for != WaitingFor.CORRECTION:
        msg = "The new score is the same as the present one."
        raise RefusedError(msg)
    await connection.execute(
        insert(corrections).values(
            submission_id=submission_id,
            previous_score=previous_score,
            new_score=new_score,
            justification=justification,
            corrected_by=actor_id,
        )
    )
    if project.state == SubmissionState.RELEASED:
        await _tell(connection, [project.team_id], "result_corrected", project.hackathon, now)
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(actor_id),
        actor_role=(Role.ORGANIZER if is_owner else Role.ADMINISTRATOR).value,
        action="score.corrected",
        entity_type="submission",
        entity_id=str(submission_id),
        details={"previous_score": previous_score, "new_score": new_score},
    )
