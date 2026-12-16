"""What the database allows in each stage of a hackathon, a submission and a job (FR-02, FR-04).

The application checks these rules first. These tests attack the database directly, to prove that
a bug in the application cannot get past it. M7 and M10 refer to docs/plans/phase-3.review.md.
"""

import asyncio
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.domain.states import HACKATHON, JOB, SUBMISSION, JobState, StateMachine
from tests.support.builders import A82, B85, raw_output, sample_package
from tests.support.database import (
    DETAILS,
    Seed,
    open_evaluation,
    seed_package,
    seed_ready,
    submit,
)
from tests.support.worker import NOW, at, change, config, ready, rows, start
from worker.runner import process_next

pytestmark = pytest.mark.integration

type Moves = set[tuple[str, str]]


async def _draft(engine: AsyncEngine) -> Seed:
    async with engine.begin() as connection:
        return await seed_package(connection)


async def _submitted(engine: AsyncEngine) -> Seed:
    async with engine.begin() as connection:
        return await seed_ready(connection, sample_package())


async def _add_file(engine: AsyncEngine, seed: Seed) -> None:
    await change(
        engine,
        "INSERT INTO submission_files (submission_id, storage_path, original_name, kind, "
        "size_bytes, sha256) VALUES (:s, 'a/b', 'report.pdf', 'PDF', 9, :h)",
        s=seed.submission,
        h="0" * 64,
    )


# ---------------------------------------------------------------- M7: one state after another
def _all_moves(machine: StateMachine[Any]) -> Moves:
    return {(a.value, b.value) for a, targets in machine.transitions.items() for b in targets}


def _stored_job_moves() -> Moves:
    """The states between two stored ones exist only in the audit event (DEC-66)."""
    stored = {
        JobState.PENDING,
        JobState.AUTO_FINALIZED,
        JobState.SENT_FOR_REVIEW,
        JobState.FINALIZED,
    }
    moves: Moves = set()
    for first in stored:
        ahead = list(JOB.transitions.get(first, ()))
        while ahead:
            state = ahead.pop()
            if state in stored:
                moves.add((first.value, state.value))
            else:
                ahead += JOB.transitions[state]
    return moves


async def _can_move(engine: AsyncEngine, table: str, current: str, target: str) -> bool:
    """Force a row into ``current``, then try to move it. Everything is undone afterwards."""
    forced = "state = :s"
    if table == "submissions":
        forced += ", released_at = CASE WHEN :s = 'RELEASED' THEN now() END"
    async with engine.connect() as connection:
        await connection.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER USER"))
        await connection.execute(text(f"UPDATE {table} SET {forced}"), {"s": current})
        await connection.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER USER"))
        try:
            await connection.execute(text(f"UPDATE {table} SET state = :s"), {"s": target})
        except DBAPIError as exc:
            assert "cannot move" in str(exc)  # noqa: PT017 - refused by this rule, not another
            return False
        return True


@pytest.mark.parametrize(
    ("table", "machine", "expected"),
    [
        ("hackathons", HACKATHON, _all_moves(HACKATHON)),
        ("submissions", SUBMISSION, _all_moves(SUBMISSION)),
        ("evaluation_jobs", JOB, _stored_job_moves()),
    ],
)
async def test_m7_the_database_allows_exactly_the_moves_of_the_state_machine(
    engine: AsyncEngine, table: str, machine: StateMachine[Any], expected: Moves
) -> None:
    await ready(engine)  # a finished job has the outputs and the decision that a final state needs
    await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    states = [state.value for state in machine.states]
    allowed = {
        (current, target)
        for current in states
        for target in states
        if current != target and await _can_move(engine, table, current, target)
    }
    assert allowed == expected


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO hackathons (title, problem_statement, owner_id, state, starts_at, "
        "submission_deadline) SELECT 't', 'p', id, 'EVALUATION', now(), now() + interval '1 day' "
        "FROM users",
        "INSERT INTO rubrics (hackathon_id, version, state, fingerprint, approved_by) "
        "SELECT id, 'v9', 'APPROVED', 'f', owner_id FROM hackathons",
        "INSERT INTO submissions (hackathon_id, team_id, state, submitted_at, consent_at, title, "
        "abstract, alignment, technologies) SELECT hackathon_id, id, 'AUTO_FINALIZED', now(), "
        "now(), 't', 'a', 'a', 't' FROM teams",
        "INSERT INTO evaluation_jobs (submission_id, rubric_id, package_id, idempotency_key, "
        "state) SELECT submission_id, rubric_id, id, 'k', 'AUTO_FINALIZED' "
        "FROM evaluation_packages",
    ],
    ids=["hackathon", "rubric", "submission", "job"],
)
async def test_m7_a_row_starts_at_the_beginning(engine: AsyncEngine, sql: str) -> None:
    await _draft(engine)
    with pytest.raises(DBAPIError, match="must start as"):
        await change(engine, sql)


async def test_a_job_cannot_be_deleted_to_get_a_second_evaluation(engine: AsyncEngine) -> None:
    await start(engine, await _submitted(engine))
    with pytest.raises(DBAPIError, match="DELETE is not allowed"):
        await change(engine, "DELETE FROM evaluation_jobs")


# ---------------------------------------------------------------- FR-02: the hackathon's dates
async def test_the_deadline_is_after_the_start(engine: AsyncEngine) -> None:
    await _draft(engine)
    sql = (
        "UPDATE hackathons SET starts_at = now(), "
        "submission_deadline = now() + CAST(:gap AS text)::interval"
    )
    for gap in ("0 seconds", "-1 day"):
        with pytest.raises(DBAPIError, match="deadline_after_start"):
            await change(engine, sql, gap=gap)
    await change(engine, sql, gap="1 second")


@pytest.mark.parametrize("missing", ["starts_at", "submission_deadline"])
async def test_a_hackathon_needs_its_dates_before_it_is_published(
    engine: AsyncEngine, missing: str
) -> None:
    await _draft(engine)
    await change(
        engine,
        "UPDATE hackathons SET starts_at = now(), submission_deadline = now() + interval '1 day'",
    )
    with pytest.raises(DBAPIError, match="published_with_dates"):
        await change(engine, f"UPDATE hackathons SET state = 'PUBLISHED', {missing} = NULL")
    await change(engine, "UPDATE hackathons SET state = 'PUBLISHED'")


# ---------------------------------------------------------------- FR-04: the submission
SUBMIT = "UPDATE submissions SET state = 'SUBMITTED', submitted_at = now(), consent_at = now()"


@pytest.mark.parametrize("column", ["title", "abstract", "alignment", "technologies"])
async def test_a_submission_needs_its_details(engine: AsyncEngine, column: str) -> None:
    await _draft(engine)
    for value in ("NULL", "''", "E' \\t\\r\\n'"):
        with pytest.raises(DBAPIError, match="submitted_with_details"):
            await change(engine, f"{SUBMIT}, {column} = {value}")


async def test_details_cannot_be_skipped_by_calling_them_deleted(engine: AsyncEngine) -> None:
    await _draft(engine)
    deleted = (
        "raw_text_deleted_at = now(), abstract = NULL, alignment = NULL, technologies = NULL, "
        "github_url = NULL, demo_url = NULL"
    )
    for sql in (f"{SUBMIT}, {deleted}", f"UPDATE submissions SET {deleted}"):
        with pytest.raises(DBAPIError, match="is locked"):
            await change(engine, sql)


async def test_the_repository_and_the_demo_are_optional(engine: AsyncEngine) -> None:
    await _draft(engine)
    await change(engine, f"{SUBMIT}, github_url = NULL, demo_url = NULL")


@pytest.mark.parametrize("column", ["github_url", "demo_url"])
@pytest.mark.parametrize("url", ["http://example.test", "javascript:alert(1)", "https://"])
async def test_addresses_use_https(engine: AsyncEngine, column: str, url: str) -> None:
    await _draft(engine)
    with pytest.raises(DBAPIError, match=f"{column}_https"):
        await change(engine, f"UPDATE submissions SET {column} = :u", u=url)


@pytest.mark.parametrize("column", [*DETAILS, "submitted_at", "consent_at", "raw_text_deleted_at"])
async def test_a_submitted_project_is_locked(engine: AsyncEngine, column: str) -> None:
    await _submitted(engine)
    value = "now()" if column.endswith("_at") else "'https://example.test/other'"
    with pytest.raises(DBAPIError, match="is locked"):
        await change(engine, f"UPDATE submissions SET {column} = {value}")
    with pytest.raises(DBAPIError, match="is locked"):  # also while its state moves on
        await change(
            engine, f"UPDATE submissions SET state = 'UNDER_EVALUATION', {column} = {value}"
        )


async def test_only_a_draft_can_be_deleted(engine: AsyncEngine) -> None:
    await _submitted(engine)
    with pytest.raises(DBAPIError, match="is locked"):
        await change(engine, "DELETE FROM submissions")


async def test_a_draft_can_be_changed_and_deleted(engine: AsyncEngine) -> None:
    seed = await _draft(engine)
    await change(engine, "UPDATE submissions SET title = 'A better title'")
    team = "INSERT INTO teams (hackathon_id, name, join_code, created_by) VALUES (:h, 'n', 'j', :u)"
    await change(engine, team, h=seed.hackathon, u=seed.user)
    await change(
        engine,
        "INSERT INTO submissions (hackathon_id, team_id) "
        "SELECT hackathon_id, id FROM teams WHERE name = 'n'",
    )
    await change(engine, "DELETE FROM submissions WHERE title IS NULL")


async def test_files_can_change_only_while_the_submission_is_a_draft(engine: AsyncEngine) -> None:
    seed = await _draft(engine)
    await _add_file(engine, seed)
    await change(engine, "UPDATE submission_files SET original_name = 'final.pdf'")
    await change(engine, "DELETE FROM submission_files")
    await _add_file(engine, seed)
    await change(engine, SUBMIT)
    for attack in (
        "UPDATE submission_files SET sha256 = repeat('1', 64)",
        "UPDATE submission_files SET storage_path = NULL, original_name = NULL",
        "DELETE FROM submission_files",
    ):
        with pytest.raises(DBAPIError, match="is locked"):
            await change(engine, attack)
    with pytest.raises(DBAPIError, match="is locked"):
        await _add_file(engine, seed)


async def test_a_file_row_always_names_its_file(engine: AsyncEngine) -> None:
    await _add_file(engine, await _draft(engine))
    with pytest.raises(DBAPIError, match="has no file"):
        await change(
            engine, "UPDATE submission_files SET storage_path = NULL, original_name = NULL"
        )


async def test_a_file_cannot_slip_in_while_the_project_is_being_submitted(
    engine: AsyncEngine,
) -> None:
    seed = await _draft(engine)
    async with engine.connect() as connection:
        await connection.execute(text(SUBMIT))
        upload = asyncio.create_task(_add_file(engine, seed))
        await asyncio.sleep(0.3)
        assert not upload.done()  # it waits for the submission to finish
        await connection.commit()
    with pytest.raises(DBAPIError, match="is locked"):
        await upload


# ---------------------------------------------------------------- M10: deleting an account
async def _deletion_rules(connection: AsyncConnection) -> dict[str, set[str]]:
    found = await connection.execute(
        text(
            "SELECT confdeltype::text AS rule, conname FROM pg_constraint "
            "WHERE contype = 'f' AND connamespace = 'public'::regnamespace"
        )
    )
    rules: dict[str, set[str]] = {}
    for rule, name in found:
        rules.setdefault(rule, set()).add(name)
    return rules


async def test_m10_every_reference_says_what_deleting_does(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        rules = await _deletion_rules(connection)
    assert set(rules) == {"r", "c"}  # restrict and cascade, never the unstated default
    assert rules["c"] == {"fk_user_profiles_user_id_users", "fk_user_roles_user_id_users"}


async def test_m10_an_account_goes_with_its_profile_unless_it_has_a_history(
    engine: AsyncEngine,
) -> None:
    seed = await _draft(engine)
    await change(engine, "INSERT INTO users (id, email) VALUES (gen_random_uuid(), 'new@x.test')")
    for sql in (
        "INSERT INTO user_profiles (user_id, display_name) SELECT id, 'n' FROM users",
        "INSERT INTO user_roles (user_id, role) SELECT id, 'STUDENT' FROM users",
    ):
        await change(engine, f"{sql} WHERE email = 'new@x.test'")
    before = await rows(engine, "SELECT user_id FROM user_profiles")
    await change(engine, "DELETE FROM users WHERE email = 'new@x.test'")
    assert len(await rows(engine, "SELECT user_id FROM user_profiles")) == len(before) - 1
    assert await rows(engine, "SELECT user_id FROM user_roles") == []
    with pytest.raises(DBAPIError, match="violates"):
        await change(engine, "DELETE FROM users WHERE id = :u", u=seed.user)


async def test_a_team_stays_the_same_once_its_project_is_submitted(engine: AsyncEngine) -> None:
    """Their names were removed from the evidence, and the score is theirs (SEC-13)."""
    seed = await _draft(engine)
    await change(engine, "INSERT INTO users (id, email) VALUES (:u, 'new@x.test')", u=seed.package)
    join = "INSERT INTO team_members (team_id, hackathon_id, user_id) VALUES (:t, :h, :u)"
    leave = "DELETE FROM team_members WHERE user_id = :u"
    new = {"t": seed.team, "h": seed.hackathon, "u": seed.package}
    await change(engine, join, **new)
    await change(engine, leave, u=seed.package)
    async with engine.begin() as connection:
        await submit(connection, seed)
    (member,) = await rows(engine, "SELECT user_id FROM team_members")
    with pytest.raises(DBAPIError, match="has submitted its project"):
        await change(engine, join, **new)
    with pytest.raises(DBAPIError, match="has submitted its project"):
        await change(engine, leave, u=member["user_id"])


@pytest.mark.parametrize(
    "change_", ["problem_statement = 'x'", "min_team_size = 2", "max_team_size = 9"]
)
async def test_the_task_stays_the_same_once_submissions_are_closed(
    engine: AsyncEngine, change_: str
) -> None:
    """Otherwise two teams could be scored on different tasks."""
    seed = await _draft(engine)
    async with engine.begin() as connection:
        await open_evaluation(connection, seed)
    with pytest.raises(DBAPIError, match="the task of hackathon"):
        await change(engine, f"UPDATE hackathons SET {change_}")
    await change(engine, "UPDATE hackathons SET budget_cap = 5, updated_at = now()")
