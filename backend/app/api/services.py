"""What the endpoints work with. It is built once at the start and passed in, also by the tests."""

from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.ratelimit import RateLimiter
from app.auth.tokens import TokenVerifier
from app.intake.storage import FileStorage


@dataclass(frozen=True, slots=True)
class Services:
    engine: AsyncEngine
    storage: FileStorage
    tokens: TokenVerifier | None = None  # without Supabase, nobody can sign in
    limiter: RateLimiter = field(default_factory=RateLimiter)


def services_of(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


type UseServices = Annotated[Services, Depends(services_of)]
