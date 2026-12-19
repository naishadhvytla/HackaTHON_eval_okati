"""The login that the API and the worker use: only a member of ``dual_lens_app`` (DEC-63)."""

import asyncio

import pytest
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.db.engine import role_problem
from scripts import create_login as create_login_script
from scripts.create_login import LoginError, create_login
from tests.support.worker import change, rows

pytestmark = pytest.mark.integration
NAME = "dual_lens_made_login"
PASSWORD = "a-long-enough-password-1"  # noqa: S105 - only for this throwaway database


async def _limited(engine: AsyncEngine, password: str) -> AsyncEngine:
    return create_async_engine(engine.url.set(username=NAME, password=password))


async def _drop(engine: AsyncEngine) -> None:
    await change(engine, f"DROP ROLE IF EXISTS {NAME}")


async def test_the_new_login_can_do_no_more_than_the_application_role(engine: AsyncEngine) -> None:
    try:
        assert await create_login(engine, NAME, PASSWORD) == f"The login {NAME} was created."
        login = await _limited(engine, PASSWORD)
        try:
            assert await role_problem(login) is None
        finally:
            await login.dispose()
    finally:
        await _drop(engine)


async def test_running_it_again_only_changes_the_password(engine: AsyncEngine) -> None:
    try:
        await create_login(engine, NAME, PASSWORD)
        new = "another-long-password-22"
        assert await create_login(engine, NAME, new) == f"The login {NAME} has a new password."
        login = await _limited(engine, new)
        try:
            assert await role_problem(login) is None
        finally:
            await login.dispose()
    finally:
        await _drop(engine)


async def test_a_stronger_role_is_never_turned_into_the_login(engine: AsyncEngine) -> None:
    """A throwaway role with a right too many. Roles belong to the whole server: a mistake here
    must never touch a real one, such as the owner.
    """
    strong = "dual_lens_too_strong"
    await change(engine, f"DROP ROLE IF EXISTS {strong}")
    await change(engine, f"CREATE ROLE {strong} CREATEDB")
    try:
        with pytest.raises(LoginError, match="can do more than the application"):
            await create_login(engine, strong, PASSWORD)
        [row] = await rows(engine, "SELECT rolcanlogin FROM pg_roles WHERE rolname = :n", n=strong)
        assert row["rolcanlogin"] is False
    finally:
        await change(engine, f"DROP ROLE IF EXISTS {strong}")


@pytest.mark.parametrize(
    ("name", "password", "problem"),
    [
        ("Bad-Name", PASSWORD, "a name of small letters"),
        ("dual_lens_app", PASSWORD, "a name of its own"),
        (NAME, "short", "at least 16 characters"),
    ],
)
async def test_a_bad_name_or_password_is_refused(
    engine: AsyncEngine, name: str, password: str, problem: str
) -> None:
    with pytest.raises(LoginError, match=problem):
        await create_login(engine, name, password)


async def test_a_password_with_quotes_is_kept_as_it_is(engine: AsyncEngine) -> None:
    tricky = 'it\'s "quoted"; DROP TABLE x; --'
    try:
        await create_login(engine, NAME, tricky)
        login = await _limited(engine, tricky)
        try:
            assert await role_problem(login) is None
        finally:
            await login.dispose()
    finally:
        await _drop(engine)


def test_the_command_reads_its_settings_from_the_environment(
    migrated: URL, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", migrated.render_as_string(hide_password=False))
    monkeypatch.setenv("APP_DB_LOGIN", NAME)
    monkeypatch.setenv("APP_DB_PASSWORD", PASSWORD)
    assert create_login_script.main() == 0
    assert capsys.readouterr().out.strip() == f"The login {NAME} was created."
    owner = create_async_engine(migrated)

    async def drop() -> None:
        try:
            await _drop(owner)
        finally:
            await owner.dispose()

    asyncio.run(drop())
