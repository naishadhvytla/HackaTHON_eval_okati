"""Rubric versions of a hackathon (FR-03, UC-06)."""

import uuid
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import AwareDatetime, BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.fields import NEEDS_TEXT, Form, Line, Paragraphs
from app.api.services import UseServices
from app.auth.signed_in import Organizer, SignedIn
from app.db import rubrics
from app.db.hackathons import find_hackathon
from app.db.jobs import database_time
from app.db.person import as_person
from app.domain.states import RubricState
from app.package.hashing import rubric_fingerprint
from app.verification.models import RUBRIC_TOTAL, Band, Criterion, Rubric
from app.verification.numeric import exact_sum

router = APIRouter(prefix="/hackathons/{hackathon_id}/rubrics", tags=["rubrics"])


class BandDetails(Form):
    label: Line
    description: Annotated[Paragraphs, Field(max_length=1_000), NEEDS_TEXT]


class CriterionDetails(Form):
    criterion_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,32}$")
    name: Line
    description: Annotated[Paragraphs, Field(max_length=2_000)] = ""
    max_marks: Decimal = Field(gt=0, le=100, max_digits=5, decimal_places=2)
    bands: list[BandDetails] = Field(default=[], max_length=10)


class RubricDraft(Form):
    """It may be unfinished. Only an approved version has to total exactly 100."""

    criteria: list[CriterionDetails] = Field(max_length=30)

    @field_validator("criteria")
    @classmethod
    def _all_different(cls, value: list[CriterionDetails]) -> list[CriterionDetails]:
        for names in ([c.criterion_id for c in value], [c.name.casefold() for c in value]):
            if len(set(names)) != len(names):
                msg = "Every criterion needs an ID and a name of its own."
                raise ValueError(msg)
        return value


class Approval(Form):
    """The fingerprint of the version the organizer has read."""

    fingerprint: str = Field(max_length=100)


class RubricView(BaseModel):
    id: uuid.UUID
    version: str
    state: RubricState
    criteria: list[CriterionDetails]
    total: str
    fingerprint: str | None = Field(description="None while the marks do not total exactly 100")
    approved_at: AwareDatetime | None


class RubricList(BaseModel):
    rubrics: list[RubricView]


async def _view(connection: AsyncConnection, row: Any) -> RubricView:
    criteria = await rubrics.load_criteria(connection, row.id)
    total = exact_sum(c.max_marks for c in criteria)
    fingerprint = row.fingerprint
    if fingerprint is None and total == RUBRIC_TOTAL:
        fingerprint = rubric_fingerprint(
            Rubric(rubric_id=str(row.id), version=row.version, criteria=criteria)
        )
    return RubricView(
        id=row.id,
        version=row.version,
        state=row.state,
        criteria=[CriterionDetails(**c.model_dump()) for c in criteria],
        total=str(total),
        fingerprint=fingerprint,
        approved_at=row.approved_at,
    )


@router.get("")
async def versions(hackathon_id: uuid.UUID, account: SignedIn, services: UseServices) -> RubricList:
    """Newest first. Only the organizer sees a draft."""
    async with as_person(services.engine, account.id) as connection:
        await find_hackathon(connection, hackathon_id)
        found = await rubrics.list_rubrics(connection, hackathon_id)
        return RubricList(rubrics=[await _view(connection, row) for row in found])


@router.put("/draft")
async def save_draft(
    hackathon_id: uuid.UUID, draft: RubricDraft, organizer: Organizer, services: UseServices
) -> RubricView:
    """Replace the draft, or begin the next version if there is none."""
    criteria = [
        Criterion(
            **c.model_dump(exclude={"bands"}),
            bands=tuple(Band(**band.model_dump()) for band in c.bands),
        )
        for c in draft.criteria
    ]
    async with as_person(services.engine, organizer.id) as connection:
        row = await rubrics.save_draft(connection, hackathon_id, organizer.id, criteria)
        return await _view(connection, row)


@router.post("/{rubric_id}/approve")
async def approve(
    hackathon_id: uuid.UUID,
    rubric_id: uuid.UUID,
    approval: Approval,
    organizer: Organizer,
    services: UseServices,
) -> RubricView:
    """It can never change again. The version approved before is superseded."""
    async with as_person(services.engine, organizer.id) as connection:
        row = await rubrics.approve_rubric(
            connection,
            hackathon_id,
            rubric_id,
            organizer.id,
            fingerprint=approval.fingerprint,
            now=await database_time(connection),
        )
        return await _view(connection, row)
