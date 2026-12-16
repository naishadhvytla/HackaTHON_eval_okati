"""Accounts, profiles and roles (FR-01, BR-11, DEC-30).

Registering always makes a Student. Only an administrator grants any other role, every change is in
the audit log, and there is always at least one administrator. The log names people by ID only.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from sqlalchemy import Select, delete, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import aggregate_order_by, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.auth.tokens import Claims
from app.db.models import user_profiles, user_roles, users
from app.domain.refusals import RefusedError
from app.domain.roles import Role

PAGE_SIZE: Final = 50


class AddressTakenError(Exception):
    """Another account has this email address."""


class UnknownPersonError(Exception):
    pass


class NotAdministratorError(Exception):
    """The role was taken away a moment ago."""


class LastAdministratorError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Account:
    id: uuid.UUID
    email: str = field(repr=False)
    display_name: str = field(repr=False)
    college: str | None = field(repr=False)
    roles: tuple[Role, ...]


def _accounts() -> Select[tuple[object, ...]]:
    roles = (
        select(func.array_agg(aggregate_order_by(user_roles.c.role, user_roles.c.role)))
        .where(user_roles.c.user_id == users.c.id)
        .scalar_subquery()
    )
    return select(
        users.c.id,
        users.c.email,
        user_profiles.c.display_name,
        user_profiles.c.college,
        func.coalesce(roles, text("'{}'::text[]")).label("roles"),
    ).join(user_profiles, user_profiles.c.user_id == users.c.id)


def _account(row: Any) -> Account:
    roles = tuple(Role(role) for role in row.roles)
    return Account(row.id, row.email, row.display_name, row.college, roles)


async def find_account(connection: AsyncConnection, user_id: uuid.UUID) -> Account | None:
    found = await connection.execute(_accounts().where(users.c.id == user_id))
    row = found.one_or_none()
    if row is None:
        return None
    return _account(row)


async def _existing(connection: AsyncConnection, user_id: uuid.UUID) -> Account:
    account = await find_account(connection, user_id)
    if account is None:
        raise UnknownPersonError
    return account


async def register(
    connection: AsyncConnection, claims: Claims, *, name: str, college: str | None, now: datetime
) -> tuple[Account, bool]:
    """Return ``(account, created)``. Someone who has an account keeps it unchanged.

    Both the ID and the address are unique. Two requests of one person at the same moment can meet
    at either, so only the account itself tells whose address it is.
    """
    created = await connection.execute(
        insert(users).values(id=claims.user_id, email=claims.email).on_conflict_do_nothing()
    )
    if created.rowcount == 0:
        existing = await find_account(connection, claims.user_id)
        if existing is None:
            own = select(users.c.id).where(users.c.id == claims.user_id)
            if await connection.scalar(own) is not None:
                msg = "This account was deleted."
                raise RefusedError(msg)
            raise AddressTakenError
        return existing, False
    await connection.execute(
        insert(user_profiles).values(user_id=claims.user_id, display_name=name, college=college)
    )
    await connection.execute(
        insert(user_roles).values(user_id=claims.user_id, role=Role.STUDENT.value)
    )
    account = await _existing(connection, claims.user_id)
    await _audit(connection, claims.user_id, "account.registered", {}, now)
    return account, True


async def change_profile(
    connection: AsyncConnection,
    account: Account,
    *,
    name: str,
    college: str | None,
    now: datetime,
) -> Account:
    if (name, college) == (account.display_name, account.college):
        return account
    await connection.execute(
        update(user_profiles)
        .where(user_profiles.c.user_id == account.id)
        .values(display_name=name, college=college, updated_at=now)
    )
    changed = await _existing(connection, account.id)
    await _audit(connection, account.id, "account.profile_changed", {}, now)
    return changed


async def record_sign_in(
    connection: AsyncConnection, account: Account, claims: Claims, *, now: datetime
) -> Account:
    """Supabase is where people change their address, so ours follows."""
    is_changed = claims.email != account.email
    if is_changed:
        try:
            await connection.execute(
                update(users).where(users.c.id == account.id).values(email=claims.email)
            )
        except IntegrityError:
            raise AddressTakenError from None
    known = await _existing(connection, account.id)
    details = {"address_changed": is_changed}
    await _audit(connection, account.id, "account.signed_in", details, now)
    return known


async def _audit(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    action: str,
    details: Mapping[str, object],
    now: datetime,
) -> None:
    """Something people did with their own account."""
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=str(user_id),
        actor_role="account owner",
        action=action,
        entity_type="user",
        entity_id=str(user_id),
        details=details,
    )


# ---------------------------------------------------------------- roles
async def change_role(  # noqa: PLR0913 - who, whom, what and when
    connection: AsyncConnection,
    *,
    administrator: uuid.UUID | None,
    user_id: uuid.UUID,
    role: Role,
    is_granted: bool,
    now: datetime,
) -> Account:
    """Grant or take away a role. Without an administrator, it is the server's own script.

    Role changes wait for each other. Two administrators who remove each other at the same moment
    would otherwise leave nobody.
    """
    await connection.execute(text("LOCK TABLE user_roles IN SHARE ROW EXCLUSIVE MODE"))
    administrators = set(
        await connection.scalars(
            select(user_roles.c.user_id).where(user_roles.c.role == Role.ADMINISTRATOR.value)
        )
    )
    if administrator is not None and administrator not in administrators:
        raise NotAdministratorError
    before = await _existing(connection, user_id)
    if (role in before.roles) is is_granted:
        return before
    if is_granted:
        await connection.execute(
            insert(user_roles).values(user_id=user_id, role=role.value, granted_by=administrator)
        )
    elif role is Role.ADMINISTRATOR and administrators == {user_id}:
        raise LastAdministratorError
    else:
        await connection.execute(
            delete(user_roles)
            .where(user_roles.c.user_id == user_id)
            .where(user_roles.c.role == role.value)
        )
    after = await _existing(connection, user_id)
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=None if administrator is None else str(administrator),
        actor_role="system" if administrator is None else Role.ADMINISTRATOR.value,
        action="role.granted" if is_granted else "role.revoked",
        entity_type="user",
        entity_id=str(user_id),
        details={"role": role, "before": list(before.roles), "after": list(after.roles)},
    )
    return after


async def search_accounts(
    connection: AsyncConnection, *, words: str, role: Role | None, page: int
) -> tuple[Sequence[Account], bool]:
    """One page, oldest first, and whether there are more. The words can be part of a name or an
    address.
    """
    query = _accounts().order_by(users.c.created_at, users.c.id)
    if words:
        query = query.where(
            or_(
                users.c.email.icontains(words, autoescape=True),
                user_profiles.c.display_name.icontains(words, autoescape=True),
            )
        )
    if role is not None:
        query = query.where(
            users.c.id.in_(select(user_roles.c.user_id).where(user_roles.c.role == role.value))
        )
    found = await connection.execute(query.limit(PAGE_SIZE + 1).offset((page - 1) * PAGE_SIZE))
    people = [_account(row) for row in found]
    return people[:PAGE_SIZE], len(people) > PAGE_SIZE
