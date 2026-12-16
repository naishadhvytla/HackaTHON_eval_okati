"""Rules the database enforces on its own, attacked directly (Phase 3 database review).

The application checks all of this too. These tests prove that a bug, a second writer or a leaked
key cannot get past the database. Finding IDs (C1, H1, ...) refer to docs/plans/phase-3.review.md.
"""

import asyncio
import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from alembic.config import Config
from sqlalchemy import URL, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from alembic import command
from app.audit.chain import GENESIS_HASH, next_hash
from app.audit.store import append_audit
from app.db.jobs import claim_next_job, create_job
from app.db.models import APP_ROLE, APPEND_ONLY, Base
from tests.support.builders import sample_package, sample_rubric
from tests.support.database import Seed, approve_rubric, seed_package
from tests.support.worker import NOW

pytestmark = pytest.mark.integration
LONG = "A synthetic justification that is long enough."


async def _run(engine: AsyncEngine, sql: str, **params: object) -> None:
    async with engine.begin() as connection:
        await connection.execute(text(sql), params)


async def _run_as(engine: AsyncEngine, setting: str, sql: str) -> None:
    async with engine.begin() as connection:
        await connection.execute(text(setting))
        await connection.execute(text(sql))


async def _seed(engine: AsyncEngine, **package: Any) -> Seed:
    async with engine.begin() as connection:
        return await seed_package(connection, sample_package(**package))


async def _job(engine: AsyncEngine, seed: Seed, key: str = "job:k1") -> uuid.UUID:
    async with engine.begin() as connection:
        return await _create_job(connection, seed, key)


async def _create_job(connection: AsyncConnection, seed: Seed, key: str) -> uuid.UUID:
    """A job needs an approved rubric, so this approves the seeded one."""
    await approve_rubric(connection, seed, sample_rubric())
    job, _ = await create_job(
        connection, submission_id=seed.submission, rubric_id=seed.rubric, idempotency_key=key
    )
    return job


async def _audit(connection: AsyncConnection) -> None:
    await append_audit(
        connection,
        occurred_at=NOW,
        actor_id=None,
        actor_role="system",
        action="test.event",
        entity_type="job",
        entity_id="job-1",
        details={},
    )


# ---------------------------------------------------------------- migration and models agree
_SNAPSHOT = (
    "SELECT table_name, column_name, data_type, numeric_precision, numeric_scale, is_nullable, "
    "column_default FROM information_schema.columns WHERE table_schema = 'public'",
    "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint "
    "WHERE connamespace = 'public'::regnamespace",
    "SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'",
)


async def _snapshot(engine: AsyncEngine) -> list[set[tuple[Any, ...]]]:
    async with engine.connect() as connection:
        return [
            {tuple(row) for row in await connection.execute(text(q)) if row[0] != "alembic_version"}
            for q in _SNAPSHOT
        ]


async def test_the_migration_builds_exactly_the_schema_in_the_models(engine: AsyncEngine) -> None:
    migrated = await _snapshot(engine)
    await _run(engine, "DROP SCHEMA public CASCADE")
    await _run(engine, "CREATE SCHEMA public")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    assert migrated == await _snapshot(engine)


def test_downgrade_leaves_nothing_behind(test_database: URL, alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "base")

    async def leftovers() -> tuple[set[str], int | None]:
        database = create_async_engine(test_database)
        try:
            async with database.connect() as connection:
                tables = await connection.scalars(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                )
                functions = await connection.scalar(
                    text("SELECT count(*) FROM pg_proc WHERE pronamespace = 'public'::regnamespace")
                )
                return set(tables), functions
        finally:
            await database.dispose()

    assert asyncio.run(leftovers()) == ({"alembic_version"}, 0)


# ---------------------------------------------------------------- C1: Supabase's public API roles
@pytest.fixture
def supabase_like(test_database: URL, alembic_config: Config) -> Iterator[URL]:
    """Reproduce Supabase's defaults, where its API roles get ALL on every new public table."""

    async def run(*statements: str) -> None:
        database = create_async_engine(test_database)
        try:
            async with database.begin() as connection:
                for statement in statements:
                    await connection.execute(text(statement))
        finally:
            await database.dispose()

    asyncio.run(
        run(
            "CREATE ROLE anon NOLOGIN",
            "CREATE ROLE authenticated NOLOGIN",
            "CREATE ROLE service_role NOLOGIN BYPASSRLS",
            "GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES "
            "TO anon, authenticated, service_role",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON FUNCTIONS "
            "TO anon, authenticated, service_role",
        )
    )
    try:
        command.upgrade(alembic_config, "head")
        yield test_database
    finally:
        asyncio.run(
            run(
                "DROP OWNED BY anon, authenticated, service_role",
                "DROP ROLE anon",
                "DROP ROLE authenticated",
                "DROP ROLE service_role",
            )
        )


async def test_c1_the_public_api_roles_can_do_nothing(supabase_like: URL) -> None:
    engine = create_async_engine(supabase_like)
    try:
        for role in ("anon", "authenticated", "service_role"):
            with pytest.raises(DBAPIError, match="permission denied"):
                await _run_as(
                    engine,
                    f"SET LOCAL ROLE {role}",
                    "INSERT INTO user_roles (user_id, role) "
                    "VALUES (gen_random_uuid(), 'ADMINISTRATOR')",
                )
        async with engine.connect() as connection:
            reachable = await connection.scalars(
                text(
                    "SELECT r || ':' || tablename FROM pg_tables, "
                    "unnest(ARRAY['anon', 'authenticated', 'service_role']) r WHERE schemaname = 'public' AND "
                    "has_table_privilege(r, 'public.' || tablename, "
                    "'SELECT, INSERT, UPDATE, DELETE, TRUNCATE')"
                )
            )
            assert list(reachable) == []
    finally:
        await engine.dispose()


async def test_c1_the_public_api_roles_cannot_call_a_function(supabase_like: URL) -> None:
    """Supabase offers every function in this schema over its API."""
    engine = create_async_engine(supabase_like)
    try:
        async with engine.connect() as connection:
            callable_by = await connection.scalars(
                text(
                    "SELECT r || ':' || proname FROM pg_proc, "
                    "unnest(ARRAY['anon', 'authenticated', 'service_role']) r "
                    "WHERE pronamespace = 'public'::regnamespace "
                    "AND has_function_privilege(r, oid, 'EXECUTE')"
                )
            )
            assert list(callable_by) == []
    finally:
        await engine.dispose()


async def test_c1_a_table_added_later_starts_closed(supabase_like: URL) -> None:
    engine = create_async_engine(supabase_like)
    try:
        await _run(engine, "CREATE TABLE added_later (id int)")
        with pytest.raises(DBAPIError, match="permission denied"):
            await _run_as(engine, "SET LOCAL ROLE anon", "SELECT * FROM added_later")
    finally:
        await engine.dispose()


async def test_c1_row_level_security_is_on_for_every_table(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        open_tables = await connection.scalars(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND NOT rowsecurity")
        )
        assert list(open_tables) == []


# ---------------------------------------------------------------- H1: who can change history
@pytest.mark.parametrize("table", APPEND_ONLY)
async def test_h1_the_app_role_cannot_rewrite_history(engine: AsyncEngine, table: str) -> None:
    for statement in (f"DELETE FROM {table}", f"TRUNCATE {table} CASCADE"):
        with pytest.raises(DBAPIError, match="permission denied"):
            await _run_as(engine, f"SET LOCAL ROLE {APP_ROLE}", statement)


async def test_h1_the_app_role_can_do_its_own_work(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
        seed = await seed_package(connection)
        job = await _create_job(connection, seed, "job:k1")
        claimed = await claim_next_job(
            connection, worker_id="w1", now=NOW, lease=timedelta(minutes=5)
        )
        assert claimed is not None
        assert claimed.id == job
        await _audit(connection)


async def test_h1_triggers_also_fire_in_replica_mode(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await _audit(connection)
    with pytest.raises(DBAPIError, match="append-only"):
        await _run_as(
            engine,
            "SET LOCAL session_replication_role = replica",
            "UPDATE audit_logs SET event_json = 'x'",
        )


# ---------------------------------------------------------------- H2, H3: approved rubrics
async def _criterion(
    engine: AsyncEngine,
    rubric: uuid.UUID,
    name: str = "C1",
    *,
    marks: str = "100",
    position: int = 1,
) -> None:
    await _run(
        engine,
        "INSERT INTO rubric_criteria (rubric_id, criterion_id, name, max_marks, position) "
        "VALUES (:r, :n, :n, CAST(:m AS numeric), :p)",
        r=rubric,
        n=name,
        m=marks,
        p=position,
    )


APPROVE = "UPDATE rubrics SET state = 'APPROVED', fingerprint = 'f', approved_by = :u WHERE id = :r"


async def test_h2_a_criterion_cannot_be_moved_out_of_an_approved_rubric(
    engine: AsyncEngine,
) -> None:
    seed = await _seed(engine)
    draft = uuid.uuid4()
    await _criterion(engine, seed.rubric)
    await _run(engine, APPROVE, u=seed.user, r=seed.rubric)
    await _run(
        engine,
        "INSERT INTO rubrics (id, hackathon_id, version) VALUES (:d, :h, 'v2')",
        d=draft,
        h=seed.hackathon,
    )
    with pytest.raises(DBAPIError, match="APPROVED rubric cannot be changed"):
        await _run(engine, "UPDATE rubric_criteria SET rubric_id = :d", d=draft)


async def test_h2_a_criterion_cannot_slip_in_while_the_rubric_is_being_approved(
    engine: AsyncEngine,
) -> None:
    seed = await _seed(engine)
    await _criterion(engine, seed.rubric)
    async with engine.begin() as approving:
        await approving.execute(text(APPROVE), {"u": seed.user, "r": seed.rubric})
        insert = asyncio.create_task(_criterion(engine, seed.rubric, "C2", position=2))
        done, _ = await asyncio.wait({insert}, timeout=0.5)
        assert not done, "the insert must wait for the approval to finish"
    with pytest.raises(DBAPIError, match="APPROVED rubric cannot be changed"):
        await insert


@pytest.mark.parametrize("marks", [None, "99.99", "100"])
async def test_a_rubric_is_approved_only_if_it_totals_exactly_100(
    engine: AsyncEngine, marks: str | None
) -> None:
    seed = await _seed(engine)
    if marks is not None:
        await _criterion(engine, seed.rubric, marks=marks)
    if marks == "100":
        await _run(engine, APPROVE, u=seed.user, r=seed.rubric)
        return
    with pytest.raises(DBAPIError, match="not exactly 100"):
        await _run(engine, APPROVE, u=seed.user, r=seed.rubric)


@pytest.mark.parametrize("table", ["rubrics", "rubric_criteria"])
async def test_h2_rubrics_cannot_be_truncated(engine: AsyncEngine, table: str) -> None:
    with pytest.raises(DBAPIError, match="TRUNCATE is not allowed"):
        await _run(engine, f"TRUNCATE {table} CASCADE")


@pytest.mark.parametrize(
    "change",
    ["state = 'SUPERSEDED', created_at = now() - interval '1 day'", "version = 'v9'"],
)
async def test_h3_an_approved_rubric_can_only_be_superseded(
    engine: AsyncEngine, change: str
) -> None:
    seed = await _seed(engine)
    await _criterion(engine, seed.rubric)
    await _run(engine, APPROVE, u=seed.user, r=seed.rubric)
    with pytest.raises(DBAPIError, match="cannot be changed"):
        await _run(engine, f"UPDATE rubrics SET {change}")
    await _run(engine, "UPDATE rubrics SET state = 'SUPERSEDED'")
    with pytest.raises(DBAPIError, match="cannot be changed"):
        await _run(engine, "UPDATE rubrics SET state = 'APPROVED'")


async def test_h3_a_draft_rubric_cannot_skip_approval(engine: AsyncEngine) -> None:
    seed = await _seed(engine)
    with pytest.raises(DBAPIError, match="cannot be changed"):
        await _run(
            engine,
            "UPDATE rubrics SET state = 'SUPERSEDED', fingerprint = 'f', approved_by = :u",
            u=seed.user,
        )


# ---------------------------------------------------------------- H4: the audit chain
@pytest.mark.parametrize(
    ("sequence", "previous", "row_hash"),
    [
        (3, "head", "right"),  # a gap
        (2, "genesis", "right"),  # a fork from the start of the chain
        (2, "head", "wrong"),  # a row whose hash does not match its content
    ],
)
async def test_h4_the_database_refuses_a_row_that_breaks_the_chain(
    engine: AsyncEngine, sequence: int, previous: str, row_hash: str
) -> None:
    async with engine.begin() as connection:
        await _audit(connection)
        head = await connection.scalar(text("SELECT row_hash FROM audit_logs"))
    before = head if previous == "head" else GENESIS_HASH
    with pytest.raises(DBAPIError, match="audit chain"):
        await _run(
            engine,
            "INSERT INTO audit_logs (sequence, event_json, previous_hash, row_hash) "
            "VALUES (:s, '{}', :p, :h)",
            s=sequence,
            p=before,
            h=next_hash(before, "{}") if row_hash == "right" else "0" * 64,
        )


async def test_h4_the_first_row_must_start_from_the_genesis_hash(engine: AsyncEngine) -> None:
    with pytest.raises(DBAPIError, match="audit chain"):
        await _run(
            engine,
            "INSERT INTO audit_logs (sequence, event_json, previous_hash, row_hash) "
            "VALUES (1, '{}', :p, :h)",
            p="f" * 64,
            h=next_hash("f" * 64, "{}"),
        )


async def test_h4_concurrent_appends_stay_one_chain(engine: AsyncEngine) -> None:
    async def append() -> None:
        async with engine.begin() as connection:
            await _audit(connection)

    await asyncio.gather(*(append() for _ in range(8)))
    async with engine.connect() as connection:
        sequences = await connection.scalars(
            text("SELECT sequence FROM audit_logs ORDER BY sequence")
        )
        assert list(sequences) == list(range(1, 9))


# ---------------------------------------------------------------- H5, H6, M1 to M3, M8: row shapes
EVALUATION = (
    "INSERT INTO evaluations (id, job_id, evaluator, model_requested, provider, prompt_version, "
    "schema_version, outcome, validation_status, failure_kind, raw_output, reported_total, "
    "server_total) VALUES (:id, :j, 'A', 'm', 'p', 'v', 'v', :outcome, :status, :kind, "
    "CAST(:raw AS json), CAST(:reported AS numeric), CAST(:server AS numeric))"
)
VALID: dict[str, object] = {
    "outcome": "COMPLETED",
    "status": "VALID",
    "kind": None,
    "raw": '"{}"',
    "reported": "80",
    "server": "80",
}
VERIFICATION = (
    "INSERT INTO verification_results (job_id, decision, reasons, sa, sb, d, gap_limit, "
    "final_score, method) VALUES (:j, :decision, '[]', CAST(:sa AS numeric), "
    "CAST(:sb AS numeric), CAST(:d AS numeric), 0.4, CAST(:final AS numeric), :method)"
)
AUTO: dict[str, object] = {
    "decision": "AUTO_FINALIZED",
    "sa": "80",
    "sb": "85",
    "d": "5.00",
    "final": "82.5",
    "method": "MEAN_OF_TWO",
}


async def test_h5_a_criterion_or_evidence_reference_is_stored_once(engine: AsyncEngine) -> None:
    job = await _job(engine, await _seed(engine))
    evaluation, score = uuid.uuid4(), uuid.uuid4()
    await _run(engine, EVALUATION, **VALID, id=evaluation, j=job)
    criterion = (
        "INSERT INTO criterion_scores (id, evaluation_id, criterion_id, score, justification, "
        "feedback) VALUES (:id, :e, 'C1', 5, 'j', 'f')"
    )
    evidence = "INSERT INTO evidence_references (criterion_score_id, unit_id) VALUES (:s, 'u1')"
    await _run(engine, criterion, id=score, e=evaluation)
    await _run(engine, evidence, s=score)
    with pytest.raises(DBAPIError, match="uq_criterion_scores"):
        await _run(engine, criterion, id=uuid.uuid4(), e=evaluation)
    with pytest.raises(DBAPIError, match="uq_evidence_references"):
        await _run(engine, evidence, s=score)


async def test_h6_a_lease_always_has_an_owner(engine: AsyncEngine) -> None:
    await _job(engine, await _seed(engine))
    with pytest.raises(DBAPIError, match="lease_has_owner"):
        await _run(engine, "UPDATE evaluation_jobs SET locked_until = now()")


async def test_m1_a_submission_must_belong_to_its_teams_hackathon(engine: AsyncEngine) -> None:
    seed = await _seed(engine)
    other = await _seed(engine, problem_statement="another problem")
    with pytest.raises(DBAPIError, match="fk_submissions_team_id"):
        await _run(
            engine,
            "UPDATE submissions SET hackathon_id = :h WHERE id = :s",
            h=other.hackathon,
            s=seed.submission,
        )


async def test_m1_a_job_must_use_its_own_submissions_package(engine: AsyncEngine) -> None:
    seed = await _seed(engine)
    other = await _seed(engine, problem_statement="another problem")
    await _job(engine, seed)
    with pytest.raises(DBAPIError, match="fk_evaluation_jobs_package"):
        await _run(engine, "UPDATE evaluation_jobs SET package_id = :p", p=other.package)


async def test_m2_two_teams_with_identical_content_can_both_be_evaluated(
    engine: AsyncEngine,
) -> None:
    # A package has no team identity (SEC-13), so identical work gives an identical hash.
    first, second = await _seed(engine), await _seed(engine)
    assert await _job(engine, first, "job:1") != await _job(engine, second, "job:2")


async def test_m2_a_package_is_never_stored_without_its_text(engine: AsyncEngine) -> None:
    await _seed(engine)
    with pytest.raises(DBAPIError, match="has no package"):
        await _run(
            engine,
            "INSERT INTO evaluation_packages (submission_id, rubric_id, package_hash, "
            "prompt_version) SELECT submission_id, rubric_id, 'sha256:x', 'p' "
            "FROM evaluation_packages",
        )


async def test_m2_the_stored_package_must_match_its_hash(engine: AsyncEngine) -> None:
    seed = await _seed(engine)
    with pytest.raises(DBAPIError, match="hash_matches_package"):
        await _run(
            engine,
            "INSERT INTO evaluation_packages (submission_id, rubric_id, package_hash, "
            "prompt_version, package_json) VALUES (:s, :r, 'sha256:0', 'v', '{}')",
            s=seed.submission,
            r=seed.rubric,
        )


@pytest.mark.parametrize("score", ["NaN", "Infinity", "-1"])
async def test_m3_a_criterion_score_is_a_real_number(engine: AsyncEngine, score: str) -> None:
    job = await _job(engine, await _seed(engine))
    evaluation = uuid.uuid4()
    await _run(engine, EVALUATION, **VALID, id=evaluation, j=job)
    with pytest.raises(DBAPIError, match="score_range"):
        await _run(
            engine,
            "INSERT INTO criterion_scores (evaluation_id, criterion_id, score, justification, "
            "feedback) VALUES (:e, 'C1', CAST(:score AS numeric), 'j', 'f')",
            e=evaluation,
            score=score,
        )


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ({"server": "NaN"}, "total_range"),
        ({"reported": "100.02"}, "total_range"),
        ({"server": "100.01"}, "total_range"),
        ({"server": None}, "totals_only_when_valid"),
        ({"status": "INVALID"}, "totals_only_when_valid"),
        ({"raw": None}, "outcome_shape"),
        ({"kind": "TIMEOUT"}, "outcome_shape"),
        ({"outcome": "FAILED"}, "outcome_shape"),
        ({"status": "MAYBE", "reported": None, "server": None}, "validation_status_valid"),
    ],
)
async def test_m8_an_evaluation_row_must_make_sense(
    engine: AsyncEngine, change: dict[str, object], constraint: str
) -> None:
    job = await _job(engine, await _seed(engine))
    with pytest.raises(DBAPIError, match=constraint):
        await _run(engine, EVALUATION, **(VALID | change), id=uuid.uuid4(), j=job)


@pytest.mark.parametrize(
    "row",
    [
        VALID,
        VALID | {"status": "INVALID", "reported": None, "server": None},
        {
            "outcome": "FAILED",
            "status": None,
            "kind": "TIMEOUT",
            "raw": None,
            "reported": None,
            "server": None,
        },
        {
            "outcome": "MISSING",
            "status": None,
            "kind": None,
            "raw": None,
            "reported": None,
            "server": None,
        },
    ],
)
async def test_m8_every_real_outcome_can_be_recorded(
    engine: AsyncEngine, row: dict[str, object]
) -> None:
    job = await _job(engine, await _seed(engine))
    await _run(engine, EVALUATION, **row, id=uuid.uuid4(), j=job)


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ({"sa": "79.99", "d": "5.01"}, "auto_within_threshold"),  # BR-05: 5.01 is never automatic
        ({"d": None}, "auto_within_threshold"),
        ({"method": "MANUAL_REVIEW"}, "auto_within_threshold"),
        ({"d": "4"}, "d_is_the_difference"),
        (
            {"decision": "MANUAL_REVIEW", "final": None, "method": None, "sa": "NaN", "d": "NaN"},
            "score_range",
        ),
        ({"final": "100.1"}, "final_score_range"),
        ({"final": "82.55"}, "final_score_one_decimal"),
        ({"final": None}, "score_only_when_auto"),
    ],
)
async def test_m3_an_impossible_decision_is_refused(
    engine: AsyncEngine, change: dict[str, object], constraint: str
) -> None:
    job = await _job(engine, await _seed(engine))
    with pytest.raises(DBAPIError, match=constraint):
        await _run(engine, VERIFICATION, **(AUTO | change), j=job)


async def test_m3_a_difference_of_exactly_five_can_be_auto_finalized(engine: AsyncEngine) -> None:
    job = await _job(engine, await _seed(engine))
    await _run(engine, VERIFICATION, **AUTO, j=job)
    async with engine.connect() as connection:
        stored = await connection.scalar(text("SELECT final_score FROM verification_results"))
    assert str(stored) == "82.5"


async def test_m5_an_email_address_is_unique_whatever_its_case(engine: AsyncEngine) -> None:
    sql = "INSERT INTO users (id, email) VALUES (gen_random_uuid(), :e)"
    await _run(engine, sql, e="judge@example.test")
    with pytest.raises(DBAPIError, match="uq_users_email_lower"):
        await _run(engine, sql, e="Judge@Example.test")


async def test_m8_padding_does_not_count_towards_a_justification(engine: AsyncEngine) -> None:
    seed = await _seed(engine)
    job = await _job(engine, seed)
    sql = (
        "INSERT INTO manual_reviews (job_id, judge_id, final_score, justification) "
        "VALUES (:j, :u, 80, :t)"
    )
    await _run(engine, "UPDATE evaluation_jobs SET state = 'SENT_FOR_REVIEW'")
    with pytest.raises(DBAPIError, match="justification_min_length"):
        await _run(engine, sql, j=job, u=seed.user, t="ok" + " \t\n" * 20)
    await _run(engine, sql, j=job, u=seed.user, t=LONG)


async def test_m8_a_submission_needs_consent_before_it_leaves_draft(engine: AsyncEngine) -> None:
    await _seed(engine)
    with pytest.raises(DBAPIError, match="submitted_with_consent"):
        await _run(engine, "UPDATE submissions SET state = 'SUBMITTED', submitted_at = now()")
    await _run(
        engine,
        "UPDATE submissions SET state = 'SUBMITTED', submitted_at = now(), consent_at = now()",
    )
