"""The database schema: SRS section 9 entities plus the DEC-36 tables (SQLAlchemy 2 Core).

Design rules:
- Scores and money are exact ``NUMERIC`` (ADR-0004).
- Timestamps are timezone-aware.
- State columns are checked against the domain state machines.
- Every foreign key is indexed, by its own index or as the first column of a wider one. None of
  them lets a row with a history be deleted; only a profile and roles go with their account.
- The unique keys enforce idempotency (TC-08) and "finalize once" (FR-14).
- Scores are range-checked, which also refuses NaN. A score with too many decimals is refused,
  never rounded by the database.
- Model output is kept as ``JSON`` text, not ``JSONB``: JSONB reorders keys and cannot hold every
  string a model can return (invariant 7).
- Migration 0001 adds what tables cannot express: the immutability triggers, the allowed state
  changes, the lock on submitted work, the audit-chain guard, row-level security and the
  application role (FR-04, FR-15, FR-18).
"""

from enum import StrEnum
from typing import Final

from sqlalchemy import (
    JSON,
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

from app.domain.roles import Role
from app.domain.settings import Setting
from app.domain.states import HackathonState, JobState, RubricState, SubmissionState
from app.intake.limits import MAX_FILE_BYTES
from app.intake.validate import FileKind
from app.review.spot_check import SpotCheckOutcome
from app.verification.decide import D_THRESHOLD, Decision
from app.verification.gates import ValidationStatus
from app.verification.outcomes import FailureKind
from app.verification.scoring import FINAL_SCORE_METHOD

NAMING: Final = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
ROLES: Final = tuple(role.value for role in Role)
MIN_JUSTIFICATION_CHARS: Final = 30
# The role the API and worker use. It is not the owner, so it cannot disable a trigger.
APP_ROLE: Final = "dual_lens_app"
# History: rows are added and never changed (FR-15, FR-18, NFR-12). The one exception is the text of
# a package, which is deleted when it is due (SEC-10).
APPEND_ONLY: Final = (
    "audit_logs",
    "evaluations",
    "criterion_scores",
    "evidence_references",
    "verification_results",
    "manual_reviews",
    "corrections",
    "evaluation_packages",
    "config_changes",
    "benchmark_runs",
    "benchmark_approvals",
    "judge_briefs",
)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


def _pk() -> Column[object]:
    return Column("id", Uuid, primary_key=True, server_default=text("gen_random_uuid()"))


def _fk(name: str, target: str, *, nullable: bool = False, index: bool = True) -> Column[object]:
    """Pass ``index=False`` only when a wider index or unique key starts with this column."""
    key = ForeignKey(target, ondelete="RESTRICT")
    return Column(name, Uuid, key, nullable=nullable, index=index)


def _account() -> Column[object]:
    """For rows that only describe an account and go with it."""
    return Column("user_id", Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)


def _only(name: str, target: str) -> Column[object]:
    """A reference that can exist once: one job per submission, one decision per job."""
    return Column(name, Uuid, ForeignKey(target, ondelete="RESTRICT"), nullable=False, unique=True)


def _ts(name: str, *, nullable: bool = False, now: bool = True) -> Column[object]:
    return Column(
        name, DateTime(timezone=True), nullable=nullable, server_default=func.now() if now else None
    )


def _in(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    quoted = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({quoted})", name=name)


def _enum(column: str, enum: type[StrEnum]) -> CheckConstraint:
    return _in(column, tuple(m.value for m in enum), f"{column}_valid")


def _min_text(column: str) -> CheckConstraint:
    trimmed = f"btrim({column}, E' \\t\\r\\n')"
    return CheckConstraint(
        f"char_length({trimmed}) >= {MIN_JUSTIFICATION_CHARS}", name=f"{column}_min_length"
    )


def _has_text(column: str) -> str:
    return f"btrim(coalesce({column}, ''), E' \\t\\r\\n') <> ''"


def _https(column: str) -> CheckConstraint:
    return CheckConstraint(f"{column} ~ '^https://[^/[:space:]]'", name=f"{column}_https")


def _final_score(column: str) -> tuple[CheckConstraint, CheckConstraint]:
    """0 to 100 with one decimal place (SRS 5.2). NaN sorts above 100, so it is refused too."""
    return (
        CheckConstraint(f"{column} BETWEEN 0 AND 100", name=f"{column}_range"),
        CheckConstraint(f"{column} = round({column}, 1)", name=f"{column}_one_decimal"),
    )


m = Base.metadata

users = Table(
    "users",
    m,
    Column("id", Uuid, primary_key=True),  # the Supabase Auth user id
    Column("email", Text, nullable=False),
    _ts("created_at"),
)
Index("uq_users_email_lower", func.lower(users.c.email), unique=True)
user_profiles = Table(
    "user_profiles",
    m,
    _account(),
    Column("display_name", Text, nullable=False),
    Column("college", Text),
    _ts("updated_at"),
    PrimaryKeyConstraint("user_id"),
)
user_roles = Table(
    "user_roles",
    m,
    _account(),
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
    _ts("starts_at", nullable=True, now=False),
    _ts("submission_deadline", nullable=True, now=False),
    Column("min_team_size", Integer, nullable=False, server_default="1"),
    Column("max_team_size", Integer, nullable=False, server_default="4"),
    Column("budget_cap", Numeric(14, 6)),
    _ts("spot_check_drawn_at", nullable=True, now=False),  # drawn once (FR-13)
    _ts("created_at"),
    _ts("updated_at"),
    _enum("state", HackathonState),
    CheckConstraint("min_team_size >= 1 AND max_team_size >= min_team_size", name="team_size"),
    CheckConstraint("submission_deadline > starts_at", name="deadline_after_start"),
    CheckConstraint(
        "state = 'DRAFT' OR (starts_at IS NOT NULL AND submission_deadline IS NOT NULL)",
        name="published_with_dates",
    ),
    CheckConstraint(
        "budget_cap >= 0 AND budget_cap < 'Infinity'::numeric", name="budget_cap_range"
    ),
)
teams = Table(
    "teams",
    m,
    _pk(),
    _fk("hackathon_id", "hackathons.id", index=False),
    Column("name", Text, nullable=False),
    Column("join_code", Text, nullable=False, unique=True),
    _fk("created_by", "users.id"),
    _ts("created_at"),
    UniqueConstraint("id", "hackathon_id"),
)
Index("uq_teams_name_lower", teams.c.hackathon_id, func.lower(teams.c.name), unique=True)
team_members = Table(
    "team_members",
    m,
    Column("team_id", Uuid, nullable=False),
    Column("hackathon_id", Uuid, nullable=False),
    _fk("user_id", "users.id", index=False),
    _ts("joined_at"),
    PrimaryKeyConstraint("team_id", "user_id"),
    UniqueConstraint("hackathon_id", "user_id"),  # one team per student per hackathon (FR-04)
    ForeignKeyConstraint(
        ["team_id", "hackathon_id"], ["teams.id", "teams.hackathon_id"], ondelete="RESTRICT"
    ),
    Index(None, "user_id", "team_id"),
)
rubrics = Table(
    "rubrics",
    m,
    _pk(),
    _fk("hackathon_id", "hackathons.id", index=False),
    Column("version", Text, nullable=False),
    Column("state", Text, nullable=False, server_default=RubricState.DRAFT.value),
    Column("fingerprint", Text),
    _fk("approved_by", "users.id", nullable=True),
    _ts("approved_at", nullable=True, now=False),
    _ts("created_at"),
    UniqueConstraint("hackathon_id", "version"),
    Index(
        "uq_rubrics_one_approved",
        "hackathon_id",
        unique=True,
        postgresql_where=text(f"state = '{RubricState.APPROVED.value}'"),
    ),
    _enum("state", RubricState),
    CheckConstraint(
        "state = 'DRAFT' OR (fingerprint IS NOT NULL AND approved_by IS NOT NULL)",
        name="approved_has_fingerprint",
    ),
)
rubric_criteria = Table(
    "rubric_criteria",
    m,
    _pk(),
    _fk("rubric_id", "rubrics.id", index=False),
    Column("criterion_id", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=False, server_default=""),
    Column("max_marks", Numeric(asdecimal=True), nullable=False),
    Column("bands", JSONB, nullable=False, server_default="[]"),
    Column("position", Integer, nullable=False),
    UniqueConstraint("rubric_id", "criterion_id"),
    UniqueConstraint("rubric_id", "position"),
    CheckConstraint("max_marks > 0 AND max_marks <= 100", name="max_marks_range"),
)
submissions = Table(
    "submissions",
    m,
    _pk(),
    _fk("hackathon_id", "hackathons.id", index=False),
    Column("team_id", Uuid, nullable=False, unique=True),
    Column("state", Text, nullable=False, server_default=SubmissionState.DRAFT.value),
    # What the team types in (FR-04). Everything but the title is deleted later (SEC-10).
    Column("title", Text),
    Column("abstract", Text),
    Column("alignment", Text),
    Column("technologies", Text),
    Column("github_url", Text),
    Column("demo_url", Text),
    _ts("consent_at", nullable=True, now=False),
    _ts("submitted_at", nullable=True, now=False),
    # The database sets both, whatever time it is given.
    _ts("released_at", nullable=True, now=False),
    _ts("raw_text_deleted_at", nullable=True, now=False),
    _ts("created_at"),
    _ts("updated_at"),
    _enum("state", SubmissionState),
    ForeignKeyConstraint(
        ["team_id", "hackathon_id"], ["teams.id", "teams.hackathon_id"], ondelete="RESTRICT"
    ),
    CheckConstraint(
        "state = 'DRAFT' OR (submitted_at IS NOT NULL AND consent_at IS NOT NULL)",
        name="submitted_with_consent",
    ),
    CheckConstraint(
        f"state = 'DRAFT' OR ({_has_text('title')} AND (raw_text_deleted_at IS NOT NULL OR ("
        f"{_has_text('abstract')} AND {_has_text('alignment')} AND {_has_text('technologies')})))",
        name="submitted_with_details",
    ),
    _https("github_url"),
    _https("demo_url"),
    CheckConstraint(
        "(state = 'RELEASED') = (released_at IS NOT NULL)", name="released_with_its_time"
    ),
    CheckConstraint(
        "raw_text_deleted_at IS NULL OR (abstract IS NULL AND alignment IS NULL "
        "AND technologies IS NULL AND github_url IS NULL AND demo_url IS NULL)",
        name="text_is_deleted_completely",
    ),
    Index(None, "hackathon_id", "state"),
)
submission_files = Table(
    "submission_files",
    m,
    _pk(),
    _fk("submission_id", "submissions.id"),
    Column("storage_path", Text),  # NULL once the file has been deleted, like its name
    Column("original_name", Text),
    Column("kind", Text, nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("sha256", Text, nullable=False),
    _ts("uploaded_at"),
    _enum("kind", FileKind),
    CheckConstraint(f"size_bytes > 0 AND size_bytes <= {MAX_FILE_BYTES}", name="size_limit"),
    CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
    CheckConstraint(
        "(storage_path IS NULL) = (original_name IS NULL)", name="file_is_deleted_completely"
    ),
)
evaluation_packages = Table(
    "evaluation_packages",
    m,
    _pk(),
    # One per submission (FR-06). Two teams may share a hash: a package names no team (SEC-13).
    _only("submission_id", "submissions.id"),
    _fk("rubric_id", "rubrics.id"),
    Column("package_hash", Text, nullable=False),
    Column("prompt_version", Text, nullable=False),
    # Canonical JSON, exactly as hashed. NULL once the text has been deleted (SEC-10).
    Column("package_json", Text),
    Column("hidden_characters", Integer, nullable=False, server_default="0"),
    Column("redactions", JSONB, nullable=False, server_default="{}"),  # counts by label
    _ts("created_at"),
    UniqueConstraint("id", "submission_id", "rubric_id"),
    CheckConstraint(
        "package_hash = 'sha256:' || encode(sha256(convert_to(package_json, 'UTF8')), 'hex')",
        name="hash_matches_package",
    ),
)
evaluation_jobs = Table(
    "evaluation_jobs",
    m,
    _pk(),
    # One evaluation per submission, ever: a second would be a second chance (BR-09).
    _only("submission_id", "submissions.id"),
    _fk("rubric_id", "rubrics.id"),  # the approved one when the evaluation was started
    # The worker freezes the package and sets it once. It stays NULL if there is no evidence.
    Column("package_id", Uuid, index=True),
    # What the judge must know about the evidence, such as "F2:CORRUPT" (DEC-79).
    Column("issues", JSONB, nullable=False, server_default="[]"),
    Column("idempotency_key", Text, nullable=False, unique=True),
    Column("state", Text, nullable=False, server_default=JobState.PENDING.value),
    Column("recoveries", Integer, nullable=False, server_default="0"),
    # US dollars: the estimate while the job runs, then the actual cost. NULL means unknown.
    Column("cost", Numeric(asdecimal=True), server_default="0"),
    # How often the job had to wait for the storage or GitHub, and until when (DEC-89).
    Column("postponements", Integer, nullable=False, server_default="0"),
    _ts("not_before", nullable=True, now=False),
    _ts("locked_until", nullable=True, now=False),
    Column("locked_by", Text),
    _ts("created_at"),
    _ts("updated_at"),
    _enum("state", JobState),
    ForeignKeyConstraint(
        ["package_id", "submission_id", "rubric_id"],
        [
            "evaluation_packages.id",
            "evaluation_packages.submission_id",
            "evaluation_packages.rubric_id",
        ],
        ondelete="RESTRICT",
        name="fk_evaluation_jobs_package",
    ),
    CheckConstraint("recoveries >= 0", name="recoveries_not_negative"),
    CheckConstraint("cost >= 0 AND cost < 'Infinity'::numeric", name="cost_range"),
    CheckConstraint("(locked_by IS NULL) = (locked_until IS NULL)", name="lease_has_owner"),
    # Serves claim_next_job: waiting jobs only, oldest first.
    Index(
        "ix_evaluation_jobs_claim",
        "created_at",
        "id",
        postgresql_where=text(f"state = '{JobState.PENDING.value}'"),
    ),
)
evaluations = Table(
    "evaluations",
    m,
    _pk(),
    _fk("job_id", "evaluation_jobs.id", index=False),
    Column("evaluator", Text, nullable=False),
    Column("model_requested", Text, nullable=False),
    Column("model_reported", Text),
    Column("provider", Text, nullable=False),
    Column("prompt_version", Text, nullable=False),
    Column("schema_version", Text, nullable=False),
    Column("outcome", Text, nullable=False),
    Column("validation_status", Text),
    Column("failure_kind", Text),
    Column("raw_output", JSON(none_as_null=True)),
    Column("attempts", JSON, nullable=False, server_default="[]"),
    Column("gates", JSON, nullable=False, server_default="[]"),  # which gates failed, and why
    Column("reported_total", Numeric(asdecimal=True)),
    Column("server_total", Numeric(asdecimal=True)),
    Column("suspected_injection", Boolean, nullable=False, server_default="false"),
    _ts("created_at"),
    UniqueConstraint("job_id", "evaluator"),
    _in("evaluator", ("A", "B"), "evaluator_valid"),
    _in("outcome", ("COMPLETED", "FAILED", "MISSING"), "outcome_valid"),
    _enum("validation_status", ValidationStatus),
    _enum("failure_kind", FailureKind),
    CheckConstraint(
        "(outcome = 'COMPLETED') = (validation_status IS NOT NULL) "
        "AND (outcome = 'COMPLETED') = (raw_output IS NOT NULL) "
        "AND (outcome = 'FAILED') = (failure_kind IS NOT NULL)",
        name="outcome_shape",
    ),
    # An INVALID output's numbers cannot be trusted (DEC-44). They stay in raw_output only.
    CheckConstraint(
        "coalesce(validation_status = 'VALID', false) = (server_total IS NOT NULL) "
        "AND coalesce(validation_status = 'VALID', false) = (reported_total IS NOT NULL)",
        name="totals_only_when_valid",
    ),
    CheckConstraint(
        # Gate 7 accepts a reported total up to 0.01 away from the server's.
        "server_total BETWEEN 0 AND 100 AND abs(reported_total - server_total) <= 0.01",
        name="total_range",
    ),
)
criterion_scores = Table(
    "criterion_scores",
    m,
    _pk(),
    _fk("evaluation_id", "evaluations.id", index=False),
    Column("criterion_id", Text, nullable=False),
    Column("score", Numeric(asdecimal=True), nullable=False),
    Column("insufficient_evidence", Boolean, nullable=False, server_default="false"),
    Column("insufficient_evidence_reason", Text),
    Column("justification", Text, nullable=False),
    Column("feedback", Text, nullable=False),
    UniqueConstraint("evaluation_id", "criterion_id"),
    CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
)
evidence_references = Table(
    "evidence_references",
    m,
    _pk(),
    _fk("criterion_score_id", "criterion_scores.id", index=False),
    Column("unit_id", Text, nullable=False),
    UniqueConstraint("criterion_score_id", "unit_id"),
)
verification_results = Table(
    "verification_results",
    m,
    _pk(),
    _only("job_id", "evaluation_jobs.id"),
    Column("decision", Text, nullable=False),
    Column("reasons", JSONB, nullable=False),
    Column("sa", Numeric(asdecimal=True)),
    Column("sb", Numeric(asdecimal=True)),
    Column("d", Numeric(asdecimal=True)),
    Column("gap_limit", Numeric(asdecimal=True), nullable=False),
    Column("final_score", Numeric(asdecimal=True)),
    Column("method", Text),
    Column("note", Text),  # why nothing was evaluated, for the judge
    _ts("created_at"),
    _enum("decision", Decision),
    CheckConstraint(
        "(decision = 'AUTO_FINALIZED') = (final_score IS NOT NULL)", name="score_only_when_auto"
    ),
    # The engine decides (BR-04, BR-05). This stops any other code path from getting it wrong.
    CheckConstraint(
        f"decision <> 'AUTO_FINALIZED' OR (d IS NOT NULL AND d <= {D_THRESHOLD} "
        f"AND method IS NOT NULL AND method = '{FINAL_SCORE_METHOD}')",
        name="auto_within_threshold",
    ),
    CheckConstraint("d = abs(sa - sb)", name="d_is_the_difference"),
    CheckConstraint(
        "sa BETWEEN 0 AND 100 AND sb BETWEEN 0 AND 100 AND d BETWEEN 0 AND 100",
        name="score_range",
    ),
    CheckConstraint("gap_limit > 0 AND gap_limit < 1", name="gap_limit_range"),
    *_final_score("final_score"),
)
manual_reviews = Table(
    "manual_reviews",
    m,
    _pk(),
    _only("job_id", "evaluation_jobs.id"),
    _fk("judge_id", "users.id"),
    Column("final_score", Numeric(asdecimal=True)),
    Column("criterion_scores", JSONB),
    Column("justification", Text, nullable=False),
    Column("student_comment", Text),
    Column("judge_notes", Text),
    _ts("finalized_at"),
    _min_text("justification"),
    *_final_score("final_score"),
)
review_assignments = Table(
    "review_assignments",
    m,
    _pk(),
    _only("job_id", "evaluation_jobs.id"),  # one judge decides; another one replaces them
    _fk("judge_id", "users.id"),
    _fk("assigned_by", "users.id"),
    _ts("assigned_at"),
)
corrections = Table(
    "corrections",
    m,
    _pk(),
    _fk("submission_id", "submissions.id", index=False),
    Column("previous_score", Numeric(asdecimal=True)),
    Column("new_score", Numeric(asdecimal=True), nullable=False),
    Column("justification", Text, nullable=False),
    _fk("corrected_by", "users.id"),
    _ts("corrected_at"),
    _min_text("justification"),
    *_final_score("previous_score"),
    *_final_score("new_score"),
    Index(None, "submission_id", "corrected_at"),
)
spot_checks = Table(
    "spot_checks",
    m,
    _pk(),
    _only("job_id", "evaluation_jobs.id"),
    Column("method", Text, nullable=False),
    Column("share", Numeric(asdecimal=True), nullable=False),
    Column("outcome", Text),
    Column("note", Text),  # why the judge disagrees, for the organizer who corrects the score
    _fk("checked_by", "users.id", nullable=True),
    _ts("selected_at"),
    _ts("checked_at", nullable=True, now=False),
    CheckConstraint("share > 0 AND share <= 1", name="share_range"),
    _enum("outcome", SpotCheckOutcome),
    CheckConstraint(
        "(outcome IS NULL) = (checked_by IS NULL) AND (outcome IS NULL) = (checked_at IS NULL)",
        name="checked_completely",
    ),
    CheckConstraint(
        f"outcome IS DISTINCT FROM '{SpotCheckOutcome.DISAGREES.value}' OR note IS NOT NULL",
        name="disagreement_with_a_reason",
    ),
    _min_text("note"),
)
audit_logs = Table(
    "audit_logs",
    m,
    Column("sequence", BigInteger, primary_key=True, autoincrement=False),
    Column("event_json", Text, nullable=False),
    Column("previous_hash", Text, nullable=False, unique=True),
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
    _ts("next_attempt_at"),
    _ts("created_at"),
    _ts("sent_at", nullable=True, now=False),
    _in("status", ("PENDING", "SENT", "FAILED"), "status_valid"),
    Index(
        "ix_notification_outbox_pending",
        "next_attempt_at",
        "id",
        postgresql_where=text("status = 'PENDING'"),
    ),
)
benchmark_runs = Table(
    "benchmark_runs",
    m,
    _pk(),
    Column("model_a", Text, nullable=False),
    Column("model_b", Text, nullable=False),
    Column("prompt_version", Text, nullable=False),
    Column("gold_set", Text, nullable=False),
    Column("metrics", JSONB, nullable=False),
    # All five targets, with a set that is large enough (SRS section 12).
    Column("meets_all", Boolean, nullable=False),
    _ts("created_at"),
    CheckConstraint("gold_set ~ '^[0-9a-f]{64}$'", name="gold_set_is_sha256"),
)
# Without a justification it is an acceptance, with one an exception. A trigger decides which of the
# two a run needs.
benchmark_approvals = Table(
    "benchmark_approvals",
    m,
    _pk(),
    _fk("run_id", "benchmark_runs.id", index=False),
    _fk("approved_by", "users.id"),
    Column("justification", Text),
    _ts("approved_at"),
    UniqueConstraint("run_id"),
    _min_text("justification"),
)
judge_briefs = Table(
    "judge_briefs",
    m,
    _pk(),
    _only("job_id", "evaluation_jobs.id"),
    Column("model", Text, nullable=False),
    Column("prompt_version", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("problem", Text),  # why no judge sees it
    Column("content", JSONB(none_as_null=True)),
    Column("raw_output", JSON(none_as_null=True)),
    Column("prompt_tokens", Integer),
    Column("completion_tokens", Integer),
    Column("cost", Numeric(asdecimal=True)),
    _ts("created_at"),
    _in("status", ("READY", "REFUSED", "FAILED"), "status_valid"),
    CheckConstraint(
        "(status = 'READY') = (content IS NOT NULL) AND (status = 'READY') = (problem IS NULL)",
        name="only_a_good_one_is_shown",
    ),
    CheckConstraint("cost >= 0 AND cost < 'Infinity'::numeric", name="cost_range"),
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
    _enum("key", Setting),
)
