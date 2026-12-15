"""The audit-chain check an administrator runs from the command line (UC-14, TC-26)."""

import pytest
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from scripts import audit_check
from tests.integration.test_audit_store import _append

pytestmark = pytest.mark.integration


async def _tampered(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(
            text("ALTER TABLE audit_logs DISABLE TRIGGER audit_logs_append_only")
        )
        await connection.execute(text("UPDATE audit_logs SET event_json = '{}' WHERE sequence = 2"))


async def test_an_untouched_chain_is_ok(engine: AsyncEngine) -> None:
    for n in range(1, 4):
        await _append(engine, n)
    assert await audit_check.check(engine) == (0, "Audit chain OK: 3 rows checked.")


async def test_tc26_the_first_changed_row_is_named(engine: AsyncEngine, migrated: URL) -> None:
    for n in range(1, 4):
        await _append(engine, n)
    await _tampered(engine)
    another_connection = create_async_engine(migrated)
    try:
        code, message = await audit_check.check(another_connection)
    finally:
        await another_connection.dispose()
    assert code == 1
    assert message == "AUDIT CHAIN BROKEN at row 2: hash_mismatch."
