"""Calling the API in a test, without a network or a server."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.api.main import create_app
from app.api.services import Services, defaults_from
from app.config import Settings
from app.intake.storage import LocalStorage
from tests.support.auth import KeyServer, verifier

ORIGIN = "https://duallens.example"


def settings(**values: Any) -> Settings:
    defaults: dict[str, Any] = {
        "evaluator_a_model": "a",
        "evaluator_a_provider": "pa",
        "evaluator_b_model": "b",
        "evaluator_b_provider": "pb",
        "cors_allowed_origins": (ORIGIN,),
    }
    return Settings(_env_file=None, **(defaults | values))


LIVE: dict[str, Any] = {
    "evaluator_mode": "live",
    "llm_base_url": "https://gateway.example",
    "llm_api_key": SecretStr("k"),
}


def unreachable_engine() -> AsyncEngine:
    """Port 1 has no database. Tests that need one pass their own engine."""
    return create_async_engine("postgresql+asyncpg://u@127.0.0.1:1/none")


def application(
    *,
    engine: AsyncEngine | None = None,
    root: Path | None = None,
    has_supabase: bool = True,
    keys: KeyServer | None = None,
    **values: Any,
) -> FastAPI:
    """Without Supabase nobody can sign in. ``keys`` is where its keys come from."""
    configured = settings(**values)
    services = Services(
        engine=engine or unreachable_engine(),
        storage=LocalStorage(root or Path("nowhere")),
        tokens=verifier(keys) if has_supabase else None,
        defaults=defaults_from(configured),
        models=(configured.evaluator_a_model, configured.evaluator_b_model),
        prices=configured.model_prices_json,
        has_advisor=configured.advisor_model in configured.model_prices_json,
    )
    return create_app(configured, services)


@asynccontextmanager
async def client(app: FastAPI, **options: Any) -> AsyncIterator[httpx.AsyncClient]:
    """``address`` is the caller's network address."""
    address = options.pop("address", "203.0.113.7")
    transport = httpx.ASGITransport(app=app, client=(address, 50_000))
    async with httpx.AsyncClient(
        transport=transport, base_url="https://api.example", **options
    ) as session:
        yield session
