"""Checking a sign-in token on our own server (SEC-01, FR-01)."""

import asyncio
import hashlib
import hmac
import time
import uuid
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization

from app.auth.tokens import InvalidTokenError, KeysUnavailableError
from tests.support.auth import (
    EC_KEY,
    ISSUER,
    OTHER_KEY,
    RSA_KEY,
    KeyServer,
    claims,
    encoded,
    public,
    token,
    unsigned,
    verifier,
)

USER = uuid.uuid4()
PEM = EC_KEY.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
)
SHARED = {"kty": "oct", "k": "c2VjcmV0", "kid": "s1", "alg": "HS256"}


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_a_valid_token_says_who_is_calling() -> None:
    known = await verifier().verify(token(claims(USER, email="Asha@Student.example")))
    assert (known.user_id, known.email) == (USER, "Asha@Student.example")


async def test_rsa_keys_work_too() -> None:
    server = KeyServer(public(RSA_KEY, "r1"))
    raw = token(claims(USER), key=RSA_KEY, kid="r1", algorithm="RS256")
    assert (await verifier(server).verify(raw)).user_id == USER


@pytest.mark.parametrize(
    "changes",
    [
        {"exp": int(time.time()) - 60},
        {"exp": None},
        {"iat": int(time.time()) + 6000},
        {"iat": None},
        {"nbf": int(time.time()) + 6000},
        {"iss": "https://another.supabase.example/auth/v1"},
        {"iss": None},
        {"aud": "anon"},
        {"aud": None},
        {"sub": "not-a-uuid"},
        {"sub": None},
        {"role": "service_role"},
        {"role": None},
        {"is_anonymous": True},  # anyone can become an anonymous user
        {"email": None},
        {"email": ""},
        {"email": 7},
    ],
)
async def test_a_token_that_is_old_or_meant_for_something_else_is_refused(
    changes: dict[str, Any],
) -> None:
    with pytest.raises(InvalidTokenError):
        await verifier().verify(token(claims(USER, **changes)))


async def test_expired_or_forged_token_rejected() -> None:
    good = token(claims(USER))
    head, body, signature = good.split(".")
    other_body = token(claims(uuid.uuid4())).split(".")[1]
    checker = verifier()
    for raw in (
        unsigned(claims(USER)) + ".",
        token(claims(USER), key=OTHER_KEY),  # our key's name, someone else's signature
        token(claims(USER), kid=None),
        f"{head}.{other_body}.{signature}",
        f"{head}.{body}.",
        good + "x" * 10_000,
        "",
        "a.b.c",
        "ä.ö.ü",
    ):
        with pytest.raises(InvalidTokenError):
            await checker.verify(raw)


@pytest.mark.parametrize(("kid", "key"), [("k1", PEM), ("s1", b"secret")])
async def test_a_shared_secret_is_never_accepted(kid: str, key: bytes) -> None:
    """A classic attack signs with the public key as if it were a secret."""
    signed = unsigned(claims(USER), alg="HS256", kid=kid)
    raw = f"{signed}.{encoded(hmac.digest(key, signed.encode(), hashlib.sha256))}"
    with pytest.raises(InvalidTokenError):
        await verifier(KeyServer(public(EC_KEY, "k1"), SHARED)).verify(raw)


# ---------------------------------------------------------------- the public keys
async def test_the_keys_are_kept_for_ten_minutes_and_no_longer() -> None:
    """Supabase asks for this: a withdrawn key must stop working soon."""
    clock, server = Clock(), KeyServer(public(EC_KEY, "k1"))
    checker = verifier(server, clock=clock)
    await checker.verify(token())
    clock.now += 599
    await checker.verify(token())
    assert server.calls == 1
    server.publish(public(OTHER_KEY, "k2"))
    clock.now += 2
    with pytest.raises(InvalidTokenError):
        await checker.verify(token())


async def test_a_new_key_is_found_soon_but_made_up_names_cause_no_flood() -> None:
    clock, server = Clock(), KeyServer(public(EC_KEY, "k1"))
    checker = verifier(server, clock=clock)
    await checker.verify(token())
    clock.now += 31
    server.publish(public(EC_KEY, "k1"), public(OTHER_KEY, "k2"))
    await checker.verify(token(key=OTHER_KEY, kid="k2"))
    assert server.calls == 2
    for number in range(50):
        with pytest.raises(InvalidTokenError):
            await checker.verify(token(kid=f"made-up-{number}"))
    assert server.calls == 2


async def test_many_callers_at_once_ask_for_the_keys_once() -> None:
    server = KeyServer(public(EC_KEY, "k1"))
    checker = verifier(server)
    await asyncio.gather(*(checker.verify(token()) for _ in range(20)))
    assert server.calls == 1


@pytest.mark.parametrize(
    "answer",
    [
        httpx.ConnectError("x"),
        httpx.Response(500),
        httpx.Response(200, content=b"<html>"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"keys": []}),  # the project still uses the old shared secret
        httpx.Response(200, json={"keys": [SHARED]}),
    ],
)
async def test_without_keys_nobody_is_called_a_forger(answer: httpx.Response | Exception) -> None:
    """The caller did nothing wrong, so this is "not available", never "not signed in"."""
    clock, server = Clock(), KeyServer()
    server.answer = answer
    checker = verifier(server, clock=clock)
    for _ in range(5):
        with pytest.raises(KeysUnavailableError):
            await checker.verify(token())
    assert server.calls == 1  # it is not asked again for every request
    server.publish(public(EC_KEY, "k1"))
    clock.now += 31
    assert (await checker.verify(token(claims(USER)))).user_id == USER


async def test_a_huge_token_is_not_even_read() -> None:
    server = KeyServer(public(EC_KEY, "k1"))
    with pytest.raises(InvalidTokenError):
        await verifier(server).verify(token(claims(note="x" * 8_000)))
    assert server.calls == 0


async def test_a_caller_who_leaves_does_not_keep_the_others_out() -> None:
    server = KeyServer(public(EC_KEY, "k1"))
    server.seconds = 5
    checker = verifier(server)
    first = asyncio.create_task(checker.verify(token()))
    await asyncio.sleep(0.05)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    server.seconds = 0
    assert (await checker.verify(token(claims(USER)))).user_id == USER


async def test_known_callers_do_not_wait_while_a_key_is_looked_up() -> None:
    clock, server = Clock(), KeyServer(public(EC_KEY, "k1"))
    checker = verifier(server, clock=clock)
    await checker.verify(token())
    clock.now += 31
    server.seconds = 5
    looking = asyncio.create_task(checker.verify(token(kid="made-up")))
    await asyncio.sleep(0.05)
    async with asyncio.timeout(1):
        await checker.verify(token())
    looking.cancel()


def test_the_issuer_is_the_project() -> None:
    assert verifier().issuer == ISSUER
