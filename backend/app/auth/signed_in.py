"""Who is calling an endpoint (SEC-01, SEC-02).

Roles are read from the database for every request, so one that was taken away stops working at
once. An endpoint also has to check whose data it touches; the database does so as well (DEC-96).
"""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.errors import ApiError, ErrorCode
from app.api.ratelimit import Limit, require_within
from app.api.services import Services, UseServices
from app.auth.accounts import Account, find_account
from app.auth.tokens import Claims, InvalidTokenError, KeysUnavailableError
from app.db.person import as_person
from app.domain.roles import Role


async def token_holder(
    services: UseServices,
    given: Annotated[HTTPAuthorizationCredentials | None, Security(HTTPBearer(auto_error=False))],
) -> Claims:
    """Someone with a valid token, who may not have registered with us yet."""
    if services.tokens is None:
        raise ApiError(ErrorCode.UNAVAILABLE, "Signing in is not set up on this server.")
    try:
        return await services.tokens.verify("" if given is None else given.credentials)
    except InvalidTokenError:
        headers = {"WWW-Authenticate": "Bearer"}
        raise ApiError(ErrorCode.NOT_SIGNED_IN, headers=headers) from None
    except KeysUnavailableError:
        raise ApiError(ErrorCode.UNAVAILABLE) from None


type TokenHolder = Annotated[Claims, Depends(token_holder)]


def limited_by_person(limit: Limit) -> Callable[[Claims, Services], Awaitable[None]]:
    """A dependency for what one person could otherwise do without end."""

    async def check(claims: TokenHolder, services: UseServices) -> None:
        require_within(services.limiter, limit, str(claims.user_id))

    return check


async def signed_in(claims: TokenHolder, services: UseServices) -> Account:
    async with as_person(services.engine, claims.user_id) as connection:
        account = await find_account(connection, claims.user_id)
    if account is None:
        raise ApiError(ErrorCode.NOT_REGISTERED)
    return account


type SignedIn = Annotated[Account, Depends(signed_in)]


def require_role(role: Role) -> Callable[[Account], Awaitable[Account]]:
    async def check(account: SignedIn) -> Account:
        if role not in account.roles:
            raise ApiError(ErrorCode.FORBIDDEN)
        return account

    return check


type Student = Annotated[Account, Depends(require_role(Role.STUDENT))]
type Organizer = Annotated[Account, Depends(require_role(Role.ORGANIZER))]
type Judge = Annotated[Account, Depends(require_role(Role.JUDGE))]
type Administrator = Annotated[Account, Depends(require_role(Role.ADMINISTRATOR))]
