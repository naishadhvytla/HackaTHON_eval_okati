"""Database schema contract, checked offline (no Postgres needed): SRS section 9, DEC-36, DEC-38."""

from enum import StrEnum

import pytest
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Numeric,
    Table,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql.base import PGDialect
from sqlalchemy.schema import CreateTable

from app.db.models import Base
from app.domain.states import HackathonState, JobState, RubricState, SubmissionState
from app.verification.decide import D_THRESHOLD
from app.verification.gates import ValidationStatus
from app.verification.outcomes import FailureKind
from app.verification.scoring import FINAL_SCORE_METHOD

TABLES = Base.metadata.tables
EXPECTED = {
    # SRS section 9
    "users", "user_profiles", "user_roles", "hackathons", "teams", "team_members", "rubrics",
    "rubric_criteria", "submissions", "submission_files", "evaluation_jobs", "evaluations",
    "criterion_scores", "evidence_references", "verification_results", "manual_reviews",
    "corrections", "audit_logs",
    # DEC-36
    "evaluation_packages", "review_assignments", "spot_checks", "notification_outbox",
    "benchmark_runs", "config_changes",
    # DEC-119
    "benchmark_approvals",
    # DEC-127
    "judge_briefs",
}  # fmt: skip


def _uniques(table: Table) -> set[tuple[str, ...]]:
    found = {
        tuple(c.name for c in u.columns)
        for u in table.constraints
        if isinstance(u, UniqueConstraint)
    }
    found |= {tuple(c.name for c in i.columns) for i in table.indexes if i.unique}
    found |= {(c.name,) for c in table.columns if c.unique}
    return found


def _checks(table: str) -> str:
    return " ".join(
        str(c.sqltext) for c in TABLES[table].constraints if isinstance(c, CheckConstraint)
    )


def test_every_srs_entity_and_extra_table_exists() -> None:
    assert set(TABLES) == EXPECTED


@pytest.mark.parametrize(
    ("table", "columns"),
    [
        ("evaluation_jobs", ("idempotency_key",)),
        ("evaluation_jobs", ("submission_id",)),
        ("spot_checks", ("job_id",)),
        ("evaluations", ("job_id", "evaluator")),
        ("submissions", ("team_id",)),
        ("team_members", ("hackathon_id", "user_id")),
        ("rubrics", ("hackathon_id", "version")),
        ("rubric_criteria", ("rubric_id", "criterion_id")),
        ("manual_reviews", ("job_id",)),
        ("verification_results", ("job_id",)),
        ("audit_logs", ("row_hash",)),
        ("evaluation_packages", ("submission_id",)),
        ("criterion_scores", ("evaluation_id", "criterion_id")),
        ("evidence_references", ("criterion_score_id", "unit_id")),
        ("audit_logs", ("previous_hash",)),
        ("teams", ("join_code",)),
    ],
)
def test_unique_keys_enforce_the_rules(table: str, columns: tuple[str, ...]) -> None:
    # TC-08 (one job per key, one evaluation per evaluator), FR-04, FR-14 (finalize once).
    assert columns in _uniques(TABLES[table])


def test_every_foreign_key_is_indexed() -> None:
    for table in TABLES.values():
        leading = {next(iter(i.columns)).name for i in table.indexes}
        leading |= {
            next(iter(u.columns)).name for u in table.constraints if isinstance(u, UniqueConstraint)
        }
        leading |= {next(iter(table.primary_key.columns)).name}
        for fk in table.constraints:
            if isinstance(fk, ForeignKeyConstraint):
                first = next(iter(fk.columns)).name
                assert first in leading, f"{table.name}.{first} has no index"


@pytest.mark.parametrize(
    ("table", "column"),
    [
        ("criterion_scores", "score"),
        ("evaluations", "reported_total"),
        ("evaluations", "server_total"),
        ("verification_results", "sa"),
        ("verification_results", "sb"),
        ("verification_results", "d"),
        ("verification_results", "final_score"),
        ("manual_reviews", "final_score"),
        ("corrections", "new_score"),
        ("rubric_criteria", "max_marks"),
    ],
)
def test_scores_are_exact_numerics(table: str, column: str) -> None:
    col_type = TABLES[table].c[column].type
    assert isinstance(col_type, Numeric)
    assert col_type.asdecimal is True


def test_every_timestamp_is_timezone_aware() -> None:
    for table in TABLES.values():
        for column in table.columns:
            if isinstance(column.type, DateTime):
                assert column.type.timezone, f"{table.name}.{column.name}"


@pytest.mark.parametrize(
    ("table", "enum"),
    [
        ("evaluation_jobs", JobState),
        ("submissions", SubmissionState),
        ("rubrics", RubricState),
        ("hackathons", HackathonState),
    ],
)
def test_state_columns_only_accept_domain_states(table: str, enum: type[StrEnum]) -> None:
    text = _checks(table)
    for member in enum:
        assert f"'{member.value}'" in text


def test_evaluator_is_a_or_b_and_justification_has_30_characters() -> None:
    assert "'A'" in _checks("evaluations")
    assert "'B'" in _checks("evaluations")
    assert "30" in _checks("manual_reviews")


def test_ddl_compiles_for_postgresql() -> None:
    dialect = PGDialect()  # type: ignore[no-untyped-call]  # untyped in SQLAlchemy
    for table in Base.metadata.sorted_tables:
        assert "CREATE TABLE" in str(CreateTable(table).compile(dialect=dialect))


def test_every_identifier_fits_in_postgres() -> None:
    # Postgres silently cuts names at 63 bytes, which could make two constraints collide.
    for table in TABLES.values():
        names = [table.name, *(str(c.name) for c in table.constraints)]
        names += [str(i.name) for i in table.indexes]
        assert [n for n in names if len(n) > 63] == []


def test_the_threshold_in_the_schema_is_the_one_in_the_engine() -> None:
    assert f"d <= {D_THRESHOLD}" in _checks("verification_results")
    assert f"'{FINAL_SCORE_METHOD}'" in _checks("verification_results")


@pytest.mark.parametrize(
    ("column", "enum"), [("validation_status", ValidationStatus), ("failure_kind", FailureKind)]
)
def test_evaluation_columns_only_accept_engine_values(column: str, enum: type[StrEnum]) -> None:
    assert column in _checks("evaluations")
    for member in enum:
        assert f"'{member.value}'" in _checks("evaluations")
