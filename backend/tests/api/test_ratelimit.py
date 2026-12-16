"""Limits on signing in, uploading and starting evaluations (SEC-07)."""

from typing import Annotated

import pytest
from fastapi import Depends, FastAPI

from app.api.ratelimit import LIMITS, MAX_CALLERS, Limit, RateLimiter, limited_by_address
from tests.support.api import application, client


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


SMALL = Limit("small", count=3, seconds=60)


def test_the_limit_is_exact_and_moves_with_time() -> None:
    clock = Clock()
    limiter = RateLimiter(clock)
    waits = [limiter.check(SMALL, "asha") for _ in range(4)]
    assert waits == [0, 0, 0, 60]
    clock.now += 59.5
    assert limiter.check(SMALL, "asha") == 1  # rounded up, so that waiting is enough
    clock.now += 0.5
    assert limiter.check(SMALL, "asha") == 0


def test_a_refused_request_does_not_make_the_wait_longer() -> None:
    clock = Clock()
    limiter = RateLimiter(clock)
    for _ in range(50):
        limiter.check(SMALL, "asha")
    clock.now += 60
    assert limiter.check(SMALL, "asha") == 0


def test_people_and_limits_are_counted_apart() -> None:
    limiter = RateLimiter(Clock())
    for _ in range(3):
        limiter.check(SMALL, "asha")
    assert limiter.check(SMALL, "ravi") == 0
    assert limiter.check(Limit("other", count=1, seconds=60), "asha") == 0
    assert limiter.check(SMALL, "asha") > 0


def test_many_callers_cannot_fill_the_memory() -> None:
    limiter = RateLimiter(Clock())
    for number in range(MAX_CALLERS + 500):
        limiter.check(SMALL, f"caller-{number}")
    assert limiter.callers(SMALL) == MAX_CALLERS


def test_the_limits_hold_however_many_callers_there_are() -> None:
    """The one who has been quiet longest is forgotten, never the one who keeps asking."""
    limiter = RateLimiter(Clock())
    for _ in range(3):
        limiter.check(SMALL, "attacker")
    for number in range(MAX_CALLERS * 2):
        limiter.check(SMALL, f"other-{number}")
        if number % 1000 == 0:
            assert limiter.check(SMALL, "attacker") > 0
    assert limiter.check(SMALL, "attacker") > 0
    assert [limiter.check(SMALL, "new") > 0 for _ in range(4)] == [False, False, False, True]


def test_a_flood_before_signing_in_does_not_touch_the_limits_for_people() -> None:
    limiter, uploads = RateLimiter(Clock()), Limit("upload", count=1, seconds=60)
    limiter.check(uploads, "asha")
    for number in range(MAX_CALLERS + 1):
        limiter.check(SMALL, f"address-{number}")
    assert limiter.check(uploads, "asha") > 0


@pytest.mark.parametrize("name", ["sign_in", "upload", "start_evaluation"])
def test_the_three_limits_of_sec_07_exist(name: str) -> None:
    limit: Limit = getattr(LIMITS, name)
    assert 0 < limit.count <= 100
    assert limit.seconds >= 60


@pytest.fixture
def app() -> FastAPI:
    app = application()

    @app.get("/limited")
    async def limited(_: Annotated[None, Depends(limited_by_address(SMALL))]) -> str:
        return "ok"

    return app


async def test_too_many_requests_are_refused_with_the_time_to_wait(app: FastAPI) -> None:
    async with client(app) as session:
        answers = [await session.get("/limited") for _ in range(4)]
    assert [answer.status_code for answer in answers] == [200, 200, 200, 429]
    refused = answers[-1]
    assert refused.json()["error"]["code"] == "TOO_MANY_REQUESTS"
    assert 1 <= int(refused.headers["retry-after"]) <= 60
    async with client(app, address="203.0.113.8") as another:
        assert (await another.get("/limited")).status_code == 200


async def test_an_address_in_a_header_is_not_believed(app: FastAPI) -> None:
    """Anyone can send X-Forwarded-For. Only the server in front of the API may set it."""
    async with client(app) as session:
        answers = [
            await session.get("/limited", headers={"X-Forwarded-For": f"198.51.100.{n}"})
            for n in range(4)
        ]
    assert answers[-1].status_code == 429


async def test_one_ipv6_connection_counts_as_one_caller(app: FastAPI) -> None:
    """A single home connection has 2**64 addresses."""
    codes = []
    for number in range(4):
        async with client(app, address=f"2001:db8:1:2::{number}") as session:
            codes.append((await session.get("/limited")).status_code)
    assert codes == [200, 200, 200, 429]
    async with client(app, address="2001:db8:1:3::1") as neighbour:
        assert (await neighbour.get("/limited")).status_code == 200


async def test_callers_without_an_address_share_one_limit(app: FastAPI) -> None:
    """Such as a connection through a local socket."""
    codes = []
    async with client(app, address="a-local-socket") as session:
        codes = [(await session.get("/limited")).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
