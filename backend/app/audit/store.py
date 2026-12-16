"""Appending to, and checking, the stored audit chain (FR-18, TC-25, TC-26).

``append_audit`` must run inside the caller's transaction, the same one as the scoring action.
It refuses a connection with no transaction, but only the caller can make sure that the action
is in the same one.
A transaction-scoped advisory lock serialises appends, so two writers can never fork the chain.
If the append fails, the whole transaction rolls back, and so does the action (TC-25).
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Final

from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.chain import (
    GENESIS_HASH,
    AuditEvent,
    ChainedRow,
    ChainReport,
    build_chain,
    verify_chain,
)
from app.db.models import audit_logs

# A fixed 64-bit key for pg_advisory_xact_lock ("duallens" in ASCII).
AUDIT_LOCK_KEY: Final = 0x6475616C6C656E73


async def append_audit(  # noqa: PLR0913 - one argument per audit field
    connection: AsyncConnection,
    *,
    occurred_at: datetime,
    actor_id: str | None,
    actor_role: str,
    action: str,
    entity_type: str,
    entity_id: str,
    details: Mapping[str, object],
) -> ChainedRow:
    if not connection.in_transaction():
        msg = "append_audit must run inside the scoring action's transaction"
        raise RuntimeError(msg)
    await connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": AUDIT_LOCK_KEY})
    # People may add to the log without being able to read it, so a function gives the last row.
    found = await connection.execute(text("SELECT last_sequence, last_hash FROM audit_head()"))
    head = found.first()
    sequence = 1 if head is None else head.last_sequence + 1
    previous = GENESIS_HASH if head is None else head.last_hash
    event = AuditEvent(
        sequence=sequence,
        occurred_at=occurred_at,
        actor_id=actor_id,
        actor_role=actor_role,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details,
    )
    (row,) = build_chain([event], previous_hash=previous)
    await connection.execute(
        insert(audit_logs).values(
            sequence=row.sequence,
            event_json=row.event_json,
            previous_hash=row.previous_hash,
            row_hash=row.row_hash,
        )
    )
    return row


async def verify_stored_chain(connection: AsyncConnection) -> ChainReport:
    """Read the whole chain in order and verify it (the admin chain check, UC-14)."""
    result = await connection.execute(
        select(
            audit_logs.c.sequence,
            audit_logs.c.event_json,
            audit_logs.c.previous_hash,
            audit_logs.c.row_hash,
        ).order_by(audit_logs.c.sequence)
    )
    rows = [ChainedRow(r.sequence, r.event_json, r.previous_hash, r.row_hash) for r in result]
    return verify_chain(rows)


async def finished_jobs_without_audit(connection: AsyncConnection) -> int:
    """Count finished jobs with no "job.evaluated" event.

    Each result is stored together with its event, so a missing one means the log was cut short.
    The chain alone cannot show that: what is left is still a valid, shorter chain.
    """
    missing = await connection.execute(
        text(
            "SELECT count(*) FROM evaluation_jobs j WHERE j.state <> 'PENDING' AND NOT EXISTS ("
            "SELECT 1 FROM audit_logs a WHERE a.event_json::jsonb ->> 'action' = 'job.evaluated' "
            "AND a.event_json::jsonb ->> 'entity_id' = j.id::text)"
        )
    )
    count: int = missing.scalar_one()
    return count
