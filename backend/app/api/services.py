"""What the endpoints work with. It is built once at the start and passed in, also by the tests."""

import asyncio
from dataclasses import dataclass, field
from typing import Annotated, Final

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.ratelimit import RateLimiter
from app.auth.tokens import TokenVerifier
from app.intake.storage import FileStorage

UPLOADS_AT_ONCE: Final = 8


@dataclass(frozen=True, slots=True)
class Services:
    engine: AsyncEngine
    storage: FileStorage
    tokens: TokenVerifier | None = None  # without Supabase, nobody can sign in
    limiter: RateLimiter = field(default_factory=RateLimiter)
    link_seconds: int = 300  # how long a link to a file works (SEC-04)
    # Files in memory at the same time. Others wait, for example just before a deadline.
    uploads: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(UPLOADS_AT_ONCE))


def services_of(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


type UseServices = Annotated[Services, Depends(services_of)]
