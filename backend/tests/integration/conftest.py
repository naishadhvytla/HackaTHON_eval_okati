"""A disposable local Postgres for the integration tests (ADR-0002, DEC-26).

    docker compose up -d db
    cd backend; uv run pytest -m integration

The real migrations build one database, and every test gets a fresh copy of it, because copying is
much faster than migrating. Both are wiped, so their names are fixed: ``dual_lens_test`` and
``dual_lens_test_template`` on 127.0.0.1. ``DATABASE_URL`` is ignored on purpose, so a real
database can never be wiped by setting it. Without Postgres the tests fail, not skip.
"""

import asyncio
import os
import secrets
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from alembic import command
from app.db.models import APP_ROLE

BACKEND = Path(__file__).resolve().parents[2]
TEST_DATABASE = "dual_lens_test"
TEMPLATE_DATABASE = "dual_lens_test_template"
LOGIN = "dual_lens_test_login"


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


async def _recreate(database: str, *, template: str = "template1") -> None:
    """Both names come from the constants above, never from a setting."""
    admin = create_async_engine(_url("postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as connection:
            await connection.execute(text(f"DROP DATABASE IF EXISTS {database} WITH (FORCE)"))
            await connection.execute(text(f"CREATE DATABASE {database} TEMPLATE {template}"))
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
    asyncio.run(_recreate(TEST_DATABASE))
    return _url(TEST_DATABASE)


def _config(url: URL, patch: pytest.MonkeyPatch) -> Config:
    patch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    return Config(str(BACKEND / "alembic.ini"))


async def _accept_benchmark(url: URL) -> None:
    """For the two scripted models. Without it nothing is ever finalized by the rule."""
    engine = create_async_engine(url)
    try:
        await _run(
            engine,
            "INSERT INTO benchmark_runs (model_a, model_b, metrics, accepted) "
            "VALUES ('model-a', 'model-b', '{}', true)",
        )
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def template_database() -> str:
    asyncio.run(_recreate(TEMPLATE_DATABASE))
    with pytest.MonkeyPatch.context() as patch:
        command.upgrade(_config(_url(TEMPLATE_DATABASE), patch), "head")
    asyncio.run(_accept_benchmark(_url(TEMPLATE_DATABASE)))
    return TEMPLATE_DATABASE


@pytest.fixture
def alembic_config(test_database: URL, monkeypatch: pytest.MonkeyPatch) -> Config:
    """An empty schema, with Alembic pointed at the test database.

    This fixture is synchronous because ``alembic/env.py`` calls ``asyncio.run``, which cannot
    run inside the event loop of an async fixture.
    """
    asyncio.run(_empty_schema(test_database))
    return _config(test_database, monkeypatch)


@pytest.fixture
def migrated(test_database: URL, template_database: str) -> URL:
    asyncio.run(_recreate(TEST_DATABASE, template=template_database))
    return test_database


@pytest.fixture
async def engine(migrated: URL) -> AsyncIterator[AsyncEngine]:
    database = create_async_engine(migrated)
    yield database
    await database.dispose()


@pytest.fixture
async def app_engine(engine: AsyncEngine, migrated: URL) -> AsyncIterator[AsyncEngine]:
    """A login that has only the application role, created the way a deployment creates it."""
    password = secrets.token_hex(16)
    await _run(engine, f"CREATE ROLE {LOGIN} LOGIN PASSWORD '{password}' IN ROLE {APP_ROLE}")
    limited = create_async_engine(migrated.set(username=LOGIN, password=password))
    try:
        yield limited
    finally:
        await limited.dispose()
        await _run(engine, f"REASSIGN OWNED BY {LOGIN} TO CURRENT_USER")
        await _run(engine, f"DROP ROLE {LOGIN}")


async def _run(engine: AsyncEngine, sql: str) -> None:
    async with engine.begin() as connection:
        await connection.execute(text(sql))
