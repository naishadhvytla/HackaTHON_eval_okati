"""Submission text is deleted 180 days after release, and never earlier (SEC-10, BD-08, NFR-06).

For a submission that is never released, the 180 days start at the hackathon's deadline (DEC-86).
"""

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.models import APP_ROLE
from app.db.retention import ExpiredText, delete_raw_text, expired_texts
from tests.support.builders import A82, B85, raw_output
from tests.support.database import Seed, seed_package
from tests.support.worker import NOW, at, change, config, events, ready, rows
from worker.runner import process_next

pytestmark = pytest.mark.integration


async def _draft(engine: AsyncEngine) -> Seed:
    async with engine.begin() as connection:
        return await seed_package(connection)


async def _released(engine: AsyncEngine, days_ago: str, *, like: Seed | None = None) -> Seed:
    """An evaluated submission with one file, released this long ago."""
    seed = await ready(engine, like=like)
    await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    await change(engine, "ALTER TABLE submission_files DISABLE TRIGGER USER")
    await change(
        engine,
        "INSERT INTO submission_files (submission_id, storage_path, original_name, content_type, "
        "size_bytes, sha256) VALUES (:s, :p, 'asha.pdf', 'application/pdf', 9, repeat('0', 64))",
        s=seed.submission,
        p=f"files/{seed.submission}",
    )
    await change(engine, "ALTER TABLE submission_files ENABLE TRIGGER USER")
    await change(
        engine, "UPDATE submissions SET state = 'RELEASED' WHERE id = :s", s=seed.submission
    )
    await change(engine, "ALTER TABLE submissions DISABLE TRIGGER USER")
    await change(
        engine,
        "UPDATE submissions SET released_at = now() - CAST(:d AS text)::interval WHERE id = :s",
        d=days_ago,
        s=seed.submission,
    )
    await change(engine, "ALTER TABLE submissions ENABLE TRIGGER USER")
    return seed


async def _aged(engine: AsyncEngine, *, deadline: str, submission: str) -> None:
    """Move the only hackathon's deadline and the only submission this far into the past."""
    await change(
        engine,
        "UPDATE hackathons SET starts_at = now() - interval '9 years', "
        "submission_deadline = now() - CAST(:d AS text)::interval",
        d=deadline,
    )
    await change(engine, "ALTER TABLE submissions DISABLE TRIGGER USER")
    await change(
        engine,
        "UPDATE submissions SET created_at = now() - CAST(:a AS text)::interval, submitted_at = "
        "CASE WHEN submitted_at IS NOT NULL THEN now() - CAST(:a AS text)::interval END",
        a=submission,
    )
    await change(engine, "ALTER TABLE submissions ENABLE TRIGGER USER")


async def _as_app(engine: AsyncEngine, sql: str) -> None:
    async with engine.begin() as connection:
        await connection.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
        await connection.execute(text(sql))


async def _expired(engine: AsyncEngine) -> list[ExpiredText]:
    async with engine.connect() as connection:
        return await expired_texts(connection)


async def _delete(engine: AsyncEngine, expired: ExpiredText) -> None:
    async with engine.begin() as connection:
        await connection.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
        await delete_raw_text(connection, expired.submission_id, now=NOW)


SUBMISSION = (
    "UPDATE submissions SET raw_text_deleted_at = now(), abstract = NULL, alignment = NULL, "
    "technologies = NULL, github_url = NULL, demo_url = NULL"
)
PACKAGE = "UPDATE evaluation_packages SET package_json = NULL"
FILE = "UPDATE submission_files SET storage_path = NULL, original_name = NULL"


async def test_the_text_goes_and_the_scores_and_the_history_stay(engine: AsyncEngine) -> None:
    seed = await _released(engine, "180 days")
    kept: dict[str, Any] = {
        table: await rows(engine, f"SELECT * FROM {table} ORDER BY id")
        for table in ("evaluations", "criterion_scores", "verification_results")
    }
    (package,) = await rows(engine, "SELECT * FROM evaluation_packages")
    (expired,) = await _expired(engine)
    assert expired == ExpiredText(seed.submission, (f"files/{seed.submission}",))

    await _delete(engine, expired)

    (submission,) = await rows(engine, "SELECT * FROM submissions")
    texts = ("abstract", "alignment", "technologies", "github_url", "demo_url")
    assert [submission[column] for column in texts] == [None] * 5
    assert (submission["title"], submission["state"]) == ("Synthetic project", "RELEASED")
    assert await rows(engine, "SELECT * FROM evaluation_packages") == [
        {**package, "package_json": None}
    ]
    (file,) = await rows(engine, "SELECT storage_path, original_name, sha256 FROM submission_files")
    assert file == {"storage_path": None, "original_name": None, "sha256": "0" * 64}
    for table, before in kept.items():
        assert await rows(engine, f"SELECT * FROM {table} ORDER BY id") == before
    (event,) = await events(engine, "submission.text_deleted")
    assert event["entity_id"] == str(seed.submission)
    assert event["details"] == {"files": 1, "packages": 1}
    assert await _expired(engine) == []


async def test_only_text_that_is_due_is_listed(engine: AsyncEngine) -> None:
    first = await _released(engine, "181 days")
    await _released(engine, "179 days 23 hours", like=first)
    await ready(engine, like=first)
    assert [expired.submission_id for expired in await _expired(engine)] == [first.submission]


@pytest.mark.parametrize("attack", [SUBMISSION, PACKAGE, FILE], ids=["form", "package", "file"])
async def test_no_text_can_be_deleted_early(engine: AsyncEngine, attack: str) -> None:
    await _released(engine, "179 days 23 hours")
    with pytest.raises(DBAPIError, match=r"is locked|is append-only"):
        await _as_app(engine, attack)


@pytest.mark.parametrize("attack", [SUBMISSION, PACKAGE], ids=["form", "package"])
async def test_no_text_can_be_deleted_before_release(engine: AsyncEngine, attack: str) -> None:
    await ready(engine)
    with pytest.raises(DBAPIError, match=r"is locked|is append-only"):
        await _as_app(engine, attack)


@pytest.mark.parametrize(
    "attack",
    [
        "UPDATE evaluation_packages SET package_json = 'other'",
        "UPDATE evaluation_packages SET package_json = NULL, package_hash = 'x'",
        "DELETE FROM evaluation_packages",
        "UPDATE submissions SET abstract = 'other'",
        "UPDATE submissions SET abstract = NULL",
        "UPDATE submissions SET raw_text_deleted_at = now(), abstract = NULL",
        f"{SUBMISSION}, title = 'other'",
        f"{SUBMISSION}, released_at = now()",
        "UPDATE submission_files SET storage_path = 'other'",
        "UPDATE submission_files SET storage_path = NULL",
        f"{FILE}, sha256 = repeat('1', 64)",
        "DELETE FROM submission_files",
    ],
)
async def test_expired_text_can_be_deleted_but_nothing_can_be_rewritten(
    engine: AsyncEngine, attack: str
) -> None:
    await _released(engine, "200 days")
    """The owner's login is refused as well, so this does not depend on missing rights."""
    refused = r"is locked|is append-only|permission denied|is_deleted_completely"
    for attempt in (_as_app, change):
        with pytest.raises(DBAPIError, match=refused):
            await attempt(engine, attack)


# ---------------------------------------------------------------- never released
@pytest.mark.parametrize("submitted", [True, False])
async def test_text_that_is_never_released_goes_after_the_deadline(
    engine: AsyncEngine, submitted: bool
) -> None:
    seed = await ready(engine) if submitted else await _draft(engine)
    await _aged(engine, deadline="180 days", submission="181 days")
    (expired,) = await _expired(engine)
    assert expired.submission_id == seed.submission
    await _delete(engine, expired)
    (row,) = await rows(
        engine,
        "SELECT s.abstract, s.raw_text_deleted_at IS NOT NULL AS gone, p.package_json "
        "FROM submissions s JOIN evaluation_packages p ON p.submission_id = s.id",
    )
    assert row == {"abstract": None, "gone": True, "package_json": None}


@pytest.mark.parametrize(
    ("deadline", "submission"),
    [
        ("179 days 23 hours", "181 days"),
        ("400 days", "1 day"),  # a mistyped year must not delete new work
    ],
)
@pytest.mark.parametrize("submitted", [True, False])
async def test_unreleased_text_is_never_deleted_early(
    engine: AsyncEngine, submitted: bool, deadline: str, submission: str
) -> None:
    await (ready(engine) if submitted else _draft(engine))
    await _aged(engine, deadline=deadline, submission=submission)
    assert await _expired(engine) == []
    for attack in (SUBMISSION, PACKAGE):
        with pytest.raises(DBAPIError, match=r"is locked|is append-only"):
            await _as_app(engine, attack)


async def test_without_a_deadline_nothing_is_due(engine: AsyncEngine) -> None:
    await _draft(engine)
    await _aged(engine, deadline="200 days", submission="200 days")
    await change(engine, "UPDATE hackathons SET submission_deadline = NULL")
    assert await _expired(engine) == []


async def test_a_late_release_starts_the_time_again(engine: AsyncEngine) -> None:
    await _released(engine, "10 days")
    await _aged(engine, deadline="300 days", submission="300 days")
    assert await _expired(engine) == []


@pytest.mark.parametrize(
    "attack",
    [
        "UPDATE submissions SET state = 'SUBMITTED'",
        "UPDATE submissions SET abstract = 'new'",
        "UPDATE submissions SET raw_text_deleted_at = NULL",
        "INSERT INTO submission_files (submission_id, storage_path, original_name, content_type, "
        "size_bytes, sha256) SELECT id, 'p', 'n', 't', 9, repeat('0', 64) FROM submissions",
    ],
)
async def test_a_draft_whose_text_is_gone_cannot_be_used_again(
    engine: AsyncEngine, attack: str
) -> None:
    await _draft(engine)
    await change(engine, "UPDATE submissions SET submitted_at = now(), consent_at = now()")
    await _aged(engine, deadline="200 days", submission="200 days")
    (expired,) = await _expired(engine)
    await _delete(engine, expired)
    with pytest.raises(DBAPIError, match="is locked"):
        await change(engine, attack)


async def test_text_cannot_be_deleted_while_the_status_changes(engine: AsyncEngine) -> None:
    """Otherwise an old draft could be submitted without its details."""
    await _draft(engine)
    await change(engine, "UPDATE submissions SET submitted_at = now(), consent_at = now()")
    await _aged(engine, deadline="200 days", submission="200 days")
    with pytest.raises(DBAPIError, match="is locked"):
        await change(engine, f"{SUBMISSION}, state = 'SUBMITTED'")


async def test_text_is_deleted_once(engine: AsyncEngine) -> None:
    await _released(engine, "200 days")
    (expired,) = await _expired(engine)
    await _delete(engine, expired)
    with pytest.raises(LookupError, match="no text that is due"):
        await _delete(engine, expired)
    assert len(await events(engine, "submission.text_deleted")) == 1


async def test_the_database_sets_the_time_of_deletion(engine: AsyncEngine) -> None:
    """It is the proof that the text was deleted on time."""
    await _released(engine, "200 days")
    await _as_app(engine, SUBMISSION.replace("now()", "'1970-01-01'"))
    sql = "SELECT raw_text_deleted_at > now() - interval '1 minute' AS recent FROM submissions"
    (row,) = await rows(engine, sql)
    assert row["recent"]
    with pytest.raises(DBAPIError, match="is locked"):
        await change(engine, "UPDATE submissions SET raw_text_deleted_at = '1970-01-01'")


async def test_the_database_sets_the_time_of_release(engine: AsyncEngine) -> None:
    """A release dated back would let the text be deleted at once."""
    await ready(engine)
    await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    await change(
        engine,
        "UPDATE submissions SET state = 'RELEASED', released_at = now() - interval '300 days'",
    )
    (row,) = await rows(
        engine, "SELECT released_at > now() - interval '1 minute' AS recent FROM submissions"
    )
    assert row["recent"]
    with pytest.raises(DBAPIError, match="is locked"):
        await change(engine, "UPDATE submissions SET released_at = now() - interval '300 days'")
