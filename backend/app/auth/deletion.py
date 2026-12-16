"""Deleting an account (DEC-87, NFR-06).

An account that nothing refers to is deleted with its profile and roles. If it has a history, such
as a team or a decision, its row stays, because scores and reviews refer to it. Then the address,
the name and the roles go, and nobody can tell any more who it was.

The login at Supabase is a separate account. It has to be deleted there.
"""

import uuid
from datetime import datetime
from typing import Final

from sqlalchemy import and_, delete, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.auth.accounts import LastAdministratorError, NotAdministratorError, UnknownPersonError
from app.db.models import (
    evaluation_jobs,
    hackathons,
    notification_outbox,
    review_assignments,
    spot_checks,
    submissions,
    team_members,
    user_profiles,
    user_roles,
    users,
)
from app.domain.refusals import RefusedError
from app.domain.roles import Role
from app.domain.states import HackathonState, JobState, SubmissionState

# ".invalid" can never be a real domain (RFC 2606).
_ANONYMOUS: Final = "@deleted.invalid"


async def delete_account(
    connection: AsyncConnection, user_id: uuid.UUID, administrator_id: uuid.UUID, now: datetime
) -> bool:
    """Return True if the account is gone, and False if it was made anonymous."""
    await connection.execute(text("LOCK TABLE user_roles IN SHARE ROW EXCLUSIVE MODE"))
    administrators = set(
        await connection.scalars(
            select(user_roles.c.user_id).where(user_roles.c.role == Role.ADMINISTRATOR.value)
        )
    )
    if administrator_id not in administrators:
        raise NotAdministratorError
    email = await connection.scalar(
        select(users.c.email).where(users.c.id == user_id).with_for_update()
    )
    if email is None or email.endswith(_ANONYMOUS):
        raise UnknownPersonError
    if administrators == {user_id}:
        raise LastAdministratorError
    await _check_not_needed(connection, user_id)
    await connection.execute(
        delete(notification_outbox).where(notification_outbox.c.recipient_id == user_id)
    )
    is_deleted = await _delete_or_anonymize(connection, user_id)
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(administrator_id),
        actor_role=Role.ADMINISTRATOR.value,
        action="account.deleted",
        entity_type="user",
        entity_id=str(user_id),
        details={"is_anonymous": not is_deleted},
    )
    return is_deleted


async def _check_not_needed(connection: AsyncConnection, user_id: uuid.UUID) -> None:
    """A member's name has to be known until the evidence is frozen without it (DEC-90)."""
    found = await connection.execute(
        select(submissions.c.state, hackathons.c.state.label("stage"))
        .join(team_members, team_members.c.team_id == submissions.c.team_id)
        .join(hackathons, hackathons.c.id == submissions.c.hackathon_id)
        .where(team_members.c.user_id == user_id)
    )
    for project in found:
        if project.state in (SubmissionState.SUBMITTED, SubmissionState.UNDER_EVALUATION):
            msg = "A project of this person is still being evaluated."
            raise RefusedError(msg)
        if project.state == SubmissionState.DRAFT and project.stage == HackathonState.PUBLISHED:
            msg = "This person has to leave their team in an open hackathon first."
            raise RefusedError(msg)
    open_review = await connection.execute(
        select(review_assignments.c.id)
        .join(evaluation_jobs, evaluation_jobs.c.id == review_assignments.c.job_id)
        .join(spot_checks, spot_checks.c.job_id == evaluation_jobs.c.id, isouter=True)
        .where(review_assignments.c.judge_id == user_id)
        .where(
            or_(
                evaluation_jobs.c.state == JobState.SENT_FOR_REVIEW.value,
                and_(spot_checks.c.id.is_not(None), spot_checks.c.outcome.is_(None)),
            )
        )
        .limit(1)
    )
    if open_review.first() is not None:
        msg = "This person still has a project to judge. Another judge has to be assigned first."
        raise RefusedError(msg)
    owned = await connection.execute(
        select(hackathons.c.id)
        .where(hackathons.c.owner_id == user_id)
        .where(hackathons.c.state != HackathonState.COMPLETED.value)
        .limit(1)
    )
    if owned.first() is not None:
        msg = "This person organizes a hackathon that is not completed."
        raise RefusedError(msg)


async def _delete_or_anonymize(connection: AsyncConnection, user_id: uuid.UUID) -> bool:
    """The database knows best whether anything refers to the account."""
    try:
        async with connection.begin_nested():
            await connection.execute(delete(users).where(users.c.id == user_id))
    except IntegrityError:
        await connection.execute(
            update(users).where(users.c.id == user_id).values(email=f"{user_id}{_ANONYMOUS}")
        )
        await connection.execute(delete(user_profiles).where(user_profiles.c.user_id == user_id))
        await connection.execute(delete(user_roles).where(user_roles.c.user_id == user_id))
        return False
    return True
