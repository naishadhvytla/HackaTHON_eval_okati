"""The audit-chain check an administrator runs from the command line (UC-14, TC-26)."""

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from scripts import audit_check
from tests.support.builders import A82, B85, raw_output
from tests.support.worker import NOW, append_event, at, change, config, ready, rows
from worker.runner import process_next

pytestmark = pytest.mark.integration


async def _as_owner(engine: AsyncEngine, sql: str) -> None:
    """Change history the way only the table owner can: with the trigger switched off."""
    await change(engine, "ALTER TABLE audit_logs DISABLE TRIGGER audit_logs_append_only")
    await change(engine, sql)


async def _hash(engine: AsyncEngine, sequence: int) -> str:
    (row,) = await rows(engine, "SELECT row_hash FROM audit_logs WHERE sequence = :n", n=sequence)
    return str(row["row_hash"])


async def _three_events(engine: AsyncEngine) -> str:
    for n in range(1, 4):
        await append_event(engine, n)
    return await _hash(engine, 3)


async def test_an_untouched_chain_is_ok_and_shows_its_head(engine: AsyncEngine) -> None:
    head = await _three_events(engine)
    assert await audit_check.check(engine) == (
        0,
        f"Audit chain OK: 3 rows checked. Keep this anchor outside the database: 3:{head}",
    )


async def test_an_empty_log_is_reported_as_empty(engine: AsyncEngine) -> None:
    assert await audit_check.check(engine) == (0, "The audit log is empty.")


async def test_tc26_the_first_changed_row_is_named(engine: AsyncEngine) -> None:
    await _three_events(engine)
    await _as_owner(engine, "UPDATE audit_logs SET event_json = '{}' WHERE sequence = 2")
    assert await audit_check.check(engine) == (
        1,
        "AUDIT CHAIN BROKEN at row 2: hash_mismatch.",
    )


async def test_an_anchor_exposes_a_deleted_end_of_the_log(engine: AsyncEngine) -> None:
    # What is left is a valid, shorter chain. Only a copy of the old head shows the loss.
    head = await _three_events(engine)
    assert (await audit_check.check(engine, anchor=(3, head)))[0] == 0
    await _as_owner(engine, "DELETE FROM audit_logs WHERE sequence = 3")
    assert (await audit_check.check(engine))[0] == 0
    assert await audit_check.check(engine, anchor=(3, head)) == (
        1,
        "AUDIT CHAIN BROKEN: row 3 does not match the anchor.",
    )


async def test_a_finished_job_without_its_audit_event_is_reported(engine: AsyncEngine) -> None:
    await ready(engine)
    await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    assert (await audit_check.check(engine))[0] == 0
    await _as_owner(
        engine, "DELETE FROM audit_logs WHERE sequence = (SELECT max(sequence) FROM audit_logs)"
    )
    assert await audit_check.check(engine) == (
        1,
        "AUDIT LOG INCOMPLETE: 1 finished job(s) have no audit event.",
    )
