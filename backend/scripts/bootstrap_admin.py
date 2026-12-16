"""Make the first administrator:

    cd backend; uv run python -m scripts.bootstrap_admin ADDRESS
    cd backend; uv run python -m scripts.bootstrap_admin ADDRESS ID

Nobody can become an administrator through the web page, so the first one is made here, on the
server. The person has to register on the web page first. The first command shows who that is. Check
it with the person, because anyone can try to register with someone else's address. The second one,
with the ID it showed, grants the role. Once there is an administrator, this script refuses:
administrators grant roles themselves, and that is recorded.

Exit code 0: done. 1: the database cannot be used. 2: refused, or a wrong setting or argument.
"""

import asyncio
import sys
import uuid
from typing import Final

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import config as app_config
from app.auth.accounts import Account, UnknownPersonError, change_role, find_account
from app.config import ConfigurationError
from app.db.engine import build_engine, describe_error
from app.db.jobs import database_time
from app.db.models import user_roles, users
from app.domain.roles import Role

_MOST_ARGUMENTS: Final = 2


async def find_person(engine: AsyncEngine, address: str) -> Account | None:
    async with engine.connect() as connection:
        user_id = await connection.scalar(
            select(users.c.id).where(func.lower(users.c.email) == address.strip().lower())
        )
        return None if user_id is None else await find_account(connection, user_id)


async def make_first_administrator(engine: AsyncEngine, person: uuid.UUID) -> str | None:
    """Return why it was refused, or None if it was done."""
    async with engine.begin() as connection:  # nobody is signed in on the server
        await connection.execute(text("LOCK TABLE user_roles IN SHARE ROW EXCLUSIVE MODE"))
        found = await connection.execute(
            select(user_roles.c.user_id).where(user_roles.c.role == Role.ADMINISTRATOR.value)
        )
        if found.first() is not None:
            return "there is already an administrator, who can grant roles"
        try:
            await change_role(
                connection,
                administrator=None,
                user_id=person,
                role=Role.ADMINISTRATOR,
                is_granted=True,
                now=await database_time(connection),
            )
        except UnknownPersonError:
            return "nobody has this ID"
    return None


async def _answer(engine: AsyncEngine, address: str, confirmed: str) -> tuple[int, str]:
    person = await find_person(engine, address)
    if person is None:
        return 2, "Nobody has registered with this address yet."
    if not confirmed:
        return 2, (
            f"{person.display_name}, {person.college or 'no college'}, ID {person.id}\n"
            "If this is the right person, run the same command again with the ID at the end."
        )
    if confirmed != str(person.id):
        return 2, "This is not the ID of the person with this address."
    problem = await make_first_administrator(engine, person.id)
    if problem is not None:
        return 2, f"Refused: {problem}."
    return 0, f"Done. {person.display_name} is now an administrator."


async def _run(engine: AsyncEngine, address: str, confirmed: str) -> int:
    try:
        code, answer = await _answer(engine, address, confirmed)
    except Exception as exc:  # noqa: BLE001 - its text may name the login
        code, answer = 1, f"The database cannot be used: {describe_error(exc)}"
    finally:
        await engine.dispose()
    print(answer)
    return code


def main(arguments: list[str]) -> int:
    address, confirmed, *rest = [*arguments, "", ""]
    if any(rest) or len(arguments) > _MOST_ARGUMENTS or "@" not in address or "@" in confirmed:
        print("Usage: uv run python -m scripts.bootstrap_admin person@example.org [ID]")
        return 2
    try:
        engine = build_engine(app_config.load_settings())
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}. Check .env against .env.example.")
        return 2
    return asyncio.run(_run(engine, address, confirmed))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
