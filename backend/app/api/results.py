"""Spot check, release, corrections, and what a team sees.

FR-13, FR-15, FR-16, UC-04, UC-17, UC-18, TC-22 to TC-24.
"""

import uuid
from datetime import datetime
from typing import Final

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.fields import Form, Justification, Score, number
from app.api.hackathons import HackathonView, move
from app.api.services import UseServices
from app.auth.signed_in import Organizer, SignedIn, Student
from app.db.configuration import load_configuration
from app.db.hackathons import own_hackathon
from app.db.jobs import database_time
from app.db.person import as_person
from app.db.submissions import count_by_state, find_own_submission
from app.domain.refusals import RefusedError
from app.domain.roles import Role
from app.domain.states import HackathonState, SubmissionState
from app.review.comparison import Review, load_of_submission
from app.review.feedback import all_for_team, for_team
from app.review.release import correct_score, release_results
from app.review.spot_check_store import draw_spot_check

MOST_AT_ONCE: Final = 200  # in one request

router = APIRouter(tags=["results"])


# ---------------------------------------------------------------- the organizer
class Sample(BaseModel):
    population: int
    selected: int


class ReleaseRequest(Form):
    """Without IDs, every result that is ready."""

    submission_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=200)


class Released(BaseModel):
    released: int
    waiting: int = Field(description="Not released yet. Repeat the request if some are ready")


class CorrectionRequest(Form):
    previous_score: Score | None = Field(description="The score the person saw")
    new_score: Score
    justification: Justification


@router.post("/hackathons/{hackathon_id}/spot-check")
async def draw(hackathon_id: uuid.UUID, organizer: Organizer, services: UseServices) -> Sample:
    """Choose the results for the spot check. It happens once, and then nothing more can start."""
    async with as_person(services.engine, organizer.id) as connection:
        hackathon = await own_hackathon(connection, hackathon_id, organizer.id)
        if hackathon.state != HackathonState.EVALUATION:
            msg = "The evaluation has not started, or the hackathon is completed."
            raise RefusedError(msg)
        counts = await count_by_state(connection, hackathon_id)
        if counts.get(SubmissionState.SUBMITTED):
            msg = "Some projects have not been evaluated yet. Start them first."
            raise RefusedError(msg)
        settings = await load_configuration(connection, services.defaults, services.models)
        sample = await draw_spot_check(
            connection,
            hackathon_id=hackathon_id,
            share=settings.spot_check_share,
            actor_id=str(organizer.id),
            actor_role=Role.ORGANIZER.value,
            now=await database_time(connection),
        )
    return Sample(population=sample.population, selected=len(sample.selected))


@router.post("/hackathons/{hackathon_id}/release")
async def release(
    hackathon_id: uuid.UUID,
    organizer: Organizer,
    services: UseServices,
    wanted: ReleaseRequest | None = None,
) -> Released:
    """The teams see their results from now on and get an email. It cannot be taken back."""
    async with as_person(services.engine, organizer.id) as connection:
        hackathon = await own_hackathon(connection, hackathon_id, organizer.id)
        released, waiting = await release_results(
            connection,
            hackathon,
            organizer.id,
            None if wanted is None else wanted.submission_ids,
            most=MOST_AT_ONCE,
            now=await database_time(connection),
        )
    return Released(released=released, waiting=waiting)


@router.post("/hackathons/{hackathon_id}/complete")
async def complete(
    hackathon_id: uuid.UUID, organizer: Organizer, services: UseServices
) -> HackathonView:
    """Once every result is released. Scores can still be corrected."""
    return await move(services, hackathon_id, organizer, HackathonState.COMPLETED)


@router.post("/submissions/{submission_id}/corrections", status_code=201)
async def correct(
    submission_id: uuid.UUID,
    correction: CorrectionRequest,
    account: SignedIn,
    services: UseServices,
) -> None:
    """For the organizer and administrators. Earlier scores and the AI outputs stay as they are."""
    async with as_person(services.engine, account.id) as connection:
        now = await database_time(connection)
        await correct_score(
            connection, submission_id, account.id, account.roles, **dict(correction), now=now
        )


# ---------------------------------------------------------------- the team
class CriterionFeedback(BaseModel):
    name: str
    max_marks: str
    feedback: list[str | None] = Field(
        description="Of AI review 1 and AI review 2. Null: no feedback available"
    )


class ReviewSummary(BaseModel):
    strengths: list[str]
    improvements: list[str]


class ResultView(BaseModel):
    """No criterion scores, evidence, diagnostics, justifications or names of models (DEC-25)."""

    score: str | None = Field(description="Null if there was nothing to evaluate")
    is_corrected: bool = Field(description="Since the release")
    judge_comment: str | None
    criteria: list[CriterionFeedback]
    reviews: list[ReviewSummary] = Field(description="AI review 1 and AI review 2")


def _result(review: Review, released_at: datetime) -> ResultView:
    comment = review.decision and review.decision.student_comment
    both = [review.evaluations[name] for name in ("A", "B")]

    def feedback(criterion_id: str) -> list[str | None]:
        scored = [evaluation.scores.get(criterion_id) for evaluation in both]
        return [None if one is None else for_team(one.feedback) for one in scored]

    return ResultView(
        score=number(review.score),
        is_corrected=any(made.corrected_at > released_at for made in review.corrections),
        judge_comment=comment and for_team(comment),
        criteria=[
            CriterionFeedback(
                name=criterion.name,
                max_marks=str(criterion.max_marks),
                feedback=feedback(criterion.criterion_id),
            )
            for criterion in review.criteria
        ],
        reviews=[
            ReviewSummary(
                strengths=all_for_team(e.output.strengths if e.output else ()),
                improvements=all_for_team(e.output.improvements if e.output else ()),
            )
            for e in both
        ],
    )


@router.get("/submissions/{submission_id}/result")
async def result(submission_id: uuid.UUID, student: Student, services: UseServices) -> ResultView:
    """For the team only, and only after the release (TC-24)."""
    async with as_person(services.engine, student.id) as connection:
        submission = await find_own_submission(connection, submission_id, student.id)
        if submission.state != SubmissionState.RELEASED:
            msg = "The result has not been released yet."
            raise RefusedError(msg)
    # Teams have no access to these tables, not even now: they hold the notes of the judge as well.
    async with services.engine.connect() as connection:
        review = await load_of_submission(connection, submission_id)
    return _result(review, submission.released_at)
