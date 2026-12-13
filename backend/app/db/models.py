"""The database schema: SRS section 9 entities plus the DEC-36 tables (SQLAlchemy 2 Core).

Design rules:
- Scores and money are exact ``NUMERIC`` (ADR-0004).
- Timestamps are timezone-aware.
- State columns are checked against the domain state machines.
- Every foreign key is indexed.
- The unique keys enforce idempotency (TC-08) and "finalize once" (FR-14).
- Immutability triggers on evaluations, verification, reviews, corrections and the audit log
  are created in migration 0001 (FR-15, FR-18).
"""

from enum import StrEnum
from typing import Final

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    Numeric,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase

from app.domain.states import HackathonState, JobState, RubricState, SubmissionState

NAMING: Final = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
ROLES: Final = ("STUDENT", "ORGANIZER", "JUDGE", "ADMINISTRATOR")
MAX_FILE_BYTES: Final = 10 * 1024 * 1024
MIN_JUSTIFICATION_CHARS: Final = 30


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


def _pk() -> Column[object]:
    return Column("id", Uuid, primary_key=True, server_default=text("gen_random_uuid()"))


def _fk(name: str, target: str, *, nullable: bool = False) -> Column[object]:
    return Column(name, Uuid, ForeignKey(target), nullable=nullable, index=True)


def _ts(name: str, *, nullable: bool = False, now: bool = True) -> Column[object]:
    return Column(
        name, DateTime(timezone=True), nullable=nullable, server_default=func.now() if now else None
    )


def _in(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    quoted = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({quoted})", name=name)


def _state(enum: type[StrEnum]) -> CheckConstraint:
    return _in("state", tuple(m.value for m in enum), "state_valid")


def _min_text(column: str) -> CheckConstraint:
    return CheckConstraint(
        f"char_length({column}) >= {MIN_JUSTIFICATION_CHARS}", name=f"{column}_min_length"
    )


m = Base.metadata

users = Table(
    "users",
    m,
    Column("id", Uuid, primary_key=True),  # the Supabase Auth user id
    Column("email", Text, nullable=False, unique=True),
    _ts("created_at"),
)
user_profiles = Table(
    "user_profiles",
    m,
    Column("user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("display_name", Text, nullable=False),
    Column("college", Text),
    _ts("updated_at"),
)
user_roles = Table(
    "user_roles",
    m,
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("role", Text, nullable=False),
    _fk("granted_by", "users.id", nullable=True),
    _ts("granted_at"),
    PrimaryKeyConstraint("user_id", "role"),
    _in("role", ROLES, "role_valid"),
)
hackathons = Table(
    "hackathons",
    m,
    _pk(),
    Column("title", Text, nullable=False),
    Column("description", Text, nullable=False, server_default=""),
    Column("problem_statement", Text, nullable=False),
    _fk("owner_id", "users.id"),
    Column("state", Text, nullable=False, server_default=HackathonState.DRAFT.value),
    _ts("submission_deadline", nullable=True, now=False),
    Column("min_team_size", Integer, nullable=False, server_default="1"),
    Column("max_team_size", Integer, nullable=False, server_default="4"),
    Column("budget_cap", Numeric(14, 6)),
    _ts("created_at"),
    _ts("updated_at"),
    _state(HackathonState),
    CheckConstraint("min_team_size >= 1 AND max_team_size >= min_team_size", name="team_size"),
)
teams = Table(
    "teams",
    m,
    _pk(),
    _fk("hackathon_id", "hackathons.id"),
    Column("name", Text, nullable=False),
    Column("join_code", Text, nullable=False, unique=True),
    _fk("created_by", "users.id"),
    _ts("created_at"),
    UniqueConstraint("hackathon_id", "name"),
    UniqueConstraint("id", "hackathon_id"),
)
team_members = Table(
    "team_members",
    m,
    Column("team_id", Uuid, nullable=False),
    Column("hackathon_id", Uuid, nullable=False),
    _fk("user_id", "users.id"),
    _ts("joined_at"),
    PrimaryKeyConstraint("team_id", "user_id"),
    UniqueConstraint("hackathon_id", "user_id"),  # one team per student per hackathon (FR-04)
    ForeignKeyConstraint(["team_id", "hackathon_id"], ["teams.id", "teams.hackathon_id"]),
)
rubrics = Table(
    "rubrics",
    m,
    _pk(),
    _fk("hackathon_id", "hackathons.id"),
    Column("version", Text, nullable=False),
    Column("state", Text, nullable=False, server_default=RubricState.DRAFT.value),
    Column("fingerprint", Text),
    _fk("approved_by", "users.id", nullable=True),
    _ts("approved_at", nullable=True, now=False),
    _ts("created_at"),
    UniqueConstraint("hackathon_id", "version"),
    _state(RubricState),
    CheckConstraint(
        "state = 'DRAFT' OR (fingerprint IS NOT NULL AND approved_by IS NOT NULL)",
        name="approved_has_fingerprint",
    ),
)
rubric_criteria = Table(
    "rubric_criteria",
    m,
    _pk(),
    _fk("rubric_id", "rubrics.id"),
    Column("criterion_id", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=False, server_default=""),
    Column("max_marks", Numeric(asdecimal=True), nullable=False),
    Column("bands", JSONB, nullable=False, server_default="[]"),
    Column("position", Integer, nullable=False),
    UniqueConstraint("rubric_id", "criterion_id"),
    UniqueConstraint("rubric_id", "position"),
    CheckConstraint("max_marks > 0", name="max_marks_positive"),
)
submissions = Table(
    "submissions",
    m,
    _pk(),
    _fk("hackathon_id", "hackathons.id"),
    Column("team_id", Uuid, ForeignKey("teams.id"), nullable=False, unique=True),
    Column("state", Text, nullable=False, server_default=SubmissionState.DRAFT.value),
    Column("github_url", Text),
    _ts("consent_at", nullable=True, now=False),
    _ts("submitted_at", nullable=True, now=False),
    _ts("created_at"),
    _ts("updated_at"),
    _state(SubmissionState),
)
submission_files = Table(
    "submission_files",
    m,
    _pk(),
    _fk("submission_id", "submissions.id"),
    Column("storage_path", Text, nullable=False),
    Column("original_name", Text, nullable=False),
    Column("content_type", Text, nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("sha256", Text, nullable=False),
    _ts("uploaded_at"),
    CheckConstraint(f"size_bytes > 0 AND size_bytes <= {MAX_FILE_BYTES}", name="size_limit"),
)
evaluation_packages = Table(
    "evaluation_packages",
    m,
    _pk(),
    _fk("submission_id", "submissions.id"),
    _fk("rubric_id", "rubrics.id"),
    Column("package_hash", Text, nullable=False, unique=True),
    Column("prompt_version", Text, nullable=False),
    Column("package_json", JSONB, nullable=False),
    _ts("created_at"),
)
evaluation_jobs = Table(
    "evaluation_jobs",
    m,
    _pk(),
    _fk("submission_id", "submissions.id"),
    _fk("package_id", "evaluation_packages.id"),
    Column("idempotency_key", Text, nullable=False, unique=True),
    Column("state", Text, nullable=False, server_default=JobState.PENDING.value),
    Column("recoveries", Integer, nullable=False, server_default="0"),
    _ts("locked_until", nullable=True, now=False),
    Column("locked_by", Text),
    _ts("created_at"),
    _ts("updated_at"),
    _state(JobState),
    Index(None, "state", "locked_until"),
)
evaluations = Table(
    "evaluations",
    m,
    _pk(),
    _fk("job_id", "evaluation_jobs.id"),
    Column("evaluator", Text, nullable=False),
    Column("model_requested", Text, nullable=False),
    Column("model_reported", Text),
    Column("provider", Text, nullable=False),
    Column("prompt_version", Text, nullable=False),
    Column("schema_version", Text, nullable=False),
    Column("outcome", Text, nullable=False),
    Column("validation_status", Text),
    Column("failure_kind", Text),
    Column("raw_output", Text),
    Column("attempts", JSONB, nullable=False, server_default="[]"),
    Column("reported_total", Numeric(asdecimal=True)),
    Column("server_total", Numeric(asdecimal=True)),
    Column("suspected_injection", Boolean, nullable=False, server_default="false"),
    _ts("created_at"),
    UniqueConstraint("job_id", "evaluator"),
    _in("evaluator", ("A", "B"), "evaluator_valid"),
    _in("outcome", ("COMPLETED", "FAILED", "MISSING"), "outcome_valid"),
)
criterion_scores = Table(
    "criterion_scores",
    m,
    _pk(),
    _fk("evaluation_id", "evaluations.id"),
    Column("criterion_id", Text, nullable=False),
    Column("score", Numeric(asdecimal=True), nullable=False),
    Column("insufficient_evidence", Boolean, nullable=False, server_default="false"),
    Column("insufficient_evidence_reason", Text),
    Column("justification", Text, nullable=False),
    Column("feedback", Text, nullable=False),
)
evidence_references = Table(
    "evidence_references",
    m,
    _pk(),
    _fk("criterion_score_id", "criterion_scores.id"),
    Column("unit_id", Text, nullable=False),
)
verification_results = Table(
    "verification_results",
    m,
    _pk(),
    Column("job_id", Uuid, ForeignKey("evaluation_jobs.id"), nullable=False, unique=True),
    Column("decision", Text, nullable=False),
    Column("reasons", JSONB, nullable=False),
    Column("sa", Numeric(asdecimal=True)),
    Column("sb", Numeric(asdecimal=True)),
    Column("d", Numeric(asdecimal=True)),
    Column("gap_limit", Numeric(asdecimal=True), nullable=False),
    Column("final_score", Numeric(5, 1, asdecimal=True)),
    Column("method", Text),
    _ts("created_at"),
    _in("decision", ("AUTO_FINALIZED", "MANUAL_REVIEW"), "decision_valid"),
    CheckConstraint(
        "(decision = 'AUTO_FINALIZED') = (final_score IS NOT NULL)", name="score_only_when_auto"
    ),
)
manual_reviews = Table(
    "manual_reviews",
    m,
    _pk(),
    Column("job_id", Uuid, ForeignKey("evaluation_jobs.id"), nullable=False, unique=True),
    _fk("judge_id", "users.id"),
    Column("final_score", Numeric(5, 1, asdecimal=True)),
    Column("criterion_scores", JSONB),
    Column("justification", Text, nullable=False),
    Column("student_comment", Text),
    Column("judge_notes", Text),
    _ts("finalized_at"),
    _min_text("justification"),
)
review_assignments = Table(
    "review_assignments",
    m,
    _pk(),
    _fk("job_id", "evaluation_jobs.id"),
    _fk("judge_id", "users.id"),
    _fk("assigned_by", "users.id"),
    _ts("assigned_at"),
    UniqueConstraint("job_id", "judge_id"),
)
corrections = Table(
    "corrections",
    m,
    _pk(),
    _fk("submission_id", "submissions.id"),
    Column("previous_score", Numeric(5, 1, asdecimal=True)),
    Column("new_score", Numeric(5, 1, asdecimal=True), nullable=False),
    Column("justification", Text, nullable=False),
    _fk("corrected_by", "users.id"),
    _ts("corrected_at"),
    _min_text("justification"),
)
spot_checks = Table(
    "spot_checks",
    m,
    _pk(),
    _fk("job_id", "evaluation_jobs.id"),
    Column("method", Text, nullable=False),
    Column("share", Numeric(asdecimal=True), nullable=False),
    Column("outcome", Text),
    _fk("checked_by", "users.id", nullable=True),
    _ts("selected_at"),
    _ts("checked_at", nullable=True, now=False),
)
audit_logs = Table(
    "audit_logs",
    m,
    Column("sequence", BigInteger, primary_key=True, autoincrement=False),
    Column("event_json", Text, nullable=False),
    Column("previous_hash", Text, nullable=False),
    Column("row_hash", Text, nullable=False, unique=True),
    _ts("created_at"),
    CheckConstraint("sequence >= 1", name="sequence_positive"),
)
notification_outbox = Table(
    "notification_outbox",
    m,
    _pk(),
    _fk("recipient_id", "users.id"),
    Column("template", Text, nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("status", Text, nullable=False, server_default="PENDING"),
    Column("attempts", Integer, nullable=False, server_default="0"),
    _ts("created_at"),
    _ts("sent_at", nullable=True, now=False),
    _in("status", ("PENDING", "SENT", "FAILED"), "status_valid"),
)
benchmark_runs = Table(
    "benchmark_runs",
    m,
    _pk(),
    _fk("hackathon_id", "hackathons.id", nullable=True),
    Column("model_a", Text, nullable=False),
    Column("model_b", Text, nullable=False),
    Column("metrics", JSONB, nullable=False),
    Column("accepted", Boolean, nullable=False, server_default="false"),
    _fk("accepted_by", "users.id", nullable=True),
    _ts("created_at"),
)
config_changes = Table(
    "config_changes",
    m,
    _pk(),
    Column("key", Text, nullable=False),
    Column("old_value", Text),
    Column("new_value", Text, nullable=False),
    Column("justification", Text, nullable=False),
    _fk("changed_by", "users.id"),
    _ts("changed_at"),
)
