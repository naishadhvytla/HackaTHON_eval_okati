"""Hackathons: browsing them, and organizing one's own (FR-02, UC-02, UC-05)."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Final

from fastapi import APIRouter, Query
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    Field,
    ValidationInfo,
    field_validator,
)

from app.api.fields import NEEDS_TEXT, Form, Line, Paragraphs, number
from app.api.services import UseServices
from app.auth.accounts import Account
from app.auth.signed_in import Organizer, SignedIn
from app.db import hackathons
from app.db.jobs import database_time
from app.db.person import as_person
from app.domain.states import HackathonState

router = APIRouter(prefix="/hackathons", tags=["hackathons"])
_FIRST_YEAR: Final = 2000
_LAST_YEAR: Final = 2100
type Page = Annotated[int, Query(ge=1, le=10_000)]


def _sensible(value: datetime) -> datetime:
    """The very first and last moments do not exist in every timezone."""
    if not _FIRST_YEAR <= value.year <= _LAST_YEAR:
        msg = f"Enter a date between {_FIRST_YEAR} and {_LAST_YEAR}."
        raise ValueError(msg)
    return value


Moment = Annotated[AwareDatetime, AfterValidator(_sensible)]


class HackathonDetails(Form):
    """Saving replaces everything, so a field that is left out becomes empty."""

    title: Line
    description: Paragraphs = ""
    problem_statement: Annotated[Paragraphs, NEEDS_TEXT]
    starts_at: Moment | None = None
    submission_deadline: Moment | None = None
    min_team_size: int = Field(default=1, ge=1, le=50)
    max_team_size: int = Field(ge=1, le=50)
    # US dollars for the evaluators of the whole hackathon. None means no cap.
    budget_cap: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)

    @field_validator("submission_deadline")
    @classmethod
    def _after_the_start(cls, value: Any, info: ValidationInfo) -> Any:
        start = info.data.get("starts_at")
        if value is not None and start is not None and value <= start:
            msg = "The deadline must be after the start."
            raise ValueError(msg)
        return value

    @field_validator("max_team_size")
    @classmethod
    def _not_below_the_minimum(cls, value: int, info: ValidationInfo) -> int:
        if value < info.data.get("min_team_size", 1):
            msg = "The largest team cannot be smaller than the smallest."
            raise ValueError(msg)
        return value


class HackathonView(BaseModel):
    id: uuid.UUID
    title: str
    description: str
    problem_statement: str
    state: HackathonState
    starts_at: AwareDatetime | None
    submission_deadline: AwareDatetime | None
    min_team_size: int
    max_team_size: int
    is_own: bool
    budget_cap: str | None = Field(description="Only the organizer sees it")


class HackathonPage(BaseModel):
    hackathons: list[HackathonView]
    has_more: bool


def _view(row: Any, account: Account) -> HackathonView:
    is_own = row.owner_id == account.id
    cap = row.budget_cap if is_own else None
    return HackathonView(
        **{
            name: getattr(row, name)
            for name in HackathonView.model_fields
            if name not in {"is_own", "budget_cap"}
        },
        is_own=is_own,
        budget_cap=number(cap),
    )


@router.get("")
async def browse(
    account: SignedIn,
    services: UseServices,
    *,
    owned: bool = False,
    every: bool = False,
    page: Page = 1,
) -> HackathonPage:
    """The open ones and those one takes part in, or with ``owned`` the ones one organizes. With
    ``every``, an administrator also finds those that are closed (FR-17).
    """
    async with as_person(services.engine, account.id) as connection:
        found, has_more = await hackathons.list_hackathons(
            connection, account.id, owned=owned, every=every, page=page
        )
    return HackathonPage(hackathons=[_view(row, account) for row in found], has_more=has_more)


@router.get("/{hackathon_id}")
async def show(hackathon_id: uuid.UUID, account: SignedIn, services: UseServices) -> HackathonView:
    async with as_person(services.engine, account.id) as connection:
        return _view(await hackathons.find_hackathon(connection, hackathon_id), account)


@router.post("", status_code=201)
async def create(
    details: HackathonDetails, organizer: Organizer, services: UseServices
) -> HackathonView:
    """It starts as a draft, which nobody else sees."""
    async with as_person(services.engine, organizer.id) as connection:
        now = await database_time(connection)
        made = await hackathons.create_hackathon(
            connection, organizer.id, details.model_dump(), now
        )
    return _view(made, organizer)


@router.put("/{hackathon_id}")
async def edit(
    hackathon_id: uuid.UUID,
    details: HackathonDetails,
    organizer: Organizer,
    services: UseServices,
) -> HackathonView:
    async with as_person(services.engine, organizer.id) as connection:
        now = await database_time(connection)
        made = await hackathons.edit_hackathon(
            connection, hackathon_id, organizer.id, details.model_dump(), now
        )
    return _view(made, organizer)


async def move(
    services: UseServices, hackathon_id: uuid.UUID, organizer: Account, target: HackathonState
) -> HackathonView:
    async with as_person(services.engine, organizer.id) as connection:
        now = await database_time(connection)
        moved = await hackathons.move_hackathon(connection, hackathon_id, organizer.id, target, now)
    return _view(moved, organizer)


@router.post("/{hackathon_id}/publish")
async def publish(
    hackathon_id: uuid.UUID, organizer: Organizer, services: UseServices
) -> HackathonView:
    return await move(services, hackathon_id, organizer, HackathonState.PUBLISHED)


@router.post("/{hackathon_id}/close")
async def close(
    hackathon_id: uuid.UUID, organizer: Organizer, services: UseServices
) -> HackathonView:
    """Close the submissions for good, even before the deadline. The web page asks first."""
    return await move(services, hackathon_id, organizer, HackathonState.SUBMISSIONS_CLOSED)
