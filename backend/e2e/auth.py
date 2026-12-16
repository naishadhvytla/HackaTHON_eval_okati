"""A stand-in for Supabase Auth: only what the official browser package asks for.

Accounts live in memory and are gone after a restart. Emails are not sent: ``/test/mail`` shows the
link of the latest one.
"""

import hashlib
import secrets
import time
import uuid
from base64 import urlsafe_b64encode
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any
from urllib.parse import urlencode

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, Response
from jwt.algorithms import ECAlgorithm

TOKEN_SECONDS = 3600
MIN_PASSWORD = 8


@dataclass
class User:
    email: str
    password: str
    is_confirmed: bool = False
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def view(self) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        return {
            "id": self.id,
            "aud": "authenticated",
            "role": "authenticated",
            "email": self.email,
            "email_confirmed_at": now if self.is_confirmed else None,
            "app_metadata": {"provider": "email"},
            "user_metadata": {},
            "identities": [{"id": self.id}],
            "created_at": now,
        }


class AuthServer:
    def __init__(self, address: str) -> None:
        self.issuer = f"{address}/auth/v1"
        self.users: dict[str, User] = {}
        self._key = ec.generate_private_key(ec.SECP256R1())
        self._refresh: dict[str, User] = {}
        self._links: dict[str, tuple[User, str]] = {}  # the token in an email: whose, challenge
        self._codes: dict[str, tuple[User, str]] = {}
        self.mail: dict[str, str] = {}

    def add(self, email: str, password: str) -> User:
        user = User(email.lower(), password, is_confirmed=True)
        self.users[user.email] = user
        return user

    def keys(self) -> dict[str, Any]:
        public = ECAlgorithm.to_jwk(self._key.public_key(), as_dict=True)
        return {"keys": [public | {"kid": "demo", "alg": "ES256", "use": "sig"}]}

    def session(self, user: User) -> dict[str, Any]:
        now = int(time.time())
        claims = {
            "iss": self.issuer,
            "aud": "authenticated",
            "sub": user.id,
            "role": "authenticated",
            "email": user.email,
            "is_anonymous": False,
            "iat": now,
            "exp": now + TOKEN_SECONDS,
            "session_id": str(uuid.uuid4()),
        }
        refresh = secrets.token_urlsafe(16)
        self._refresh[refresh] = user
        return {
            "access_token": jwt.encode(claims, self._key, "ES256", headers={"kid": "demo"}),
            "token_type": "bearer",
            "expires_in": TOKEN_SECONDS,
            "expires_at": now + TOKEN_SECONDS,
            "refresh_token": refresh,
            "user": user.view(),
        }

    def send(self, user: User, kind: str, redirect_to: str, challenge: str) -> None:
        token = secrets.token_urlsafe(16)
        self._links[token] = (user, challenge)
        query = urlencode({"token": token, "type": kind, "redirect_to": redirect_to})
        self.mail[user.email] = f"{self.issuer}/verify?{query}"
        print(f"Email to {user.email}: {self.mail[user.email]}", flush=True)

    def open_link(self, token: str) -> str:
        user, challenge = self._links.pop(token)
        user.is_confirmed = True
        code = secrets.token_urlsafe(16)
        self._codes[code] = (user, challenge)
        return code

    def exchange(self, code: str, verifier: str) -> User:
        user, challenge = self._codes.pop(code)
        digest = urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        if digest != challenge:
            raise KeyError(code)
        return user

    def refresh(self, token: str) -> User:
        return self._refresh.pop(token)

    def user_of(self, authorization: str) -> User:
        claims = jwt.decode(
            authorization.removeprefix("Bearer "),
            self._key.public_key(),
            ["ES256"],
            audience="authenticated",
        )
        return next(user for user in self.users.values() if user.id == claims["sub"])


def _refuse(code: str, message: str, status: int = 400) -> JSONResponse:
    content = {"code": status, "error_code": code, "msg": message}
    return JSONResponse(content, status_code=status)


def create_auth_app(server: AuthServer, page: str) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        CORSMiddleware, allow_origins=[page], allow_methods=["*"], allow_headers=["*"]
    )
    type Json = Annotated[dict[str, Any], Body()]

    @app.get("/auth/v1/.well-known/jwks.json")
    def keys() -> dict[str, Any]:
        return server.keys()

    @app.post("/auth/v1/signup")
    def sign_up(body: Json, redirect_to: str = "") -> Any:
        email, password = str(body["email"]).lower(), str(body["password"])
        if len(password) < MIN_PASSWORD:
            return _refuse("weak_password", "Password should be at least 8 characters.", 422)
        known = server.users.get(email)
        if known is None:
            known = server.users[email] = User(email, password)
        if not known.is_confirmed:
            server.send(known, "signup", redirect_to, str(body.get("code_challenge") or ""))
        return known.view()  # the same answer for a known address, as Supabase does

    @app.post("/auth/v1/token")
    def token(body: Json, grant_type: str) -> Any:
        try:
            if grant_type == "password":
                user = server.users[str(body["email"]).lower()]
                if user.password != body["password"]:
                    raise KeyError
                if not user.is_confirmed:
                    return _refuse("email_not_confirmed", "Email not confirmed")
            elif grant_type == "pkce":
                user = server.exchange(str(body["auth_code"]), str(body["code_verifier"]))
            else:
                user = server.refresh(str(body["refresh_token"]))
        except KeyError:
            return _refuse("invalid_credentials", "Invalid login credentials")
        return server.session(user)

    @app.get("/auth/v1/user")
    def show(authorization: Annotated[str, Header()]) -> Any:
        return server.user_of(authorization).view()

    @app.put("/auth/v1/user")
    def change(body: Json, authorization: Annotated[str, Header()]) -> Any:
        user = server.user_of(authorization)
        if len(str(body["password"])) < MIN_PASSWORD:
            return _refuse("weak_password", "Password should be at least 8 characters.", 422)
        user.password = str(body["password"])
        return user.view()

    @app.post("/auth/v1/recover")
    def recover(body: Json, redirect_to: str = "") -> dict[str, Any]:
        user = server.users.get(str(body["email"]).lower())
        if user is not None:
            server.send(user, "recovery", redirect_to, str(body.get("code_challenge") or ""))
        return {}

    @app.post("/auth/v1/logout")
    def sign_out() -> Response:
        return Response(status_code=204)

    @app.get("/auth/v1/verify")
    def verify(token: str, redirect_to: str) -> Response:
        try:
            code = server.open_link(token)
        except KeyError:
            problem = urlencode({"error_code": "otp_expired", "error": "access_denied"})
            return RedirectResponse(f"{redirect_to}?{problem}", 303)
        return RedirectResponse(f"{redirect_to}?code={code}", 303)

    @app.get("/test/mail")
    def mail(to: str) -> dict[str, str]:
        if to.lower() not in server.mail:
            raise HTTPException(404)
        return {"link": server.mail[to.lower()]}

    return app
