"""Sign-in tokens like Supabase's, signed with keys made up for each test run."""

import asyncio
import base64
import json
import time
import uuid
from collections.abc import Mapping
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from app.auth.tokens import TokenVerifier

ISSUER = "https://project.supabase.example/auth/v1"
EC_KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())
RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def public(key: Any, kid: str) -> dict[str, Any]:
    is_rsa = isinstance(key, rsa.RSAPrivateKey)
    algorithm: Any = RSAAlgorithm if is_rsa else ECAlgorithm
    data: dict[str, Any] = algorithm.to_jwk(key.public_key(), as_dict=True)
    return data | {"kid": kid, "alg": "RS256" if is_rsa else "ES256", "key_ops": ["verify"]}


class KeyServer:
    """The address where Supabase publishes its public keys."""

    def __init__(self, *keys: dict[str, Any]) -> None:
        self.answer: httpx.Response | Exception = httpx.Response(200, json={"keys": list(keys)})
        self.calls = 0
        self.seconds = 0.01  # other callers get their turn meanwhile

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == f"{ISSUER}/.well-known/jwks.json"
        self.calls += 1
        await asyncio.sleep(self.seconds)
        if isinstance(self.answer, Exception):
            raise self.answer
        return httpx.Response(self.answer.status_code, content=self.answer.content)

    def publish(self, *keys: dict[str, Any]) -> None:
        self.answer = httpx.Response(200, json={"keys": list(keys)})


def verifier(server: KeyServer | None = None, **options: Any) -> TokenVerifier:
    server = server or KeyServer(public(EC_KEY, "k1"))
    client = httpx.AsyncClient(transport=httpx.MockTransport(server))
    return TokenVerifier(ISSUER, client, **options)


def claims(user: uuid.UUID | str | None = None, **changes: Any) -> dict[str, Any]:
    """A signed-in person. A change to None leaves the claim out."""
    now = int(time.time())
    values = {
        "iss": ISSUER,
        "aud": "authenticated",
        "exp": now + 3600,
        "iat": now,
        "sub": str(user or uuid.uuid4()),
        "role": "authenticated",
        "email": "asha@student.example",
        "session_id": str(uuid.uuid4()),
        "is_anonymous": False,
    }
    return {name: value for name, value in (values | changes).items() if value is not None}


def token(
    payload: Mapping[str, Any] | None = None,
    *,
    key: Any = EC_KEY,
    kid: str | None = "k1",
    algorithm: str = "ES256",
) -> str:
    headers = {} if kid is None else {"kid": kid}
    return jwt.encode(dict(payload or claims()), key, algorithm=algorithm, headers=headers)


def encoded(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unsigned(payload: Mapping[str, Any], **header: str) -> str:
    """Everything but the signature."""
    head = {"alg": "none", "typ": "JWT", "kid": "k1"} | header
    return f"{encoded(json.dumps(head).encode())}.{encoded(json.dumps(payload).encode())}"


def bearer(user: uuid.UUID, email: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token(claims(user, email=email))}"}
