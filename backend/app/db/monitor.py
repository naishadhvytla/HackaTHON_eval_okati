"""What an organizer sees of the submissions and their evaluation (UC-07, UC-08)."""

import uuid
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.models import (
    evaluation_jobs,
    review_assignments,
    submission_files,
    submissions,
    teams,
    user_profiles,
)
from app.domain.states import SubmissionState

PAGE_SIZE: Final = 50
_ORDER: Final = (submissions.c.submitted_at.nulls_last(), submissions.c.id)


async def list_submissions(
    connection: AsyncConnection,
    hackathon_id: uuid.UUID,
    *,
    state: SubmissionState | None,
    page: int,
) -> tuple[list[Any], bool]:
    """One page, in the order in which they were submitted, drafts last. Also whether there are
    more.
    """
    files = (
        select(func.count())
        .select_from(submission_files)
        .where(submission_files.c.submission_id == submissions.c.id)
        .scalar_subquery()
    )
    # The page is chosen first. Otherwise the two functions would be asked for every submission.
    page_of_ids = (
        select(submissions.c.id)
        .where(submissions.c.hackathon_id == hackathon_id)
        .order_by(*_ORDER)
        .limit(PAGE_SIZE + 1)
        .offset((page - 1) * PAGE_SIZE)
    )
    if state is not None:
        page_of_ids = page_of_ids.where(submissions.c.state == state.value)
    query = (
        select(
            submissions.c.id,
            submissions.c.title,
            submissions.c.state,
            submissions.c.submitted_at,
            teams.c.name.label("team"),
            files.label("files"),
            evaluation_jobs.c.id.label("job_id"),
            evaluation_jobs.c.state.label("job_state"),
            evaluation_jobs.c.postponements,
            evaluation_jobs.c.issues,
            func.current_score(submissions.c.id).label("score"),
            func.release_waits_for(submissions.c.id).label("waiting_for"),
            user_profiles.c.display_name.label("judge"),
        )
        .join(teams, teams.c.id == submissions.c.team_id)
        .join(evaluation_jobs, evaluation_jobs.c.submission_id == submissions.c.id, isouter=True)
        .join(
            review_assignments,
            review_assignments.c.job_id == evaluation_jobs.c.id,
            isouter=True,
        )
        .join(
            user_profiles,
            user_profiles.c.user_id == review_assignments.c.judge_id,
            isouter=True,
        )
        .where(submissions.c.id.in_(page_of_ids))
        .order_by(*_ORDER)
    )
    rows = list(await connection.execute(query))
    return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE
