"""A disposable local Postgres for the integration tests (ADR-0002, DEC-26).

    docker compose up -d db
    cd backend; uv run pytest -m integration

Every test gets an empty schema built by the real migrations. That wipes the database, so the
target is fixed: ``dual_lens_test`` on 127.0.0.1. ``DATABASE_URL`` is ignored on purpose, so a
real database can never be wiped by setting it. Without Postgres the tests fail, not skip.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from alembic import command

BACKEND = Path(__file__).resolve().parents[2]
TEST_DATABASE = "dual_lens_test"


def _url(database: str) -> URL:
    """Build the URL as an object: its repr hides the password if a test fails."""
    values = dotenv_values(BACKEND.parent / ".env") | dict(os.environ)
    password = values.get("POSTGRES_PASSWORD")
    if not password:
        pytest.fail("integration tests need POSTGRES_PASSWORD in .env (see .env.example)")
    return URL.create(
        "postgresql+asyncpg",
        username=values.get("POSTGRES_USER") or "dual_lens",
        password=password,
        host="127.0.0.1",
        port=int(values.get("POSTGRES_PORT") or 5432),
        database=database,
    )


async def _create_database_if_missing() -> None:
    admin = create_async_engine(_url("postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as connection:
            found = await connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": TEST_DATABASE}
            )
            if found is None:
                await connection.execute(text(f"CREATE DATABASE {TEST_DATABASE}"))
    finally:
        await admin.dispose()


async def _empty_schema(url: URL) -> None:
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("DROP SCHEMA public CASCADE"))
            await connection.execute(text("CREATE SCHEMA public"))
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def test_database() -> URL:
    asyncio.run(_create_database_if_missing())
    return _url(TEST_DATABASE)


@pytest.fixture
def alembic_config(test_database: URL, monkeypatch: pytest.MonkeyPatch) -> Config:
    """An empty schema, with Alembic pointed at the test database.

    This fixture is synchronous because ``alembic/env.py`` calls ``asyncio.run``, which cannot
    run inside the event loop of an async fixture.
    """
    asyncio.run(_empty_schema(test_database))
    monkeypatch.setenv("DATABASE_URL", test_database.render_as_string(hide_password=False))
    return Config(str(BACKEND / "alembic.ini"))


@pytest.fixture
def migrated(test_database: URL, alembic_config: Config) -> URL:
    command.upgrade(alembic_config, "head")
    return test_database


@pytest.fixture
async def engine(migrated: URL) -> AsyncIterator[AsyncEngine]:
    database = create_async_engine(migrated)
    yield database
    await database.dispose()
