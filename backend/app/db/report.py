"""Everything the report of a hackathon is made of (FR-17)."""

import uuid

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.models import (
    corrections,
    evaluation_jobs,
    evaluations,
    judge_briefs,
    manual_reviews,
    review_assignments,
    spot_checks,
    submissions,
    teams,
    user_profiles,
    verification_results,
)
from app.domain.states import SubmissionState
from app.reports.hackathon import Evaluation, Project
from app.review.spot_check import SpotCheckOutcome
from app.verification.decide import Decision
from app.verification.gates import ValidationStatus


async def load_projects(connection: AsyncConnection, hackathon_id: uuid.UUID) -> list[Project]:
    """Every submission, in the order in which they were submitted, drafts last."""
    corrected = (
        select(func.count())
        .select_from(corrections)
        .where(corrections.c.submission_id == submissions.c.id)
        .scalar_subquery()
    )
    jobs, results = evaluation_jobs.c, verification_results.c
    query = (
        select(
            teams.c.name.label("team"),
            submissions.c.title,
            submissions.c.state,
            results.decision,
            results.reasons,
            results.sa,
            results.sb,
            results.d,
            func.current_score(submissions.c.id).label("score"),
            user_profiles.c.display_name.label("judge"),
            manual_reviews.c.id.is_not(None).label("is_decided"),
            spot_checks.c.id.is_not(None).label("is_spot_check"),
            spot_checks.c.outcome.label("spot_check"),
            corrected.label("corrections"),
            case(
                (judge_briefs.c.id.is_(None), jobs.cost), else_=jobs.cost + judge_briefs.c.cost
            ).label("cost"),
        )
        .join(teams, teams.c.id == submissions.c.team_id)
        .outerjoin(evaluation_jobs, jobs.submission_id == submissions.c.id)
        .outerjoin(verification_results, results.job_id == jobs.id)
        .outerjoin(manual_reviews, manual_reviews.c.job_id == jobs.id)
        .outerjoin(review_assignments, review_assignments.c.job_id == jobs.id)
        .outerjoin(user_profiles, user_profiles.c.user_id == review_assignments.c.judge_id)
        .outerjoin(spot_checks, spot_checks.c.job_id == jobs.id)
        .outerjoin(judge_briefs, judge_briefs.c.job_id == jobs.id)
        .where(submissions.c.hackathon_id == hackathon_id)
        .order_by(submissions.c.submitted_at.nulls_last(), submissions.c.id)
    )
    return [
        Project(
            team=row.team,
            title=row.title,
            state=SubmissionState(row.state),
            decision=None if row.decision is None else Decision(row.decision),
            reasons=tuple(row.reasons or ()),
            sa=row.sa,
            sb=row.sb,
            d=row.d,
            score=row.score,
            judge=row.judge,
            is_decided=row.is_decided,
            is_spot_check=row.is_spot_check,
            spot_check=None if row.spot_check is None else SpotCheckOutcome(row.spot_check),
            corrections=row.corrections,
            cost=row.cost,
        )
        for row in await connection.execute(query)
    ]


async def load_evaluations(
    connection: AsyncConnection, hackathon_id: uuid.UUID
) -> list[Evaluation]:
    """Without the answers themselves, which are large and not needed for any number."""
    of = evaluations.c
    query = (
        select(
            of.evaluator,
            of.provider,
            of.model_requested,
            of.outcome,
            of.validation_status,
            of.failure_kind,
            of.attempts,
        )
        .join(evaluation_jobs, evaluation_jobs.c.id == of.job_id)
        .join(submissions, submissions.c.id == evaluation_jobs.c.submission_id)
        .where(submissions.c.hackathon_id == hackathon_id)
    )
    return [
        Evaluation(
            evaluator=row.evaluator,
            provider=row.provider,
            model=row.model_requested,
            outcome=row.outcome,
            status=None
            if row.validation_status is None
            else ValidationStatus(row.validation_status),
            failure=row.failure_kind,
            attempts=row.attempts,
        )
        for row in await connection.execute(query)
    ]
