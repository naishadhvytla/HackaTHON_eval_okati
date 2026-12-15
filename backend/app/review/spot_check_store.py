"""Drawing and recording the spot-check sample of one hackathon (FR-13, TC-28).

The sample is drawn once. Drawing again would let someone repeat the draw until it misses a job
they would rather hide.
"""

import random
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.models import evaluation_jobs, hackathons, spot_checks, submissions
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
    await connection.execute(  # two draws at once must not both see "no sample yet"
        select(hackathons.c.id).where(hackathons.c.id == hackathon_id).with_for_update()
    )
    in_hackathon = (
        select(evaluation_jobs.c.id)
        .join(submissions, submissions.c.id == evaluation_jobs.c.submission_id)
        .where(submissions.c.hackathon_id == hackathon_id)
    )
    drawn = await connection.scalar(
        select(spot_checks.c.id).where(spot_checks.c.job_id.in_(in_hackathon)).limit(1)
    )
    if drawn is not None:
        msg = "this hackathon's spot-check sample has already been drawn"
        raise ValueError(msg)
    finalized = await connection.scalars(
        in_hackathon.where(evaluation_jobs.c.state == JobState.AUTO_FINALIZED.value)
    )
    sample = select_for_spot_check(sorted(str(job_id) for job_id in finalized), share, rng)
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
