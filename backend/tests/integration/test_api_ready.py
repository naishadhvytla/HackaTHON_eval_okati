"""The API with a real database behind it."""

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.api import application, client

pytestmark = pytest.mark.integration


async def test_the_api_is_ready_if_the_database_answers(engine: AsyncEngine) -> None:
    async with client(application(engine=engine)) as session:
        response = await session.get("/ready")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})
