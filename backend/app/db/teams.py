"""Forming a team, joining it with its code, and leaving it (FR-04, DEC-31).

A team gets its one draft submission when it is made. Whatever changes the team or its project locks
that submission first, so a team cannot grow while its project is being submitted. Afterwards its
members stay the same: their names were removed from the evidence, and the score is theirs.
"""

import secrets
import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final

from sqlalchemy import delete, func, insert, select
from sqlalchemy.dialects.postgresql import insert as insert_if_new
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.hackathons import find_hackathon, require_open
from app.db.models import (
    submission_files,
    submissions,
    team_members,
    teams,
    user_profiles,
)
from app.domain.refusals import NoAccessError, RefusedError
from app.domain.roles import Role
from app.domain.states import SubmissionState

# No I, O, 0 or 1: people read a code aloud. 32 letters and 10 places cannot be guessed.
_LETTERS: Final = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH: Final = 10
_IN_A_TEAM: Final = "You are already in a team for this hackathon."


def new_join_code() -> str:
    return "".join(secrets.choice(_LETTERS) for _ in range(CODE_LENGTH))


async def find_team(
    connection: AsyncConnection, hackathon_id: uuid.UUID, user_id: uuid.UUID
) -> Any:
    """The person's own team in this hackathon with its submission, or None."""
    found = await connection.execute(
        select(teams, submissions.c.id.label("submission_id"))
        .join(team_members, team_members.c.team_id == teams.c.id)
        .join(submissions, submissions.c.team_id == teams.c.id)
        .where(team_members.c.hackathon_id == hackathon_id, team_members.c.user_id == user_id)
    )
    return found.one_or_none()


async def team_people(connection: AsyncConnection, team_id: uuid.UUID) -> list[tuple[Any, str]]:
    """``(user ID, name)``, in the order in which they joined."""
    found = await connection.execute(
        select(team_members.c.user_id, user_profiles.c.display_name)
        .join(user_profiles, user_profiles.c.user_id == team_members.c.user_id)
        .where(team_members.c.team_id == team_id)
        .order_by(team_members.c.joined_at, team_members.c.user_id)
    )
    return [(row.user_id, row.display_name) for row in found]


async def form_team(
    connection: AsyncConnection,
    hackathon_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    name: str,
    now: datetime,
) -> None:
    hackathon = await find_hackathon(connection, hackathon_id)
    _check_may_take_part(hackathon, user_id, now)
    if await find_team(connection, hackathon_id, user_id) is not None:
        raise RefusedError(_IN_A_TEAM)
    made = await connection.execute(
        insert_if_new(teams)
        .values(hackathon_id=hackathon_id, name=name, join_code=new_join_code(), created_by=user_id)
        .on_conflict_do_nothing()
        .returning(teams.c.id)
    )
    team_id = made.scalar_one_or_none()
    if team_id is None:
        msg = "There is already a team with this name."
        raise RefusedError(msg)
    await _add_member(connection, team_id, hackathon_id, user_id)
    await connection.execute(insert(submissions).values(team_id=team_id, hackathon_id=hackathon_id))
    await _audit(connection, team_id, user_id, "team.formed", {}, now)


async def join_team(
    connection: AsyncConnection, user_id: uuid.UUID, *, code: str, now: datetime
) -> uuid.UUID:
    """Return the hackathon's ID.

    The connection must have no person set: somebody who is not in the team yet cannot see it, so
    everything is checked here.
    """
    found = await connection.execute(
        select(teams.c.id, teams.c.hackathon_id).where(teams.c.join_code == code)
    )
    team = found.one_or_none()
    if team is None:
        msg = "There is no team with this code."
        raise RefusedError(msg)
    await _lock_draft(connection, team.id)
    hackathon = await find_hackathon(connection, team.hackathon_id, locked=True)
    _check_may_take_part(hackathon, user_id, now)
    if await count_members(connection, team.id) >= hackathon.max_team_size:
        msg = "This team is full."
        raise RefusedError(msg)
    await _add_member(connection, team.id, team.hackathon_id, user_id)
    await _audit(connection, team.id, user_id, "team.joined", {}, now)
    return team.hackathon_id  # type: ignore[no-any-return]


async def leave_team(
    connection: AsyncConnection, hackathon_id: uuid.UUID, user_id: uuid.UUID, *, now: datetime
) -> None:
    """The last one to leave also deletes the team.

    The connection must have no person set: only who made a team may delete it, and that person may
    have left before.
    """
    team = await find_team(connection, hackathon_id, user_id)
    if team is None:
        raise NoAccessError
    team_id, submission_id = team.id, await _lock_draft(connection, team.id)
    mine = (team_members.c.team_id == team_id) & (team_members.c.user_id == user_id)
    if await connection.scalar(select(team_members.c.user_id).where(mine)) is None:
        raise NoAccessError  # a second click: the first one was done while this one waited
    require_open(await find_hackathon(connection, hackathon_id, locked=True), now)
    is_last = await count_members(connection, team_id) == 1
    if is_last:
        files = select(submission_files.c.id).where(
            submission_files.c.submission_id == submission_id
        )
        if (await connection.execute(files)).first() is not None:
            msg = "You are the last one in this team. Delete its files first."
            raise RefusedError(msg)
        await connection.execute(delete(submissions).where(submissions.c.id == submission_id))
    await connection.execute(delete(team_members).where(mine))
    if is_last:
        await connection.execute(delete(teams).where(teams.c.id == team_id))
    await _audit(connection, team_id, user_id, "team.left", {"team_deleted": is_last}, now)


async def count_members(connection: AsyncConnection, team_id: uuid.UUID) -> int:
    count = await connection.scalar(
        select(func.count()).select_from(team_members).where(team_members.c.team_id == team_id)
    )
    return count or 0


def _check_may_take_part(hackathon: Any, user_id: uuid.UUID, now: datetime) -> None:
    require_open(hackathon, now)
    if hackathon.owner_id == user_id:
        msg = "You organize this hackathon, so you cannot take part in it."
        raise RefusedError(msg)


async def _lock_draft(connection: AsyncConnection, team_id: uuid.UUID) -> uuid.UUID:
    found = await connection.execute(
        select(submissions.c.id, submissions.c.state)
        .where(submissions.c.team_id == team_id)
        .with_for_update()
    )
    submission = found.one_or_none()
    if submission is None:
        raise NoAccessError  # the last member has just left
    if submission.state != SubmissionState.DRAFT:
        msg = "This team has submitted its project, so its members can no longer change."
        raise RefusedError(msg)
    submission_id: uuid.UUID = submission.id
    return submission_id


async def _add_member(
    connection: AsyncConnection, team_id: uuid.UUID, hackathon_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    added = await connection.execute(
        insert_if_new(team_members)
        .values(team_id=team_id, hackathon_id=hackathon_id, user_id=user_id)
        .on_conflict_do_nothing()
    )
    if added.rowcount == 0:
        raise RefusedError(_IN_A_TEAM)


async def _audit(  # noqa: PLR0913, PLR0917 - who, what, where and when
    connection: AsyncConnection,
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    action: str,
    details: Mapping[str, object],
    now: datetime,
) -> None:
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(user_id),
        actor_role=Role.STUDENT.value,
        action=action,
        entity_type="team",
        entity_id=str(team_id),
        details=details,
    )
