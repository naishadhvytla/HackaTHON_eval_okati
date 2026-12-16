"""Whether the API runs, and whether it can do its work."""

import asyncio
from typing import Final, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text

from app.api.ratelimit import LIMITS, limited_by_address
from app.api.services import UseServices

READY_SECONDS: Final = 3.0

router = APIRouter(tags=["health"])


class Health(BaseModel):
    status: Literal["ok"]


@router.get("/health")
async def health() -> Health:
    """The process answers. The host restarts it if not, so this does not ask the database."""
    return Health(status="ok")


@router.get("/ready", dependencies=[Depends(limited_by_address(LIMITS.ready))])
async def ready(services: UseServices) -> Health:
    """The database answers too. Otherwise the answer is 503."""
    async with asyncio.timeout(READY_SECONDS), services.engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
    return Health(status="ok")
