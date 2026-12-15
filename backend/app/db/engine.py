"""The database engine, built from DATABASE_URL (SEC-05)."""

from typing import Final

from sqlalchemy import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import ConfigurationError, Settings

DRIVER: Final = "postgresql+asyncpg"
_PROBLEM: Final = f"DATABASE_URL must be set, in the form {DRIVER}://user:password@host/database"


def build_engine(settings: Settings) -> AsyncEngine:
    """Build the engine. Errors never repeat the URL, because it holds the password."""
    if settings.database_url is None:
        raise ConfigurationError(_PROBLEM)
    try:
        url = make_url(settings.database_url.get_secret_value())
    except ArgumentError:
        raise ConfigurationError(_PROBLEM) from None
    if url.drivername != DRIVER:
        raise ConfigurationError(_PROBLEM)
    # hide_parameters keeps student work and model output out of SQLAlchemy's error messages.
    return create_async_engine(url, hide_parameters=True, pool_pre_ping=True)
