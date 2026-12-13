"""Hash-chained audit events (FR-18, SEC-09, TC-26). Pure: no database.

Each row stores its canonical event JSON, the previous row's hash and its own hash:
``hash = SHA-256(previous_hash + canonical_event_json)``. The first row links to a genesis value
of 64 zeros.

``verify_chain`` finds the first row whose content changed, whose link broke, or whose sequence
number skips (a deleted row). Removing rows from the end of the chain can only be caught with an
external anchor, such as the head hash recorded elsewhere. That is part of the Phase 8 runbook.
"""

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Final, Literal

GENESIS_HASH: Final = "0" * 64
EVENT_SCHEMA_VERSION: Final = "audit-event-1"

type ChainProblem = Literal["hash_mismatch", "broken_link", "sequence_gap"]


@dataclass(frozen=True, slots=True)
class AuditEvent:
    sequence: int
    occurred_at: datetime
    actor_id: str | None
    actor_role: str
    action: str
    entity_type: str
    entity_id: str
    details: Mapping[str, object]

    def __post_init__(self) -> None:
        if self.sequence < 1:
            msg = "audit sequence numbers start at 1"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class ChainedRow:
    sequence: int
    event_json: str
    previous_hash: str
    row_hash: str


@dataclass(frozen=True, slots=True)
class ChainReport:
    ok: bool
    checked: int
    first_bad_sequence: int | None = None
    problem: ChainProblem | None = None


def _utc(moment: datetime) -> str:
    if moment.tzinfo is None:
        msg = "audit times need a timezone"
        raise ValueError(msg)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _encode(value: object) -> object:
    if isinstance(value, Decimal):
        if not value.is_finite():
            msg = "audit values must be finite numbers"
            raise ValueError(msg)
        return str(value)
    if isinstance(value, datetime):
        return _utc(value)
    msg = f"cannot write {type(value).__name__} into an audit event"
    raise TypeError(msg)


def canonical_event_json(event: AuditEvent) -> str:
    """Write the event with sorted keys, compact separators, UTC times and exact Decimal text.

    The same event always gives the same text.
    """
    payload = {
        "schema": EVENT_SCHEMA_VERSION,
        "sequence": event.sequence,
        "occurred_at": _utc(event.occurred_at),
        "actor_id": event.actor_id,
        "actor_role": event.actor_role,
        "action": event.action,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "details": dict(event.details),
    }
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
        default=_encode,
    )


def next_hash(previous_hash: str, event_json: str) -> str:
    return hashlib.sha256((previous_hash + event_json).encode("utf-8")).hexdigest()


def build_chain(
    events: Iterable[AuditEvent], previous_hash: str = GENESIS_HASH
) -> list[ChainedRow]:
    """Chain events onto ``previous_hash``, the hash of the current head row."""
    rows: list[ChainedRow] = []
    for event in events:
        event_json = canonical_event_json(event)
        row_hash = next_hash(previous_hash, event_json)
        rows.append(ChainedRow(event.sequence, event_json, previous_hash, row_hash))
        previous_hash = row_hash
    return rows


def verify_chain(rows: Sequence[ChainedRow], genesis: str = GENESIS_HASH) -> ChainReport:
    """Check the whole chain from genesis. Report the first bad row, and why it is bad."""
    expected_previous = genesis
    for expected_sequence, row in enumerate(rows, start=1):
        problem: ChainProblem | None = None
        if row.sequence != expected_sequence:
            problem = "sequence_gap"
        elif row.previous_hash != expected_previous:
            problem = "broken_link"
        elif next_hash(row.previous_hash, row.event_json) != row.row_hash:
            problem = "hash_mismatch"
        if problem is not None:
            return ChainReport(False, expected_sequence - 1, row.sequence, problem)
        expected_previous = row.row_hash
    return ChainReport(True, len(rows))
