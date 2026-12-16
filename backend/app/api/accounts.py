"""Registering, signing in, the own profile, and roles (UC-01, UC-12, FR-01)."""

import unicodedata
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Response
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.api.errors import ApiError, ErrorCode
from app.api.ratelimit import LIMITS, limited_by_address
from app.api.services import UseServices
from app.auth import accounts
from app.auth.accounts import Account
from app.auth.signed_in import Administrator, SignedIn, TokenHolder, limited_by_person
from app.db.jobs import database_time
from app.db.person import as_person
from app.domain.roles import Role
from app.guard.cleaning import clean

_MIN_LETTERS: Final = 2

router = APIRouter(tags=["account"])
admin_router = APIRouter(prefix="/admin/users", tags=["admin"])
signing_in = [
    Depends(limited_by_address(LIMITS.sign_in)),
    Depends(limited_by_person(LIMITS.own_account)),
]


def _tidy(value: str) -> str:
    return " ".join(clean(value).text.split())


def _name(value: str) -> str:
    """The evaluators must never see it, so it has to be a name that can be found in a text."""
    name = _tidy(value)
    # In Indian scripts a vowel is often a mark on the letter before it, and counts as well.
    letters = [ch for ch in name if unicodedata.category(ch)[0] in "LM"]
    if len(letters) < _MIN_LETTERS or "@" in name:
        msg = "enter your name as it appears in your work"
        raise ValueError(msg)
    return name


def _college(value: str | None) -> str | None:
    return _tidy(value or "") or None


class ProfileUpdate(BaseModel):
    """Anything else in the request, such as a role, is ignored (FR-01(a))."""

    display_name: Annotated[str, Field(max_length=100), AfterValidator(_name)]
    college: Annotated[str | None, Field(max_length=150), AfterValidator(_college)] = None


class AccountView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    display_name: str
    college: str | None
    roles: list[Role]


def _view(account: Account) -> AccountView:
    return AccountView.model_validate(account)


@asynccontextmanager
async def _explained() -> AsyncIterator[None]:
    """Say what is wrong in words that people understand."""
    try:
        yield
    except accounts.AddressTakenError:
        msg = "Another account already uses this email address."
        raise ApiError(ErrorCode.CONFLICT, msg) from None
    except accounts.UnknownPersonError:
        raise ApiError(ErrorCode.NOT_FOUND) from None
    except accounts.NotAdministratorError:
        raise ApiError(ErrorCode.FORBIDDEN) from None
    except accounts.LastAdministratorError:
        msg = "This is the last administrator. Give someone else the role first."
        raise ApiError(ErrorCode.CONFLICT, msg) from None


@router.post(
    "/account",
    status_code=201,
    dependencies=signing_in,
    responses={200: {"model": AccountView, "description": "There is already an account"}},
)
async def register(
    profile: ProfileUpdate, claims: TokenHolder, services: UseServices, response: Response
) -> AccountView:
    """Make a Student account for the person who signed in. 200 if there is one already."""
    async with _explained(), as_person(services.engine, claims.user_id) as connection:
        account, is_new = await accounts.register(
            connection,
            claims,
            name=profile.display_name,
            college=profile.college,
            now=await database_time(connection),
        )
    if not is_new:
        response.status_code = 200
    return _view(account)


@router.post("/account/sign-in", dependencies=signing_in)
async def sign_in(account: SignedIn, claims: TokenHolder, services: UseServices) -> AccountView:
    """The web page calls this once after each sign-in."""
    async with _explained(), as_person(services.engine, account.id) as connection:
        now = await database_time(connection)
        return _view(await accounts.record_sign_in(connection, account, claims, now=now))


@router.get("/account")
async def show(account: SignedIn) -> AccountView:
    return _view(account)


@router.put("/account", dependencies=[Depends(limited_by_person(LIMITS.own_account))])
async def change(profile: ProfileUpdate, account: SignedIn, services: UseServices) -> AccountView:
    async with _explained(), as_person(services.engine, account.id) as connection:
        changed = await accounts.change_profile(
            connection,
            account,
            name=profile.display_name,
            college=profile.college,
            now=await database_time(connection),
        )
    return _view(changed)


# ---------------------------------------------------------------- administration
class AccountSearch(BaseModel):
    """Sent in the body: a name or an address in the URL would end up in logs."""

    text: str = Field(default="", max_length=100)
    role: Role | None = None
    page: int = Field(default=1, ge=1, le=10_000)


class AccountPage(BaseModel):
    people: list[AccountView]
    has_more: bool


@admin_router.post("/search")
async def search(
    query: AccountSearch, administrator: Administrator, services: UseServices
) -> AccountPage:
    async with as_person(services.engine, administrator.id) as connection:
        found, has_more = await accounts.search_accounts(
            connection, words=query.text.strip(), role=query.role, page=query.page
        )
    return AccountPage(people=[_view(account) for account in found], has_more=has_more)


async def _change_role(
    services: UseServices, administrator: Account, user_id: uuid.UUID, role: Role, *, granted: bool
) -> AccountView:
    async with _explained(), as_person(services.engine, administrator.id) as connection:
        changed = await accounts.change_role(
            connection,
            administrator=administrator.id,
            user_id=user_id,
            role=role,
            is_granted=granted,
            now=await database_time(connection),
        )
    return _view(changed)


@admin_router.put("/{user_id}/roles/{role}")
async def grant_role(
    user_id: uuid.UUID, role: Role, administrator: Administrator, services: UseServices
) -> AccountView:
    return await _change_role(services, administrator, user_id, role, granted=True)


@admin_router.delete("/{user_id}/roles/{role}")
async def revoke_role(
    user_id: uuid.UUID, role: Role, administrator: Administrator, services: UseServices
) -> AccountView:
    return await _change_role(services, administrator, user_id, role, granted=False)
