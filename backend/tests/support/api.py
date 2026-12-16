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
from app.api.services import Services
from app.config import Settings
from app.intake.storage import LocalStorage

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
    *, engine: AsyncEngine | None = None, root: Path | None = None, **values: Any
) -> FastAPI:
    services = Services(
        engine=engine or unreachable_engine(), storage=LocalStorage(root or Path("nowhere"))
    )
    return create_app(settings(**values), services)


@asynccontextmanager
async def client(app: FastAPI, **options: Any) -> AsyncIterator[httpx.AsyncClient]:
    """``address`` is the caller's network address."""
    address = options.pop("address", "203.0.113.7")
    transport = httpx.ASGITransport(app=app, client=(address, 50_000))
    async with httpx.AsyncClient(
        transport=transport, base_url="https://api.example", **options
    ) as session:
        yield session
