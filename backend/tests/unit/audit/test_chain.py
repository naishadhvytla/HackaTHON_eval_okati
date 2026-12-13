"""Hash-chained audit log: canonical events, chaining and tamper detection (FR-18, TC-26)."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.audit.chain import (
    GENESIS_HASH,
    AuditEvent,
    ChainedRow,
    build_chain,
    canonical_event_json,
    next_hash,
    verify_chain,
)

T0 = datetime(2026, 12, 14, 9, 30, tzinfo=UTC)


def event(sequence: int, **details: object) -> AuditEvent:
    return AuditEvent(
        sequence=sequence,
        occurred_at=T0 + timedelta(minutes=sequence),
        actor_id=None,
        actor_role="system",
        action="evaluation.auto_finalized",
        entity_type="evaluation_job",
        entity_id=f"job-{sequence}",
        details=details or {"final_score": Decimal("83.5")},
    )


def rows(count: int = 3) -> list[ChainedRow]:
    return build_chain([event(n) for n in range(1, count + 1)])


def test_canonical_json_is_sorted_compact_with_utc_and_exact_decimals() -> None:
    text = canonical_event_json(event(1, b=1, a=Decimal("83.50")))
    data = json.loads(text)
    assert text == json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert data["occurred_at"] == "2026-12-14T09:31:00.000000Z"
    assert data["details"] == {"a": "83.50", "b": 1}
    assert data["schema"] == "audit-event-1"


def test_detail_key_order_does_not_change_the_json() -> None:
    assert canonical_event_json(event(1, a=1, b=2)) == canonical_event_json(event(1, b=2, a=1))


def test_non_utc_times_are_converted_and_naive_times_refused() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    local = replace(event(1), occurred_at=datetime(2026, 12, 14, 15, 1, tzinfo=ist))
    assert '"occurred_at":"2026-12-14T09:31:00.000000Z"' in canonical_event_json(local)
    naive = datetime(2026, 12, 14, 9, 31)  # noqa: DTZ001 - deliberately naive
    with pytest.raises(ValueError, match="timezone"):
        canonical_event_json(replace(event(1), occurred_at=naive))


@pytest.mark.parametrize("bad", [Decimal("NaN"), Decimal("Infinity"), {1, 2}, object()])
def test_values_that_cannot_be_written_exactly_are_refused(bad: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        canonical_event_json(event(1, value=bad))


def test_next_hash_is_sha256_of_previous_plus_event_json() -> None:
    expected = hashlib.sha256(("ab" * 32 + '{"x":1}').encode("utf-8")).hexdigest()
    assert next_hash("ab" * 32, '{"x":1}') == expected


def test_a_built_chain_links_from_genesis_and_verifies() -> None:
    chained = rows(3)
    assert chained[0].previous_hash == GENESIS_HASH
    assert [r.previous_hash for r in chained[1:]] == [r.row_hash for r in chained[:-1]]
    report = verify_chain(chained)
    assert report.ok
    assert report.checked == 3
    assert report.first_bad_sequence is None


def test_empty_chain_is_valid() -> None:
    assert verify_chain([]).ok


def test_tc26_changed_event_content_is_found_at_that_row() -> None:
    chained = rows(3)
    tampered = chained[1].event_json.replace("83.5", "93.5")
    chained[1] = replace(chained[1], event_json=tampered)
    report = verify_chain(chained)
    assert (report.ok, report.first_bad_sequence, report.problem) == (False, 2, "hash_mismatch")


def test_rewritten_row_with_a_fresh_hash_breaks_the_next_link() -> None:
    chained = rows(3)
    tampered = chained[1].event_json.replace("83.5", "93.5")
    fresh = next_hash(chained[1].previous_hash, tampered)
    chained[1] = replace(chained[1], event_json=tampered, row_hash=fresh)
    report = verify_chain(chained)
    assert (report.first_bad_sequence, report.problem) == (3, "broken_link")


def test_deleted_row_is_found_as_a_sequence_gap() -> None:
    chained = rows(3)
    del chained[1]
    report = verify_chain(chained)
    assert (report.first_bad_sequence, report.problem) == (3, "sequence_gap")


def test_first_row_must_link_to_genesis() -> None:
    chained = rows(2)
    chained[0] = replace(chained[0], previous_hash="f" * 64)
    report = verify_chain(chained)
    assert (report.first_bad_sequence, report.problem) == (1, "broken_link")


def test_a_chain_can_continue_from_an_existing_head() -> None:
    first = rows(2)
    more = build_chain([event(3)], previous_hash=first[-1].row_hash)
    assert verify_chain([*first, *more]).ok


def test_event_sequence_must_be_positive() -> None:
    with pytest.raises(ValueError, match="sequence"):
        event(0)


def test_datetimes_inside_details_are_written_as_utc() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    text = canonical_event_json(event(1, released_at=datetime(2026, 12, 14, 15, 0, tzinfo=ist)))
    assert json.loads(text)["details"]["released_at"] == "2026-12-14T09:30:00.000000Z"
