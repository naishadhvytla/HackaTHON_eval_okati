"""Create the login for the API and the worker, or give it a new password (DEC-63).

    cd backend; uv run python -m scripts.create_login

Run it as the owner of the database, after the migrations: ``DATABASE_URL`` names the owner,
``APP_DB_LOGIN`` the login (``dual_lens_login`` if it is not set) and ``APP_DB_PASSWORD`` its
password. The login becomes a member of ``dual_lens_app`` and nothing more, so it cannot rewrite
history. A role that can do more is never turned into this login.

Exit code 0: done. 1: refused. 2: not configured. 3: the database could not be reached.
"""

import asyncio
import os
import re
import sys
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from app.db.engine import describe_error
from app.db.models import APP_ROLE

DEFAULT_LOGIN: Final = "dual_lens_login"
MIN_PASSWORD: Final = 16
_NAME: Final = re.compile(r"[a-z_][a-z0-9_]{0,62}")


class LoginError(Exception):
    """This login cannot be made safely."""


async def _is_stronger(connection: AsyncConnection, name: str) -> bool:
    """A superuser, a role that may skip row security, or one that owns or may create things."""
    found = await connection.execute(
        text(
            "SELECT rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR EXISTS ("
            "SELECT FROM pg_class WHERE relnamespace = 'public'::regnamespace "
            "AND pg_has_role(r.oid, relowner, 'MEMBER')) FROM pg_roles r WHERE rolname = :n"
        ),
        {"n": name},
    )
    return bool(found.scalar_one())


async def create_login(engine: AsyncEngine, name: str, password: str) -> str:
    """Return what was done. LoginError if it would be unsafe."""
    if _NAME.fullmatch(name) is None:
        msg = "the login needs a name of small letters, digits and _"
        raise LoginError(msg)
    if name == APP_ROLE:
        msg = f"the login needs a name of its own, not {APP_ROLE}"
        raise LoginError(msg)
    if len(password) < MIN_PASSWORD:
        msg = f"the password needs at least {MIN_PASSWORD} characters"
        raise LoginError(msg)
    async with engine.begin() as connection:
        exists = await connection.scalar(
            text("SELECT EXISTS (SELECT FROM pg_roles WHERE rolname = :n)"), {"n": name}
        )
        if exists and await _is_stronger(connection, name):
            msg = f"the role {name} can do more than the application may"
            raise LoginError(msg)
        # Postgres quotes the name and the password itself: nothing typed becomes SQL.
        verb = "ALTER" if exists else "CREATE"
        statement = await connection.scalar(
            text(
                f"SELECT format('{verb} ROLE %I LOGIN PASSWORD %L', "
                "CAST(:n AS text), CAST(:p AS text))"
            ),
            {"n": name, "p": password},
        )
        await connection.execute(text(str(statement)))
        await connection.execute(text(f'GRANT {APP_ROLE} TO "{name}"'))
    return f"The login {name} has a new password." if exists else f"The login {name} was created."


def main() -> int:
    url = os.environ.get("DATABASE_URL")
    password = os.environ.get("APP_DB_PASSWORD")
    if not url or not password:
        print("Configuration error: set DATABASE_URL (the owner) and APP_DB_PASSWORD.")
        return 2
    name = os.environ.get("APP_DB_LOGIN") or DEFAULT_LOGIN
    engine = create_async_engine(url)

    async def run() -> str:
        try:
            return await create_login(engine, name, password)
        finally:
            await engine.dispose()

    try:
        print(asyncio.run(run()))
    except LoginError as exc:
        print(f"Refused: {exc}.")
        return 1
    except Exception as exc:  # noqa: BLE001 - an outage is reported, not hidden
        print(f"The login could not be made: {describe_error(exc)}.")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
