"""Forming, joining and leaving a team (FR-04, DEC-31)."""

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.fields import Form, Line
from app.api.ratelimit import LIMITS
from app.api.services import UseServices
from app.auth.signed_in import SignedIn, Student, limited_by_person
from app.db import teams
from app.db.jobs import database_time
from app.db.person import as_person

router = APIRouter(tags=["teams"])
limited = [Depends(limited_by_person(LIMITS.change_team))]


class NewTeam(Form):
    name: Line


class JoinCode(Form):
    code: str = Field(min_length=1, max_length=40)


class Member(BaseModel):
    id: uuid.UUID
    name: str


class TeamView(BaseModel):
    id: uuid.UUID
    hackathon_id: uuid.UUID
    name: str
    join_code: str
    members: list[Member]
    submission_id: uuid.UUID


async def _view(
    connection: AsyncConnection, hackathon_id: uuid.UUID, user_id: uuid.UUID
) -> TeamView:
    team = await teams.find_team(connection, hackathon_id, user_id)
    people = await teams.team_people(connection, team.id)
    return TeamView(
        id=team.id,
        hackathon_id=team.hackathon_id,
        name=team.name,
        join_code=team.join_code,
        members=[Member(id=member, name=name) for member, name in people],
        submission_id=team.submission_id,
    )


@router.get("/hackathons/{hackathon_id}/team")
async def show(
    hackathon_id: uuid.UUID, account: SignedIn, services: UseServices
) -> TeamView | None:
    """The own team in this hackathon, or null."""
    async with as_person(services.engine, account.id) as connection:
        if await teams.find_team(connection, hackathon_id, account.id) is None:
            return None
        return await _view(connection, hackathon_id, account.id)


@router.post("/hackathons/{hackathon_id}/team", status_code=201, dependencies=limited)
async def form(
    hackathon_id: uuid.UUID, new: NewTeam, student: Student, services: UseServices
) -> TeamView:
    async with as_person(services.engine, student.id) as connection:
        now = await database_time(connection)
        await teams.form_team(connection, hackathon_id, student.id, name=new.name, now=now)
        return await _view(connection, hackathon_id, student.id)


@router.post("/teams/join", dependencies=limited)
async def join(given: JoinCode, student: Student, services: UseServices) -> TeamView:
    """Spaces, dashes and small letters in the code do not matter."""
    code = "".join(ch for ch in given.code.upper() if ch.isalnum())
    # Nobody can see a team before being in it, so this step runs without naming the person.
    async with services.engine.begin() as connection:
        now = await database_time(connection)
        hackathon_id = await teams.join_team(connection, student.id, code=code, now=now)
    async with as_person(services.engine, student.id) as connection:
        return await _view(connection, hackathon_id, student.id)


@router.delete("/hackathons/{hackathon_id}/team/me", status_code=204, dependencies=limited)
async def leave(hackathon_id: uuid.UUID, student: Student, services: UseServices) -> None:
    """The last one to leave also deletes the team."""
    async with services.engine.begin() as connection:  # ``leave_team`` says why
        now = await database_time(connection)
        await teams.leave_team(connection, hackathon_id, student.id, now=now)
