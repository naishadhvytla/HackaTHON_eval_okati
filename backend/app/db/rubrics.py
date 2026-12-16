"""Reading a rubric version back from the database (FR-03).

Its fingerprint is computed from exactly this, both when it is approved and when it is used.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.models import rubric_criteria, rubrics
from app.verification.models import Band, Criterion, Rubric


async def load_rubric(connection: AsyncConnection, rubric_id: uuid.UUID) -> Rubric:
    """ValueError if the criteria are not a valid rubric, for example if they do not total 100."""
    version = await connection.scalar(select(rubrics.c.version).where(rubrics.c.id == rubric_id))
    stored = await connection.execute(
        select(rubric_criteria)
        .where(rubric_criteria.c.rubric_id == rubric_id)
        .order_by(rubric_criteria.c.position)
    )
    return Rubric(
        rubric_id=str(rubric_id),
        version=str(version),
        criteria=tuple(
            Criterion(
                criterion_id=row.criterion_id,
                name=row.name,
                description=row.description,
                max_marks=row.max_marks,
                bands=tuple(Band(**band) for band in row.bands),
            )
            for row in stored
        ),
    )
