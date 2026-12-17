"""Everything that is stored about one evaluation, for the judge and for the team (FR-14, FR-16)."""

import json
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.briefs import BriefStatus
from app.db.models import (
    corrections,
    criterion_scores,
    evaluation_jobs,
    evaluation_packages,
    evaluations,
    evidence_references,
    hackathons,
    judge_briefs,
    manual_reviews,
    review_assignments,
    spot_checks,
    submissions,
    verification_results,
)
from app.db.rubrics import load_criteria
from app.db.submissions import is_member
from app.domain.refusals import NoAccessError, RefusedError
from app.domain.roles import Role
from app.domain.states import JobState
from app.verification.gates import ValidationStatus
from app.verification.models import Criterion, EvaluatorOutput
from app.verification.parsing import parse_evaluator_output


@dataclass(frozen=True, slots=True)
class Evaluation:
    """One evaluator. ``output`` and ``scores`` exist only if its answer was VALID (DEC-44)."""

    row: Any
    output: EvaluatorOutput | None
    scores: Mapping[str, Any]  # by criterion
    evidence: Mapping[str, list[str]]  # by criterion


@dataclass(frozen=True, slots=True)
class Review:
    job: Any
    verification: Any
    evaluations: Mapping[str, Evaluation]  # A and B
    criteria: tuple[Criterion, ...]
    package: Mapping[str, Any]  # empty without evidence, or once the text has been deleted
    decision: Any
    brief: Any  # only one that a judge may see
    spot_check: Any
    corrections: list[Any]
    score: Any


async def load_for_judge(
    connection: AsyncConnection, job_id: uuid.UUID, viewer_id: uuid.UUID, roles: Iterable[Role]
) -> Review:
    """For the assigned judge, the organizer and administrators. A team never gets this."""
    held = set(roles)
    found = await connection.execute(
        select(
            hackathons.c.owner_id,
            review_assignments.c.judge_id,
            submissions.c.team_id,
            evaluation_jobs.c.state,
        )
        .select_from(evaluation_jobs)
        .join(submissions, submissions.c.id == evaluation_jobs.c.submission_id)
        .join(hackathons, hackathons.c.id == submissions.c.hackathon_id)
        .join(review_assignments, review_assignments.c.job_id == evaluation_jobs.c.id, isouter=True)
        .where(evaluation_jobs.c.id == job_id)
    )
    people = found.one_or_none()
    if people is None or not (
        (people.judge_id == viewer_id and Role.JUDGE in held)
        or (people.owner_id == viewer_id and Role.ORGANIZER in held)
        or Role.ADMINISTRATOR in held
    ):
        raise NoAccessError
    if await is_member(connection, people.team_id, viewer_id):
        raise NoAccessError  # an administrator can also be a student (DEC-30)
    if people.state == JobState.PENDING:
        msg = "This project is still being evaluated."
        raise RefusedError(msg)
    return await load(connection, job_id)


async def load_of_submission(connection: AsyncConnection, submission_id: uuid.UUID) -> Review:
    """The caller has to know who is asking, and what that person may see of it."""
    found = await connection.execute(
        select(evaluation_jobs.c.id).where(evaluation_jobs.c.submission_id == submission_id)
    )
    return await load(connection, found.scalar_one())


async def load(connection: AsyncConnection, job_id: uuid.UUID) -> Review:
    async def one(table: Any, column: Any) -> Any:
        return (await connection.execute(select(table).where(column == job_id))).one_or_none()

    found = await connection.execute(
        select(evaluation_jobs, submissions.c.title, evaluation_packages.c.package_json)
        .join(submissions, submissions.c.id == evaluation_jobs.c.submission_id)
        .join(
            evaluation_packages,
            evaluation_packages.c.id == evaluation_jobs.c.package_id,
            isouter=True,
        )
        .where(evaluation_jobs.c.id == job_id)
    )
    job = found.one()
    made = await connection.execute(
        select(corrections)
        .where(corrections.c.submission_id == job.submission_id)
        .order_by(corrections.c.corrected_at)
    )
    return Review(
        job=job,
        verification=await one(verification_results, verification_results.c.job_id),
        evaluations=await _evaluations(connection, job_id),
        criteria=await load_criteria(connection, job.rubric_id),
        package=json.loads(job.package_json) if job.package_json else {},
        decision=await one(manual_reviews, manual_reviews.c.job_id),
        brief=await _brief(connection, job_id),
        spot_check=await one(spot_checks, spot_checks.c.job_id),
        corrections=list(made),
        score=await connection.scalar(select(func.current_score(job.submission_id))),
    )


async def _brief(connection: AsyncConnection, job_id: uuid.UUID) -> Any:
    found = await connection.execute(
        select(judge_briefs.c.model, judge_briefs.c.content)
        .where(judge_briefs.c.job_id == job_id)
        .where(judge_briefs.c.status == BriefStatus.READY.value)
    )
    return found.one_or_none()


async def _evaluations(connection: AsyncConnection, job_id: uuid.UUID) -> dict[str, Evaluation]:
    found = await connection.execute(select(evaluations).where(evaluations.c.job_id == job_id))
    return {row.evaluator: await _evaluation(connection, row) for row in found}


async def _evaluation(connection: AsyncConnection, row: Any) -> Evaluation:
    scored = await connection.execute(
        select(criterion_scores).where(criterion_scores.c.evaluation_id == row.id)
    )
    scores = {score.criterion_id: score for score in scored}
    cited = await connection.execute(
        select(criterion_scores.c.criterion_id, evidence_references.c.unit_id)
        .join(
            evidence_references, evidence_references.c.criterion_score_id == criterion_scores.c.id
        )
        .where(criterion_scores.c.evaluation_id == row.id)
        .order_by(evidence_references.c.unit_id)
    )
    evidence: dict[str, list[str]] = {name: [] for name in scores}
    for reference in cited:
        evidence[reference.criterion_id].append(reference.unit_id)
    is_valid = row.validation_status == ValidationStatus.VALID
    output = parse_evaluator_output(row.raw_output).output if is_valid else None
    return Evaluation(row=row, output=output, scores=scores, evidence=evidence)
