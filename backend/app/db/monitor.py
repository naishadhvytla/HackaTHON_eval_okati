"""What an organizer sees of the submissions and their evaluation (UC-07, UC-08)."""

import uuid
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.models import evaluation_jobs, submission_files, submissions, teams
from app.domain.states import SubmissionState

PAGE_SIZE: Final = 50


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
    query = (
        select(
            submissions.c.id,
            submissions.c.title,
            submissions.c.state,
            submissions.c.submitted_at,
            teams.c.name.label("team"),
            files.label("files"),
            evaluation_jobs.c.state.label("job_state"),
            evaluation_jobs.c.postponements,
            evaluation_jobs.c.issues,
        )
        .join(teams, teams.c.id == submissions.c.team_id)
        .join(evaluation_jobs, evaluation_jobs.c.submission_id == submissions.c.id, isouter=True)
        .where(submissions.c.hackathon_id == hackathon_id)
        .order_by(submissions.c.submitted_at.nulls_last(), submissions.c.id)
        .limit(PAGE_SIZE + 1)
        .offset((page - 1) * PAGE_SIZE)
    )
    if state is not None:
        query = query.where(submissions.c.state == state.value)
    rows = list(await connection.execute(query))
    return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE
