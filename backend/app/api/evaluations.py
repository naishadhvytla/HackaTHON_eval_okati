"""Starting the evaluation of a hackathon and following it (FR-07, UC-07, UC-08)."""

import uuid
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, Field

from app.api.fields import Form, number
from app.api.ratelimit import LIMITS
from app.api.services import Services, UseServices
from app.auth.signed_in import Organizer, limited_by_person
from app.db import hackathons, monitor, submissions
from app.db.jobs import database_time
from app.db.person import as_person
from app.domain.refusals import RefusedError
from app.domain.roles import Role
from app.domain.states import HackathonState, JobState, SubmissionState
from app.evaluation.start import start_evaluation
from app.review.release import WaitingFor

STEP: Final = 20  # projects started in one transaction, so that others can write in between
MOST_AT_ONCE: Final = 200  # in one request, which takes a few seconds

router = APIRouter(prefix="/hackathons/{hackathon_id}", tags=["evaluations"])


class StartRequest(Form):
    """Without IDs, every submitted project that has no evaluation yet."""

    submission_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=1_000)


class Started(BaseModel):
    started: int = Field(description="New evaluations. Those that were started before do not count")
    remaining: int


class JobView(BaseModel):
    id: uuid.UUID
    state: JobState
    postponements: int
    issues: list[str]


class SubmissionRow(BaseModel):
    id: uuid.UUID
    team: str
    title: str | None
    state: SubmissionState
    submitted_at: AwareDatetime | None
    files: int
    job: JobView | None
    score: str | None
    waiting_for: WaitingFor | None = Field(description="What has to happen before the release")
    judge: str | None = Field(description="The name of the assigned judge")


class SubmissionPage(BaseModel):
    submissions: list[SubmissionRow]
    has_more: bool
    counts: dict[SubmissionState, int]


@router.post(
    "/evaluations",
    status_code=202,
    dependencies=[Depends(limited_by_person(LIMITS.start_evaluation))],
)
async def start(
    hackathon_id: uuid.UUID,
    organizer: Organizer,
    services: UseServices,
    wanted: StartRequest | None = None,
) -> Started:
    """The worker does the rest. Starting a project again changes nothing (TC-08). A large hackathon
    needs several requests: repeat this one until nothing remains.
    """
    chosen = None if wanted is None else wanted.submission_ids
    async with as_person(services.engine, organizer.id) as connection:
        hackathon = await hackathons.own_hackathon(connection, hackathon_id, organizer.id)
        if hackathon.state in (HackathonState.DRAFT, HackathonState.PUBLISHED):
            msg = "Close the submissions first."
            raise RefusedError(msg)
        if hackathon.state == HackathonState.SUBMISSIONS_CLOSED:
            if not await submissions.list_ready(connection, hackathon_id, chosen):
                msg = "No project has been submitted."
                raise RefusedError(msg)
            now = await database_time(connection)
            await hackathons.move_hackathon(
                connection, hackathon_id, organizer.id, HackathonState.EVALUATION, now
            )
    count = 0
    while True:
        started, remaining = await _start_some(services, hackathon_id, organizer.id, chosen)
        count += started
        if not remaining or count >= MOST_AT_ONCE:
            return Started(started=count, remaining=remaining)


async def _start_some(
    services: Services,
    hackathon_id: uuid.UUID,
    owner_id: uuid.UUID,
    chosen: list[uuid.UUID] | None,
) -> tuple[int, int]:
    """``(started, remaining)``, in one transaction.

    The hackathon is locked first, so two requests take turns. Only then the projects are listed, so
    the worker is not busy with any of them, and nobody waits for each other in a circle. The lock
    also checks the owner. No person is named: the personal rules would look through all submissions
    again for every single start.
    """
    async with services.engine.begin() as connection:
        await hackathons.own_hackathon(connection, hackathon_id, owner_id)
        ready = await submissions.list_ready(connection, hackathon_id, chosen)
        for submission_id in ready[:STEP]:
            await start_evaluation(
                connection,
                submission_id=submission_id,
                actor_id=str(owner_id),
                actor_role=Role.ORGANIZER.value,
                now=await database_time(connection),
            )
    return len(ready[:STEP]), len(ready[STEP:])


def _row(row: Any) -> SubmissionRow:
    job = None
    if row.job_state is not None:
        job = JobView(
            id=row.job_id,
            state=row.job_state,
            postponements=row.postponements,
            issues=row.issues,
        )
    return SubmissionRow(
        id=row.id,
        team=row.team,
        title=row.title,
        state=row.state,
        submitted_at=row.submitted_at,
        files=row.files,
        job=job,
        score=number(row.score),
        waiting_for=row.waiting_for,
        judge=row.judge,
    )


@router.get("/submissions")
async def follow(
    hackathon_id: uuid.UUID,
    organizer: Organizer,
    services: UseServices,
    *,
    state: SubmissionState | None = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
) -> SubmissionPage:
    async with as_person(services.engine, organizer.id) as connection:
        await hackathons.require_owner(connection, hackathon_id, organizer.id)
        found, has_more = await monitor.list_submissions(
            connection, hackathon_id, state=state, page=page
        )
        counts = await submissions.count_by_state(connection, hackathon_id)
    return SubmissionPage(
        submissions=[_row(row) for row in found],
        has_more=has_more,
        counts={SubmissionState(name): number for name, number in counts.items()},
    )
