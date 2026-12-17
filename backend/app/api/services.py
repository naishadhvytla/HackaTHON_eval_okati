"""What the endpoints work with. It is built once at the start and passed in, also by the tests."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated, Final

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.ratelimit import RateLimiter
from app.auth.tokens import TokenVerifier
from app.config import ModelPrice, Settings
from app.db.configuration import Configuration
from app.intake.storage import FileStorage

UPLOADS_AT_ONCE: Final = 8


@dataclass(frozen=True, slots=True)
class Services:
    engine: AsyncEngine
    storage: FileStorage
    tokens: TokenVerifier | None = None  # without Supabase, nobody can sign in
    limiter: RateLimiter = field(default_factory=RateLimiter)
    link_seconds: int = 300  # how long a link to a file works (SEC-04)
    defaults: Configuration = field(default_factory=Configuration)  # from the environment
    models: tuple[str, str] = ("", "")  # evaluators A and B
    prices: Mapping[str, ModelPrice] = field(default_factory=dict)  # for the reports
    has_advisor: bool = False  # whether a model for the briefs is configured
    # Files in memory at the same time. Others wait, for example just before a deadline.
    uploads: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(UPLOADS_AT_ONCE))


def defaults_from(settings: Settings) -> Configuration:
    return Configuration(
        auto_finalization_enabled=settings.auto_finalization_enabled,
        criterion_gap_limit=settings.criterion_gap_limit,
        spot_check_share=settings.spot_check_share,
        llm_max_attempts=settings.llm_max_attempts,
        advisor_enabled=settings.advisor_enabled,
    )


def services_of(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


type UseServices = Annotated[Services, Depends(services_of)]
