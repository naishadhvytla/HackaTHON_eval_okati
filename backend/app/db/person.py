"""A transaction on behalf of one person (SEC-02, DEC-96).

The database then shows and changes only what this person may see and change, even if a query
forgets to ask for it. Without a person, as in the worker, it shows everything. Use that in the API
only where nobody is signed in yet or where a rule needs more than the person may see, and say why.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine


@asynccontextmanager
async def as_person(engine: AsyncEngine, person: uuid.UUID) -> AsyncIterator[AsyncConnection]:
    """The setting ends with the transaction, so the next user of the connection starts clean."""
    async with engine.begin() as connection:
        await connection.execute(
            text("SELECT set_config('app.person', :person, true)"), {"person": str(person)}
        )
        yield connection
