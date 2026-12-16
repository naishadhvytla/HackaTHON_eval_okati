"""The application logging in as a member of ``dual_lens_app``, as it must in production (DEC-63)."""

import secrets
from collections.abc import AsyncIterator
from decimal import Decimal

import pytest
from pydantic import SecretStr
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import Settings
from app.db.engine import build_engine, role_problem
from app.db.models import APP_ROLE
from app.review.spot_check_store import draw_spot_check
from tests.support.builders import A82, B85, raw_output
from tests.support.worker import NOW, at, change, config, outcome, ready, rows
from worker.runner import process_next

pytestmark = pytest.mark.integration
LOGIN = "dual_lens_test_login"


@pytest.fixture
async def app_engine(engine: AsyncEngine, migrated: URL) -> AsyncIterator[AsyncEngine]:
    """A login that has only the application role, created the way a deployment creates it."""
    password = secrets.token_hex(16)
    await change(engine, f"CREATE ROLE {LOGIN} LOGIN PASSWORD '{password}' IN ROLE {APP_ROLE}")
    limited = create_async_engine(migrated.set(username=LOGIN, password=password))
    try:
        yield limited
    finally:
        await limited.dispose()
        await change(engine, f"REASSIGN OWNED BY {LOGIN} TO CURRENT_USER")
        await change(engine, f"DROP ROLE {LOGIN}")


async def test_the_application_role_is_enough_for_the_whole_job(app_engine: AsyncEngine) -> None:
    seed = await ready(app_engine)
    assert await process_next(app_engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    assert (await outcome(app_engine))[0] == "AUTO_FINALIZED"
    async with app_engine.begin() as connection:
        await draw_spot_check(
            connection,
            hackathon_id=seed.hackathon,
            share=Decimal(1),
            actor_id=str(seed.user),
            actor_role="ORGANIZER",
            now=NOW,
        )
    assert len(await rows(app_engine, "SELECT id FROM spot_checks")) == 1


async def test_only_the_limited_login_passes_the_role_check(
    engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    assert await role_problem(app_engine) is None
    assert (
        await role_problem(engine) == "the database login is a superuser or bypasses row security"
    )
    await change(engine, f"ALTER TABLE benchmark_runs OWNER TO {LOGIN}")
    assert await role_problem(app_engine) == "the database login owns the tables"


async def test_no_statement_can_wait_or_run_forever(migrated: URL) -> None:
    """A worker that waits too long would lose its job to another one."""
    configured = build_engine(
        Settings(
            _env_file=None,
            database_url=SecretStr(migrated.render_as_string(hide_password=False)),
            evaluator_a_model="a",
            evaluator_a_provider="pa",
            evaluator_b_model="b",
            evaluator_b_provider="pb",
        )
    )
    try:
        limits = await rows(
            configured,
            "SELECT current_setting('lock_timeout') AS waiting, "
            "current_setting('statement_timeout') AS running",
        )
    finally:
        await configured.dispose()
    assert limits == [{"waiting": "10s", "running": "30s"}]
