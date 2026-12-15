"""The stored audit chain against a real Postgres 16 (TC-25, TC-26, ADR-0002)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.audit.store import append_audit, verify_stored_chain

pytestmark = pytest.mark.integration
T0 = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)


async def _append(engine: AsyncEngine, n: int) -> None:
    async with engine.begin() as connection:
        await append_audit(
            connection,
            occurred_at=T0 + timedelta(minutes=n),
            actor_id=None,
            actor_role="system",
            action="test.event",
            entity_type="job",
            entity_id=f"job-{n}",
            details={"n": n},
        )


async def test_appended_events_form_a_valid_chain(engine: AsyncEngine) -> None:
    for n in range(1, 4):
        await _append(engine, n)
    async with engine.connect() as connection:
        report = await verify_stored_chain(connection)
    assert (report.ok, report.checked) == (True, 3)


async def test_audit_rows_cannot_be_changed(engine: AsyncEngine) -> None:
    await _append(engine, 1)
    for statement in ("UPDATE audit_logs SET event_json = 'x'", "DELETE FROM audit_logs"):
        with pytest.raises(DBAPIError, match="append-only"):
            async with engine.begin() as connection:
                await connection.execute(text(statement))


async def _act_with_an_unwritable_audit_event(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(  # stands in for the scoring action
            text("INSERT INTO users (id, email) VALUES (gen_random_uuid(), 'a@test')")
        )
        await append_audit(
            connection,
            occurred_at=T0,
            actor_id=None,
            actor_role="system",
            action="test.event",
            entity_type="job",
            entity_id="job-1",
            details={"bad": object()},  # cannot be written, so the append fails
        )


async def test_tc25_a_failed_audit_append_rolls_back_the_action(engine: AsyncEngine) -> None:
    with pytest.raises(TypeError):
        await _act_with_an_unwritable_audit_event(engine)
    async with engine.connect() as connection:
        events = await connection.scalar(text("SELECT count(*) FROM audit_logs"))
        actions = await connection.scalar(text("SELECT count(*) FROM users"))
    assert (events, actions) == (0, 0)


async def test_tc26_a_row_changed_by_a_superuser_is_detected(engine: AsyncEngine) -> None:
    for n in range(1, 4):
        await _append(engine, n)
    trigger = "audit_logs_append_only"
    async with engine.begin() as connection:
        await connection.execute(text(f"ALTER TABLE audit_logs DISABLE TRIGGER {trigger}"))
        await connection.execute(
            text(
                "UPDATE audit_logs SET event_json = replace(event_json, 'job-2', 'job-9') "
                "WHERE sequence = 2"
            )
        )
        await connection.execute(text(f"ALTER TABLE audit_logs ENABLE TRIGGER {trigger}"))
    async with engine.connect() as connection:
        report = await verify_stored_chain(connection)
    assert (report.ok, report.first_bad_sequence, report.problem) == (False, 2, "hash_mismatch")
