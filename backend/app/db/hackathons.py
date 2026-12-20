"""Creating, editing and moving hackathons through their stages (FR-02, UC-02, UC-05).

Only the organizer who owns a hackathon changes it. Every later change locks its row first, so two
changes at the same moment wait for each other.
"""

import hashlib
import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final

from sqlalchemy import ColumnElement, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.models import hackathons, rubrics, submissions, team_members
from app.domain.refusals import NoAccessError, RefusedError
from app.domain.roles import Role
from app.domain.states import HACKATHON, HackathonState, RubricState, SubmissionState

PAGE_SIZE: Final = 50
# Their old and new values go into the audit log. Of a text, only the hashes do.
_SHORT: Final = frozenset(
    {"starts_at", "submission_deadline", "min_team_size", "max_team_size", "budget_cap"}
)
_WRONG_STAGE: Final = {
    HackathonState.DRAFT: "Publish this hackathon first.",
    HackathonState.PUBLISHED: "This hackathon is already published.",
    HackathonState.SUBMISSIONS_CLOSED: "The submissions are already closed.",
    HackathonState.EVALUATION: "The evaluation has already started.",
    HackathonState.COMPLETED: "This hackathon is completed.",
}
_this = hackathons.c


async def find_hackathon(
    connection: AsyncConnection, hackathon_id: uuid.UUID, *, locked: bool = False
) -> Any:
    """``locked`` waits for a change in progress and prevents the next one. It finds nothing for a
    person who may not change the hackathon, so use it only without a named person.
    """
    query = select(hackathons).where(_this.id == hackathon_id)
    found = await connection.execute(query.with_for_update(read=True) if locked else query)
    row = found.one_or_none()
    if row is None:
        raise NoAccessError
    return row


async def own_hackathon(
    connection: AsyncConnection, hackathon_id: uuid.UUID, owner_id: uuid.UUID
) -> Any:
    """Locked until the transaction ends. ``NoAccessError`` if it is someone else's."""
    found = await connection.execute(
        select(hackathons)
        .where(_this.id == hackathon_id, _this.owner_id == owner_id)
        .with_for_update(key_share=True)
    )
    row = found.one_or_none()
    if row is None:
        raise NoAccessError
    return row


async def require_owner(
    connection: AsyncConnection, hackathon_id: uuid.UUID, owner_id: uuid.UUID
) -> None:
    """For reading, where nothing needs to be locked."""
    if (await find_hackathon(connection, hackathon_id)).owner_id != owner_id:
        raise NoAccessError


def require_open(hackathon: Any, now: datetime) -> None:
    """Teams and projects change only while a hackathon is open (FR-02(b))."""
    if hackathon.state != HackathonState.PUBLISHED:
        msg = "This hackathon is not open for submissions."
        raise RefusedError(msg)
    if now > hackathon.submission_deadline:
        msg = "The deadline has passed."
        raise RefusedError(msg)


async def list_hackathons(
    connection: AsyncConnection, user_id: uuid.UUID, *, owned: bool, every: bool, page: int
) -> tuple[list[Any], bool]:
    """The own ones, or every one this person may see that is no draft, or else the open ones and
    those one takes part in. Also whether there are more.
    """
    taking_part = select(team_members.c.hackathon_id).where(team_members.c.user_id == user_id)
    wanted: ColumnElement[bool]
    if owned:
        wanted = _this.owner_id == user_id
    elif every:
        wanted = _this.state != HackathonState.DRAFT.value
    else:
        wanted = or_(_this.state == HackathonState.PUBLISHED.value, _this.id.in_(taking_part))
    found = await connection.execute(
        select(hackathons)
        .where(wanted)
        .order_by(_this.created_at.desc(), _this.id)
        .limit(PAGE_SIZE + 1)
        .offset((page - 1) * PAGE_SIZE)
    )
    rows = list(found)
    return rows[:PAGE_SIZE], len(rows) > PAGE_SIZE


async def create_hackathon(
    connection: AsyncConnection, owner_id: uuid.UUID, values: Mapping[str, Any], now: datetime
) -> Any:
    made = await connection.execute(
        insert(hackathons).values(**values, owner_id=owner_id).returning(hackathons)
    )
    row = made.one()
    await _audit(connection, row.id, owner_id, "hackathon.created", {}, now)
    return row


async def edit_hackathon(
    connection: AsyncConnection,
    hackathon_id: uuid.UUID,
    owner_id: uuid.UUID,
    values: Mapping[str, Any],
    now: datetime,
) -> Any:
    old = await own_hackathon(connection, hackathon_id, owner_id)
    changed = {name: value for name, value in values.items() if value != getattr(old, name)}
    if not changed:
        return old
    if old.state == HackathonState.PUBLISHED:
        _check_fair_to_teams(old, changed, now)
        if "problem_statement" in changed and await _any_submitted(connection, hackathon_id):
            msg = "A team has already submitted its project, so the task can no longer change."
            raise RefusedError(msg)
    elif old.state != HackathonState.DRAFT and changed.keys() != {"budget_cap"}:
        msg = "Submissions are closed, so only the budget can still change."
        raise RefusedError(msg)
    made = await connection.execute(
        update(hackathons)
        .where(_this.id == hackathon_id)
        .values(**changed, updated_at=now)
        .returning(hackathons)
    )
    details = {
        name: [_logged(name, getattr(old, name)), _logged(name, value)]
        for name, value in changed.items()
    }
    await _audit(connection, hackathon_id, owner_id, "hackathon.edited", details, now)
    return made.one()


def _check_fair_to_teams(old: Any, changed: Mapping[str, Any], now: datetime) -> None:
    """Teams may already have formed under the published rules."""
    if "submission_deadline" in changed or "starts_at" in changed:
        deadline = changed.get("submission_deadline", old.submission_deadline)
        if None in (deadline, changed.get("starts_at", old.starts_at)):
            msg = "A published hackathon needs a start and a deadline."
            raise RefusedError(msg)
        if deadline <= now:
            msg = "The new deadline must be in the future. To stop now, close the submissions."
            raise RefusedError(msg)
    if (
        changed.get("min_team_size", 0) > old.min_team_size
        or changed.get("max_team_size", old.max_team_size) < old.max_team_size
    ):
        msg = "Teams may have formed already, so the team size limits can only be widened."
        raise RefusedError(msg)


async def move_hackathon(
    connection: AsyncConnection,
    hackathon_id: uuid.UUID,
    owner_id: uuid.UUID,
    target: HackathonState,
    now: datetime,
) -> Any:
    old = await own_hackathon(connection, hackathon_id, owner_id)
    if not HACKATHON.can(HackathonState(old.state), target):
        raise RefusedError(_WRONG_STAGE[HackathonState(old.state)])
    if target is HackathonState.PUBLISHED:
        if old.starts_at is None or old.submission_deadline is None:
            msg = "Enter the start and the deadline first."
            raise RefusedError(msg)
        if old.submission_deadline <= now:
            msg = "The deadline has already passed."
            raise RefusedError(msg)
    if target is HackathonState.EVALUATION and not await _has_approved_rubric(
        connection, hackathon_id
    ):
        msg = "Approve a rubric first."
        raise RefusedError(msg)
    if target is HackathonState.COMPLETED and await _any_unreleased(connection, hackathon_id):
        msg = "Some results have not been released yet."
        raise RefusedError(msg)
    made = await connection.execute(
        update(hackathons)
        .where(_this.id == hackathon_id)
        .values(state=target.value, updated_at=now)
        .returning(hackathons)
    )
    details: dict[str, object] = {"from": old.state, "to": target.value}
    if target is HackathonState.SUBMISSIONS_CLOSED:
        details["before_deadline"] = now < old.submission_deadline
    await _audit(connection, hackathon_id, owner_id, "hackathon.moved", details, now)
    return made.one()


async def _has_approved_rubric(connection: AsyncConnection, hackathon_id: uuid.UUID) -> bool:
    found = await connection.scalar(
        select(rubrics.c.id).where(
            rubrics.c.hackathon_id == hackathon_id, rubrics.c.state == RubricState.APPROVED.value
        )
    )
    return found is not None


async def _any_submitted(connection: AsyncConnection, hackathon_id: uuid.UUID) -> bool:
    return await _any_besides(connection, hackathon_id, SubmissionState.DRAFT)


async def _any_unreleased(connection: AsyncConnection, hackathon_id: uuid.UUID) -> bool:
    return await _any_besides(
        connection, hackathon_id, SubmissionState.DRAFT, SubmissionState.RELEASED
    )


async def _any_besides(
    connection: AsyncConnection, hackathon_id: uuid.UUID, *states: SubmissionState
) -> bool:
    """Whether a submission is in any other state than these."""
    found = await connection.execute(
        select(submissions.c.id)
        .where(submissions.c.hackathon_id == hackathon_id)
        .where(submissions.c.state.not_in([state.value for state in states]))
        .limit(1)
    )
    return found.first() is not None


def _logged(name: str, value: object) -> str | None:
    """With the hash, anyone who has the text can prove which one was shown when."""
    if value is None:
        return None
    if name not in _SHORT:
        return hashlib.sha256(str(value).encode()).hexdigest()
    return value.isoformat() if isinstance(value, datetime) else str(value)


async def _audit(  # noqa: PLR0913, PLR0917 - who, what, where and when
    connection: AsyncConnection,
    hackathon_id: uuid.UUID,
    owner_id: uuid.UUID,
    action: str,
    details: Mapping[str, object],
    now: datetime,
) -> None:
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(owner_id),
        actor_role=Role.ORGANIZER.value,
        action=action,
        entity_type="hackathon",
        entity_id=str(hackathon_id),
        details=details,
    )
