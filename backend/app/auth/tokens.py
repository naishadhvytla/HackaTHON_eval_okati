"""Checking a sign-in token from Supabase Auth (SEC-01, DEC-95).

People sign in at Supabase, which gives the browser a short-lived token signed with a private key.
We check it with the project's public key, so no request has to ask Supabase. The old shared secret
(HS256) is never accepted: whoever knows it could sign in as anybody.

The public keys are kept for ten minutes, as Supabase asks, so that a withdrawn key stops working
soon. A key we have not seen is looked up at once, but not more than twice a minute.

A token says only who is calling. Roles come from our own database (DEC-21).
"""

import asyncio
import logging
import math
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final

import httpx
import jwt

from app.config import Settings

ALGORITHMS: Final = ("ES256", "RS256")
KEEP_SECONDS: Final = 600.0
ASK_AGAIN_SECONDS: Final = 30.0
MAX_TOKEN_CHARS: Final = 8_000
_LEEWAY_SECONDS: Final = 10  # two clocks never agree exactly
_REQUIRED: Final = ["exp", "iat", "iss", "aud", "sub"]
_OK: Final = 200
_TIMEOUT_SECONDS: Final = 5.0
_READ_ERRORS: Final = (
    httpx.HTTPError,
    TimeoutError,
    jwt.PyJWTError,
    ValueError,
    AttributeError,
    TypeError,
)

logger = logging.getLogger("dual_lens.auth")


class InvalidTokenError(Exception):
    """The token is forged, too old or not meant for us."""


class KeysUnavailableError(Exception):
    """The public keys cannot be read, so nobody can tell."""


@dataclass(frozen=True, slots=True)
class Claims:
    user_id: uuid.UUID
    email: str = field(repr=False)


class TokenVerifier:
    def __init__(
        self, issuer: str, client: httpx.AsyncClient, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.issuer = issuer
        self._client = client
        self._clock = clock
        self._keys: Mapping[str, jwt.PyJWK] = {}
        self._read_at = -math.inf
        self._asked_at = -math.inf
        self._lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def verify(self, token: str) -> Claims:
        if len(token) > MAX_TOKEN_CHARS:
            raise InvalidTokenError
        try:
            key = await self._key(jwt.get_unverified_header(token).get("kid"))
            values = jwt.decode(
                token,
                key,
                algorithms=ALGORITHMS,
                audience="authenticated",
                issuer=self.issuer,
                leeway=_LEEWAY_SECONDS,
                options={"require": _REQUIRED},
            )
        except (jwt.PyJWTError, ValueError):
            raise InvalidTokenError from None
        return _claims(values)

    async def _key(self, name: object) -> jwt.PyJWK:
        if not isinstance(name, str):
            raise InvalidTokenError
        if not self._is_fresh() or name not in self._keys:
            async with self._lock:  # many callers at once ask for the keys once
                if not self._is_fresh() or name not in self._keys:
                    await self._refresh()
        if not self._is_fresh():
            raise KeysUnavailableError
        if name not in self._keys:
            raise InvalidTokenError
        return self._keys[name]

    def _is_fresh(self) -> bool:
        return self._clock() - self._read_at < KEEP_SECONDS

    async def _refresh(self) -> None:
        """A caller who leaves meanwhile does not count as a try, so the next one asks again."""
        if self._clock() - self._asked_at < ASK_AGAIN_SECONDS:
            return
        try:
            self._keys = await self._read_keys()
        except KeysUnavailableError:
            self._asked_at = self._clock()
            raise
        self._asked_at = self._read_at = self._clock()

    async def _read_keys(self) -> dict[str, jwt.PyJWK]:
        try:
            async with asyncio.timeout(_TIMEOUT_SECONDS):
                response = await self._client.get(f"{self.issuer}/.well-known/jwks.json")
            published = jwt.PyJWKSet.from_dict(response.json()).keys
        except _READ_ERRORS as exc:
            logger.error("the keys for signing in cannot be read: %s", type(exc).__name__)
            raise KeysUnavailableError from None
        keys = {
            key.key_id: key
            for key in published
            if key.key_id is not None and key.algorithm_name in ALGORITHMS
        }
        if response.status_code != _OK or not keys:
            logger.error("Supabase publishes no key: the project must use asymmetric signing keys")
            raise KeysUnavailableError
        return keys


def open_verifier(settings: Settings) -> TokenVerifier | None:
    """The verifier of our own project, or None without Supabase."""
    if settings.supabase_url is None:
        return None
    client = httpx.AsyncClient(timeout=_TIMEOUT_SECONDS, follow_redirects=False)
    return TokenVerifier(f"{settings.supabase_url.rstrip('/')}/auth/v1", client)


def _claims(values: Mapping[str, Any]) -> Claims:
    """An anonymous visitor also gets the role "authenticated", so that is checked apart."""
    email = values.get("email")
    if (
        values.get("role") != "authenticated"
        or values.get("is_anonymous") is True
        or not isinstance(email, str)
        or "@" not in email
    ):
        raise InvalidTokenError
    try:
        return Claims(uuid.UUID(values["sub"]), email)
    except ValueError:
        raise InvalidTokenError from None
