"""The database engine, built from DATABASE_URL, and checks on its login (SEC-05, DEC-63)."""

from typing import Final

from sqlalchemy import make_url, text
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


def describe_error(exc: BaseException) -> str:
    """Type and SQLSTATE only: a database error's text can quote a row with student work."""
    sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
    return type(exc).__name__ + (f" (SQLSTATE {sqlstate})" if sqlstate else "")


async def role_problem(engine: AsyncEngine) -> str | None:
    """Say why this login could rewrite history, or None if it is limited as DEC-63 requires."""
    async with engine.connect() as connection:
        result = await connection.execute(
            text(
                "SELECT rolsuper OR rolbypassrls AS bypasses, EXISTS ("
                "SELECT FROM pg_class WHERE relnamespace = 'public'::regnamespace "
                "AND relkind = 'r' AND pg_has_role(current_user, relowner, 'MEMBER')) AS owns "
                "FROM pg_roles WHERE rolname = current_user"
            )
        )
        login = result.one()
    if login.bypasses:
        return "the database login is a superuser or bypasses row security"
    if login.owns:
        return "the database login owns the tables"
    return None
