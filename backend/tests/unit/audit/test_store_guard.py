"""The audit append refuses to run outside the scoring action's transaction (FR-18, TC-25)."""

from datetime import UTC, datetime
from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit


class NoTransaction:
    def in_transaction(self) -> bool:
        return False


async def test_append_outside_a_transaction_is_refused() -> None:
    connection = cast("AsyncConnection", cast("Any", NoTransaction()))
    with pytest.raises(RuntimeError, match="transaction"):
        await append_audit(
            connection,
            occurred_at=datetime(2026, 12, 14, tzinfo=UTC),
            actor_id=None,
            actor_role="system",
            action="test",
            entity_type="job",
            entity_id="j1",
            details={},
        )
