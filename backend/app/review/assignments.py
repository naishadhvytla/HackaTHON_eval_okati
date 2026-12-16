"""Judges: who may judge, and who is assigned (FR-14, UC-09).

An organizer assigns one judge to each result that needs one: a case the rule sent to a judge, or a
result drawn for the spot check. Nobody judges in a hackathon they take part in.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import case, delete, exists, insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.hackathons import own_hackathon
from app.db.models import (
    evaluation_jobs,
    hackathons,
    review_assignments,
    spot_checks,
    submissions,
    team_members,
    user_profiles,
    user_roles,
)
from app.db.submissions import find_submission
from app.domain.refusals import RefusedError
from app.domain.roles import Role
from app.domain.states import JobState
from app.notifications.outbox import queue_emails


async def list_judges(connection: AsyncConnection, hackathon_id: uuid.UUID) -> list[Any]:
    """Everyone with the role, by name, and whether they take part in this hackathon."""
    takes_part = exists().where(
        team_members.c.user_id == user_roles.c.user_id, team_members.c.hackathon_id == hackathon_id
    )
    found = await connection.execute(
        select(
            user_roles.c.user_id.label("id"),
            user_profiles.c.display_name.label("name"),
            takes_part.label("takes_part"),
        )
        .join(user_profiles, user_profiles.c.user_id == user_roles.c.user_id)
        .where(user_roles.c.role == Role.JUDGE.value)
        .order_by(user_profiles.c.display_name, user_roles.c.user_id)
    )
    return list(found)


async def assign_judge(
    connection: AsyncConnection,
    submission_id: uuid.UUID,
    judge_id: uuid.UUID,
    organizer_id: uuid.UUID,
    now: datetime,
) -> None:
    """Assign a judge, or replace the one who has not answered yet."""
    submission = await find_submission(connection, submission_id)
    hackathon = await own_hackathon(connection, submission.hackathon_id, organizer_id)
    job_id = await _waiting_job(connection, submission_id)
    judge = next((j for j in await list_judges(connection, hackathon.id) if j.id == judge_id), None)
    if judge is None:
        msg = "This person is not a judge."
        raise RefusedError(msg)
    if judge.takes_part:
        msg = "This judge takes part in this hackathon."
        raise RefusedError(msg)
    previous = await connection.scalar(
        select(review_assignments.c.judge_id).where(review_assignments.c.job_id == job_id)
    )
    if previous == judge_id:
        return
    await connection.execute(
        delete(review_assignments).where(review_assignments.c.job_id == job_id)
    )
    await connection.execute(
        insert(review_assignments).values(
            job_id=job_id, judge_id=judge_id, assigned_by=organizer_id, assigned_at=now
        )
    )
    await queue_emails(
        connection,
        recipients=[judge_id],
        template="review_assigned",
        hackathon=hackathon.title,
        now=now,
    )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(organizer_id),
        actor_role=Role.ORGANIZER.value,
        action="review.assigned",
        entity_type="submission",
        entity_id=str(submission_id),
        details={
            "job_id": str(job_id),
            "judge_id": str(judge_id),
            "previous_judge_id": None if previous is None else str(previous),
        },
    )


async def _waiting_job(connection: AsyncConnection, submission_id: uuid.UUID) -> uuid.UUID:
    """The job, locked, so that it cannot be decided while its judge is replaced."""
    found = await connection.execute(
        select(evaluation_jobs.c.id, evaluation_jobs.c.state)
        .where(evaluation_jobs.c.submission_id == submission_id)
        .with_for_update(key_share=True)
    )
    job = found.one_or_none()
    if job is None or job.state == JobState.PENDING:
        msg = "This project has not been evaluated yet."
        raise RefusedError(msg)
    if job.state == JobState.FINALIZED:
        msg = "A judge has already decided about this project."
        raise RefusedError(msg)
    if job.state == JobState.AUTO_FINALIZED:
        check = await connection.execute(
            select(spot_checks.c.outcome).where(spot_checks.c.job_id == job.id)
        )
        drawn = check.one_or_none()
        if drawn is None or drawn.outcome is not None:
            msg = "This result does not need a judge."
            raise RefusedError(msg)
    job_id: uuid.UUID = job.id
    return job_id


async def list_reviews(connection: AsyncConnection, judge_id: uuid.UUID) -> list[Any]:
    """What this judge has to do and has done, oldest first. It does not say whose work it is."""
    is_check = spot_checks.c.id.is_not(None)
    found = await connection.execute(
        select(
            review_assignments.c.job_id,
            review_assignments.c.assigned_at,
            submissions.c.title,
            hackathons.c.title.label("hackathon"),
            case((is_check, "SPOT_CHECK"), else_="DECISION").label("kind"),
            case(
                (is_check, spot_checks.c.outcome.is_not(None)),
                else_=evaluation_jobs.c.state == JobState.FINALIZED.value,
            ).label("is_done"),
        )
        .join(evaluation_jobs, evaluation_jobs.c.id == review_assignments.c.job_id)
        .join(submissions, submissions.c.id == evaluation_jobs.c.submission_id)
        .join(hackathons, hackathons.c.id == submissions.c.hackathon_id)
        .join(spot_checks, spot_checks.c.job_id == evaluation_jobs.c.id, isouter=True)
        .where(review_assignments.c.judge_id == judge_id)
        .order_by(review_assignments.c.assigned_at, review_assignments.c.job_id)
    )
    return list(found)
