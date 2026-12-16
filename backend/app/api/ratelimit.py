"""Request limits for signing in, uploading and starting evaluations (SEC-07).

The counts are kept in this process. That is enough for the one API process we run: a second one
would double the limits, and a restart clears them (DEC-91). Supabase Auth limits password attempts
itself, because the browser signs in there.

People behind one college network share an address, so the limit by address is generous. Uploads and
evaluations are limited by person.
"""

import math
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from ipaddress import IPv6Address, IPv6Network, ip_address
from typing import Final

from fastapi import Request

from app.api.errors import ApiError, ErrorCode

MAX_CALLERS: Final = 10_000
_IPV6_PREFIX: Final = 64  # what one connection usually gets


@dataclass(frozen=True, slots=True)
class Limit:
    """At most ``count`` requests in any ``seconds``."""

    name: str
    count: int
    seconds: int


@dataclass(frozen=True, slots=True)
class Limits:
    ready: Limit = Limit("ready", count=60, seconds=60)
    sign_in: Limit = Limit("sign_in", count=100, seconds=60)
    own_account: Limit = Limit("own_account", count=20, seconds=60)
    change_team: Limit = Limit("change_team", count=10, seconds=60)  # or codes could be guessed
    project: Limit = Limit("project", count=120, seconds=60)
    audit_check: Limit = Limit("audit_check", count=5, seconds=60)  # it reads the whole log
    upload: Limit = Limit("upload", count=30, seconds=600)
    start_evaluation: Limit = Limit("start_evaluation", count=10, seconds=60)


LIMITS: Final = Limits()


class RateLimiter:
    """It remembers the last ``MAX_CALLERS`` callers of each limit.

    If there are more, the one who has been quiet longest is forgotten. That never helps the one who
    keeps asking, and a flood of one kind does not touch the other limits.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._callers: dict[str, OrderedDict[str, deque[float]]] = {}

    def callers(self, limit: Limit) -> int:
        return len(self._callers.get(limit.name, ()))

    def check(self, limit: Limit, caller: str) -> int:
        """Count a request and return 0, or return the seconds to wait. Those are not counted."""
        now = self._clock()
        callers = self._callers.setdefault(limit.name, OrderedDict())
        times = callers.setdefault(caller, deque())
        callers.move_to_end(caller)
        if len(callers) > MAX_CALLERS:
            callers.popitem(last=False)
        while times and times[0] <= now - limit.seconds:
            times.popleft()
        if len(times) >= limit.count:
            return math.ceil(times[0] + limit.seconds - now)
        times.append(now)
        return 0


def require_within(limiter: RateLimiter, limit: Limit, caller: str) -> None:
    wait = limiter.check(limit, caller)
    if wait:
        raise ApiError(ErrorCode.TOO_MANY_REQUESTS, headers={"Retry-After": str(wait)})


def address_of(request: Request) -> str:
    """The caller's address. The server sets it, and believes only the proxy in front of it."""
    host = request.client.host if request.client else "unknown"
    try:
        address = ip_address(host)
    except ValueError:
        return host
    if isinstance(address, IPv6Address):
        return str(IPv6Network((address, _IPV6_PREFIX), strict=False))
    return host


def limited_by_address(limit: Limit) -> Callable[[Request], Awaitable[None]]:
    """A dependency for endpoints that are used before anyone is signed in."""

    async def check(request: Request) -> None:
        limiter: RateLimiter = request.app.state.services.limiter
        require_within(limiter, limit, address_of(request))

    return check
