"""Settings, the audit log and deleting accounts (UC-13, UC-14, FR-18, DEC-87).

Accounts and roles are in ``app.api.accounts``.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from app.api.accounts import explained
from app.api.fields import Form, Justification
from app.api.ratelimit import LIMITS
from app.api.services import UseServices
from app.audit.store import (
    finished_jobs_without_audit,
    has_row,
    last_row,
    search_events,
    verify_stored_chain,
)
from app.auth.deletion import delete_account
from app.auth.signed_in import Administrator, limited_by_person
from app.db.benchmarks import approve_run, list_runs
from app.db.configuration import (
    change_setting,
    latest_changes,
    load_configuration,
)
from app.db.jobs import database_time
from app.db.person import as_person
from app.domain.settings import Setting
from app.evaluation.prompts import PROMPT_VERSION

router = APIRouter(prefix="/admin", tags=["admin"])


# ---------------------------------------------------------------- settings
class SettingView(BaseModel):
    key: Setting
    value: str
    in_effect: str = Field(
        description="Differs from the value if automatic finalization was switched on, but there "
        "is no accepted benchmark of the present models"
    )
    default: str
    justification: str | None = Field(description="Of the latest change")
    changed_at: AwareDatetime | None


class SettingList(BaseModel):
    settings: list[SettingView]


class SettingChange(Form):
    value: str = Field(min_length=1, max_length=20)
    justification: Justification


@router.get("/settings")
async def settings(administrator: Administrator, services: UseServices) -> SettingList:
    async with as_person(services.engine, administrator.id) as connection:
        changes = await latest_changes(connection)
        present = await load_configuration(connection, services.defaults, services.models)
    views = []
    for setting in Setting:
        row, default = changes.get(setting), services.defaults.text(setting)
        views.append(
            SettingView(
                key=setting,
                value=default if row is None else row.new_value,
                in_effect=present.text(setting),
                default=default,
                justification=row and row.justification,
                changed_at=row and row.changed_at,
            )
        )
    return SettingList(settings=views)


@router.put("/settings/{key}", status_code=204)
async def change(
    key: Setting, wanted: SettingChange, administrator: Administrator, services: UseServices
) -> None:
    """It counts from the next evaluation on."""
    async with as_person(services.engine, administrator.id) as connection:
        await change_setting(
            connection,
            key,
            wanted.value,
            justification=wanted.justification,
            administrator_id=administrator.id,
            defaults=services.defaults,
            models=services.models,
            has_advisor=services.has_advisor,
            now=await database_time(connection),
        )


# ---------------------------------------------------------------- benchmarks
class ApprovalView(BaseModel):
    approved_at: AwareDatetime
    is_exception: bool
    justification: str | None = Field(description="Only of an exception")


class BenchmarkView(BaseModel):
    id: uuid.UUID
    created_at: AwareDatetime
    model_a: str
    model_b: str
    prompt_version: str
    gold_set: str = Field(description="The fingerprint of the gold set")
    metrics: dict[str, Any]
    meets_all: bool = Field(description="All five targets, with a set that is large enough")
    is_present: bool = Field(description="Whether it is about the present models and prompt")
    approval: ApprovalView | None


class BenchmarkList(BaseModel):
    runs: list[BenchmarkView]


class BenchmarkApproval(Form):
    """Without a reason the run is accepted, with one an exception is approved."""

    justification: Justification | None


@router.get("/benchmarks")
async def benchmarks(administrator: Administrator, services: UseServices) -> BenchmarkList:
    async with as_person(services.engine, administrator.id) as connection:
        rows = await list_runs(connection)
    present = (*services.models, PROMPT_VERSION)
    return BenchmarkList(
        runs=[
            BenchmarkView(
                id=row.id,
                created_at=row.created_at,
                model_a=row.model_a,
                model_b=row.model_b,
                prompt_version=row.prompt_version,
                gold_set=row.gold_set,
                metrics=row.metrics,
                meets_all=row.meets_all,
                is_present=(row.model_a, row.model_b, row.prompt_version) == present,
                approval=None
                if row.approved_at is None
                else ApprovalView(
                    approved_at=row.approved_at,
                    is_exception=row.justification is not None,
                    justification=row.justification,
                ),
            )
            for row in rows
        ]
    )


@router.post("/benchmarks/{run_id}/approval", status_code=204)
async def approve(
    run_id: uuid.UUID,
    approval: BenchmarkApproval,
    administrator: Administrator,
    services: UseServices,
) -> None:
    """After this, automatic finalization can be switched on in the settings."""
    async with as_person(services.engine, administrator.id) as connection:
        await approve_run(
            connection,
            run_id,
            justification=approval.justification,
            administrator_id=administrator.id,
            now=await database_time(connection),
        )


# ---------------------------------------------------------------- the audit log
class EventView(BaseModel):
    """Everything but the number is null if somebody has destroyed the row."""

    sequence: int
    is_readable: bool = True
    occurred_at: AwareDatetime | None = None
    actor_id: str | None = None
    actor_role: str | None = None
    action: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    details: dict[str, Any] | None = None


def _event(row: Any) -> EventView:
    try:
        event = EventView.model_validate_json(row.event_json)
    except ValidationError:
        return EventView(sequence=row.sequence, is_readable=False)
    if event.action is None:
        return EventView(sequence=row.sequence, is_readable=False)
    return event.model_copy(update={"sequence": row.sequence, "is_readable": True})


class EventPage(BaseModel):
    events: list[EventView]
    next_before: int | None = Field(description="For the next page, or null if there is none")


class ChainRequest(Form):
    """An anchor of an earlier check shows whether the end of the log was cut off since."""

    anchor: str | None = Field(default=None, pattern=r"^[0-9]{1,18}:[0-9a-f]{64}$")


class ChainView(BaseModel):
    is_intact: bool
    checked: int
    first_bad_sequence: int | None
    jobs_without_event: int
    matches_anchor: bool | None = Field(description="Null if none was given")
    anchor: str | None = Field(description="Keep it outside the database for a later comparison")


@router.get("/audit")
async def audit(
    administrator: Administrator,
    services: UseServices,
    action: Annotated[str | None, Query(max_length=100)] = None,
    entity_id: Annotated[str | None, Query(max_length=100)] = None,
    before: Annotated[int | None, Query(ge=1)] = None,
) -> EventPage:
    """Newest first."""
    async with as_person(services.engine, administrator.id) as connection:
        found, next_before = await search_events(
            connection, action=action, entity_id=entity_id, before=before
        )
    return EventPage(events=[_event(row) for row in found], next_before=next_before)


@router.post("/audit/check", dependencies=[Depends(limited_by_person(LIMITS.audit_check))])
async def check(
    administrator: Administrator, services: UseServices, earlier: ChainRequest | None = None
) -> ChainView:
    """Reads the whole log. A changed, removed or reordered row breaks the chain (TC-26)."""
    anchor = None if earlier is None else earlier.anchor
    async with as_person(services.engine, administrator.id) as connection:
        # First, so that the new anchor names only rows that the check below has read.
        last = await last_row(connection)
        report = await verify_stored_chain(connection)
        missing = await finished_jobs_without_audit(connection)
        matches = None if anchor is None else await has_row(connection, anchor)
    return ChainView(
        is_intact=report.ok and missing == 0 and matches is not False,
        checked=report.checked,
        first_bad_sequence=report.first_bad_sequence,
        jobs_without_event=missing,
        matches_anchor=matches,
        anchor=last and f"{last.sequence}:{last.row_hash}",
    )


# ---------------------------------------------------------------- accounts
class Deletion(BaseModel):
    is_deleted: bool = Field(description="False: it has a history, so it was made anonymous")


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: uuid.UUID, administrator: Administrator, services: UseServices
) -> Deletion:
    """It cannot be undone. The login at Supabase has to be deleted there."""
    async with explained(), as_person(services.engine, administrator.id) as connection:
        now = await database_time(connection)
        return Deletion(is_deleted=await delete_account(connection, user_id, administrator.id, now))
