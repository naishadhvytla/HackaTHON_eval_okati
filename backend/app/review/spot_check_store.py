"""Drawing and recording the spot-check sample of one hackathon (FR-13, TC-28).

The sample is drawn once, after every job has finished. Drawing again would let someone repeat
the draw until it misses a job they would rather hide, and a job that finished later could never be
drawn. The draw itself is recorded, so a draw that selected nothing also counts.
"""

import random
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.models import evaluation_jobs, hackathons, spot_checks, submissions
from app.domain.refusals import RefusedError
from app.domain.states import JobState
from app.review.spot_check import SpotCheckSample, select_for_spot_check


async def draw_spot_check(  # noqa: PLR0913 - ids, actor and time, all by keyword
    connection: AsyncConnection,
    *,
    hackathon_id: uuid.UUID,
    share: Decimal,
    actor_id: str,
    actor_role: str,
    now: datetime,
    rng: random.Random | None = None,
) -> SpotCheckSample:
    """Choose a random share of the auto-finalized jobs and log the draw."""
    this_hackathon = hackathons.c.id == hackathon_id
    drawn_at = await connection.execute(  # the lock makes two draws at once wait for each other
        select(hackathons.c.spot_check_drawn_at)
        .where(this_hackathon)
        .with_for_update(key_share=True)
    )
    if drawn_at.scalar_one() is not None:
        msg = "The spot check has already been drawn."
        raise RefusedError(msg)
    in_hackathon = (
        select(evaluation_jobs.c.id)
        .join(submissions, submissions.c.id == evaluation_jobs.c.submission_id)
        .where(submissions.c.hackathon_id == hackathon_id)
    )
    running = await connection.scalar(
        in_hackathon.where(evaluation_jobs.c.state == JobState.PENDING.value).limit(1)
    )
    if running is not None:
        msg = "Some projects are still being evaluated."
        raise RefusedError(msg)
    finalized = await connection.scalars(
        in_hackathon.where(evaluation_jobs.c.state == JobState.AUTO_FINALIZED.value)
    )
    sample = select_for_spot_check(sorted(str(job_id) for job_id in finalized), share, rng)
    await connection.execute(
        update(hackathons).where(this_hackathon).values(spot_check_drawn_at=now)
    )
    if sample.selected:
        await connection.execute(
            insert(spot_checks),
            [
                {
                    "job_id": uuid.UUID(job_id),
                    "method": sample.method,
                    "share": sample.share,
                    "selected_at": now,
                }
                for job_id in sample.selected
            ],
        )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=actor_id,
        actor_role=actor_role,
        action="spot_check.drawn",
        entity_type="hackathon",
        entity_id=str(hackathon_id),
        details={
            "population": sample.population,
            "share": sample.share,
            "method": sample.method,
            "selected": list(sample.selected),
        },
    )
    return sample
