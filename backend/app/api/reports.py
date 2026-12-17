"""The report of a hackathon, for its organizer and for administrators (FR-17, UC-08)."""

import uuid

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.fields import number
from app.api.services import UseServices
from app.audit.store import append_audit
from app.auth.accounts import Account
from app.auth.signed_in import SignedIn
from app.db import hackathons
from app.db.jobs import database_time
from app.db.person import as_person
from app.db.report import load_evaluations, load_projects
from app.domain.refusals import NoAccessError
from app.domain.roles import Role
from app.domain.states import SubmissionState
from app.reports.hackathon import Group, ModelNumbers, summarize
from app.reports.table import write_table

router = APIRouter(prefix="/hackathons/{hackathon_id}", tags=["reports"])


class GroupView(BaseModel):
    label: str
    count: int


class ModelView(BaseModel):
    evaluator: str
    provider: str
    model: str
    evaluations: int
    valid: int
    invalid: int = Field(description="The answer failed one of the seven checks")
    failed: int = Field(description="There was no answer")
    failures: dict[str, int]
    attempts: int
    prompt_tokens: int
    completion_tokens: int
    attempts_without_tokens: int = Field(description="Their cost is not known")
    cost: str | None = Field(description="Of the known tokens at today's prices, in US dollars")


class ReportView(BaseModel):
    states: dict[SubmissionState, int]
    evaluated: int
    auto_finalized: int
    to_judge: int
    escalation_percent: str | None = Field(description="How many of 100 went to a judge")
    reasons: list[GroupView]
    d_groups: list[GroupView] = Field(description="Each group includes its upper end")
    without_d: int = Field(description="Evaluated, but without two valid results")
    models: list[ModelView]
    recorded_cost: str | None = Field(description="Null if the cost of one evaluation is unknown")
    reviews_assigned: int
    reviews_decided: int
    spot_checks: int
    spot_checks_answered: int
    spot_checks_disagreed: int
    corrected: int


async def _role(connection: AsyncConnection, hackathon_id: uuid.UUID, account: Account) -> Role:
    """As whom the person may see the report. NoAccessError if as nobody."""
    hackathon = await hackathons.find_hackathon(connection, hackathon_id)
    if Role.ADMINISTRATOR in account.roles:
        return Role.ADMINISTRATOR
    if Role.ORGANIZER in account.roles and hackathon.owner_id == account.id:
        return Role.ORGANIZER
    raise NoAccessError


def _groups(groups: list[Group]) -> list[GroupView]:
    return [GroupView(label=group.label, count=group.count) for group in groups]


def _model(one: ModelNumbers) -> ModelView:
    return ModelView(
        evaluator=one.evaluator,
        provider=one.provider,
        model=one.model,
        evaluations=one.evaluations,
        valid=one.valid,
        invalid=one.invalid,
        failed=one.failed,
        failures=dict(one.failures),
        attempts=one.attempts,
        prompt_tokens=one.prompt_tokens,
        completion_tokens=one.completion_tokens,
        attempts_without_tokens=one.attempts_without_tokens,
        cost=number(one.cost),
    )


@router.get("/report")
async def report(hackathon_id: uuid.UUID, account: SignedIn, services: UseServices) -> ReportView:
    async with as_person(services.engine, account.id) as connection:
        await _role(connection, hackathon_id, account)
        projects = await load_projects(connection, hackathon_id)
        evaluations = await load_evaluations(connection, hackathon_id)
    found = summarize(projects, evaluations, services.prices)
    return ReportView(
        states=dict(found.states),
        evaluated=found.evaluated,
        auto_finalized=found.auto_finalized,
        to_judge=found.to_judge,
        escalation_percent=found.escalation_percent,
        reasons=_groups(list(found.reasons)),
        d_groups=_groups(list(found.d_groups)),
        without_d=found.without_d,
        models=[_model(one) for one in found.models],
        recorded_cost=number(found.recorded_cost),
        reviews_assigned=found.reviews_assigned,
        reviews_decided=found.reviews_decided,
        spot_checks=found.spot_checks,
        spot_checks_answered=found.spot_checks_answered,
        spot_checks_disagreed=found.spot_checks_disagreed,
        corrected=found.corrected,
    )


@router.get(
    "/report.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
async def export(hackathon_id: uuid.UUID, account: SignedIn, services: UseServices) -> Response:
    """One line for each submission. It leaves the system with names and scores, so the audit log
    says who has taken it.
    """
    async with as_person(services.engine, account.id) as connection:
        role = await _role(connection, hackathon_id, account)
        projects = await load_projects(connection, hackathon_id)
        await append_audit(
            connection,
            occurred_at=await database_time(connection),
            actor_id=str(account.id),
            actor_role=role.value,
            action="report.exported",
            entity_type="hackathon",
            entity_id=str(hackathon_id),
            details={"submissions": len(projects)},
        )
    return Response(
        write_table(projects),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="hackathon-report.csv"'},
    )
