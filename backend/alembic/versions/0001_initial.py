"""Initial schema: SRS section 9 entities, DEC-36 tables and immutability triggers.

Revision ID: 0001
Revises:
Create Date: 2026-12-14

The table and index operations were rendered from ``app.db.models`` with Alembic's operation
renderer. The trigger SQL below is hand-written:
- Append-only tables reject UPDATE, DELETE and TRUNCATE (FR-15, FR-18, NFR-12).
- An approved rubric cannot change, except to move to SUPERSEDED (FR-03).

Row-level security policies come with auth in Phase 4.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APPEND_ONLY = (
    "audit_logs",
    "evaluations",
    "criterion_scores",
    "evidence_references",
    "verification_results",
    "manual_reviews",
    "corrections",
    "evaluation_packages",
)

FORBID_CHANGE = """
CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'table % is append-only: % is not allowed', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'restrict_violation';
END
$$;
"""

GUARD_RUBRIC = """
CREATE FUNCTION guard_rubric() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.state <> 'DRAFT' THEN
        IF TG_OP = 'DELETE' OR NOT (
            OLD.state = 'APPROVED' AND NEW.state = 'SUPERSEDED'
            AND (NEW.hackathon_id, NEW.version, NEW.fingerprint, NEW.approved_by, NEW.approved_at)
                IS NOT DISTINCT FROM
                (OLD.hackathon_id, OLD.version, OLD.fingerprint, OLD.approved_by, OLD.approved_at)
        ) THEN
            RAISE EXCEPTION 'rubric % is % and cannot be changed', OLD.id, OLD.state
                USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    RETURN COALESCE(NEW, OLD);
END
$$;
"""

GUARD_RUBRIC_CRITERIA = """
CREATE FUNCTION guard_rubric_criteria() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    parent_state text;
BEGIN
    SELECT state INTO parent_state FROM rubrics
        WHERE id = COALESCE(NEW.rubric_id, OLD.rubric_id);
    IF parent_state IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'criteria of a % rubric cannot be changed', parent_state
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN COALESCE(NEW, OLD);
END
$$;
"""


def upgrade() -> None:

    op.create_table(
        "audit_logs",
        sa.Column("sequence", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("event_json", sa.Text(), nullable=False),
        sa.Column("previous_hash", sa.Text(), nullable=False),
        sa.Column("row_hash", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("sequence >= 1", name=op.f("ck_audit_logs_sequence_positive")),
        sa.PrimaryKeyConstraint("sequence", name=op.f("pk_audit_logs")),
        sa.UniqueConstraint("row_hash", name=op.f("uq_audit_logs_row_hash")),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_table(
        "config_changes",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=False),
        sa.Column("justification", sa.Text(), nullable=False),
        sa.Column("changed_by", sa.Uuid(), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["changed_by"], ["users.id"], name=op.f("fk_config_changes_changed_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_config_changes")),
    )
    op.create_table(
        "hackathons",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("problem_statement", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.Text(), server_default="DRAFT", nullable=False),
        sa.Column("submission_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("min_team_size", sa.Integer(), server_default="1", nullable=False),
        sa.Column("max_team_size", sa.Integer(), server_default="4", nullable=False),
        sa.Column("budget_cap", sa.Numeric(precision=14, scale=6), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('DRAFT', 'PUBLISHED', 'SUBMISSIONS_CLOSED', 'EVALUATION', 'COMPLETED')",
            name=op.f("ck_hackathons_state_valid"),
        ),
        sa.CheckConstraint(
            "min_team_size >= 1 AND max_team_size >= min_team_size",
            name=op.f("ck_hackathons_team_size"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_hackathons_owner_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hackathons")),
    )
    op.create_table(
        "notification_outbox",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("recipient_id", sa.Uuid(), nullable=False),
        sa.Column("template", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), server_default="PENDING", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'SENT', 'FAILED')",
            name=op.f("ck_notification_outbox_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["recipient_id"], ["users.id"], name=op.f("fk_notification_outbox_recipient_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_outbox")),
    )
    op.create_table(
        "user_profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("college", sa.Text(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_user_profiles_user_id_users")
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_user_profiles")),
    )
    op.create_table(
        "user_roles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("granted_by", sa.Uuid(), nullable=True),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('STUDENT', 'ORGANIZER', 'JUDGE', 'ADMINISTRATOR')",
            name=op.f("ck_user_roles_role_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["granted_by"], ["users.id"], name=op.f("fk_user_roles_granted_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_user_roles_user_id_users")
        ),
        sa.PrimaryKeyConstraint("user_id", "role", name=op.f("pk_user_roles")),
    )
    op.create_table(
        "benchmark_runs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("hackathon_id", sa.Uuid(), nullable=True),
        sa.Column("model_a", sa.Text(), nullable=False),
        sa.Column("model_b", sa.Text(), nullable=False),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("accepted", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("accepted_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["accepted_by"], ["users.id"], name=op.f("fk_benchmark_runs_accepted_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["hackathon_id"],
            ["hackathons.id"],
            name=op.f("fk_benchmark_runs_hackathon_id_hackathons"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_runs")),
    )
    op.create_table(
        "rubrics",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("hackathon_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), server_default="DRAFT", nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=True),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state = 'DRAFT' OR (fingerprint IS NOT NULL AND approved_by IS NOT NULL)",
            name=op.f("ck_rubrics_approved_has_fingerprint"),
        ),
        sa.CheckConstraint(
            "state IN ('DRAFT', 'APPROVED', 'SUPERSEDED')", name=op.f("ck_rubrics_state_valid")
        ),
        sa.ForeignKeyConstraint(
            ["approved_by"], ["users.id"], name=op.f("fk_rubrics_approved_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["hackathon_id"], ["hackathons.id"], name=op.f("fk_rubrics_hackathon_id_hackathons")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rubrics")),
        sa.UniqueConstraint(
            "hackathon_id", "version", name=op.f("uq_rubrics_hackathon_id_version")
        ),
    )
    op.create_table(
        "teams",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("hackathon_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("join_code", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_teams_created_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["hackathon_id"], ["hackathons.id"], name=op.f("fk_teams_hackathon_id_hackathons")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teams")),
        sa.UniqueConstraint("hackathon_id", "name", name=op.f("uq_teams_hackathon_id_name")),
        sa.UniqueConstraint("id", "hackathon_id", name=op.f("uq_teams_id_hackathon_id")),
        sa.UniqueConstraint("join_code", name=op.f("uq_teams_join_code")),
    )
    op.create_table(
        "rubric_criteria",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("rubric_id", sa.Uuid(), nullable=False),
        sa.Column("criterion_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("max_marks", sa.Numeric(), nullable=False),
        sa.Column(
            "bands", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint("max_marks > 0", name=op.f("ck_rubric_criteria_max_marks_positive")),
        sa.ForeignKeyConstraint(
            ["rubric_id"], ["rubrics.id"], name=op.f("fk_rubric_criteria_rubric_id_rubrics")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rubric_criteria")),
        sa.UniqueConstraint(
            "rubric_id", "criterion_id", name=op.f("uq_rubric_criteria_rubric_id_criterion_id")
        ),
        sa.UniqueConstraint(
            "rubric_id", "position", name=op.f("uq_rubric_criteria_rubric_id_position")
        ),
    )
    op.create_table(
        "submissions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("hackathon_id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.Text(), server_default="DRAFT", nullable=False),
        sa.Column("github_url", sa.Text(), nullable=True),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('DRAFT', 'SUBMITTED', 'UNDER_EVALUATION', 'AUTO_FINALIZED', 'PENDING_HUMAN_REVIEW', 'UNSUPPORTED', 'FINALIZED', 'RELEASED')",
            name=op.f("ck_submissions_state_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["hackathon_id"], ["hackathons.id"], name=op.f("fk_submissions_hackathon_id_hackathons")
        ),
        sa.ForeignKeyConstraint(
            ["team_id"], ["teams.id"], name=op.f("fk_submissions_team_id_teams")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_submissions")),
        sa.UniqueConstraint("team_id", name=op.f("uq_submissions_team_id")),
    )
    op.create_table(
        "team_members",
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("hackathon_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "joined_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["team_id", "hackathon_id"],
            ["teams.id", "teams.hackathon_id"],
            name=op.f("fk_team_members_team_id_hackathon_id_teams"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_team_members_user_id_users")
        ),
        sa.PrimaryKeyConstraint("team_id", "user_id", name=op.f("pk_team_members")),
        sa.UniqueConstraint(
            "hackathon_id", "user_id", name=op.f("uq_team_members_hackathon_id_user_id")
        ),
    )
    op.create_table(
        "corrections",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("previous_score", sa.Numeric(precision=5, scale=1), nullable=True),
        sa.Column("new_score", sa.Numeric(precision=5, scale=1), nullable=False),
        sa.Column("justification", sa.Text(), nullable=False),
        sa.Column("corrected_by", sa.Uuid(), nullable=False),
        sa.Column(
            "corrected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(justification) >= 30", name=op.f("ck_corrections_justification_min_length")
        ),
        sa.ForeignKeyConstraint(
            ["corrected_by"], ["users.id"], name=op.f("fk_corrections_corrected_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["submissions.id"],
            name=op.f("fk_corrections_submission_id_submissions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_corrections")),
    )
    op.create_table(
        "evaluation_packages",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("rubric_id", sa.Uuid(), nullable=False),
        sa.Column("package_hash", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("package_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["rubric_id"], ["rubrics.id"], name=op.f("fk_evaluation_packages_rubric_id_rubrics")
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["submissions.id"],
            name=op.f("fk_evaluation_packages_submission_id_submissions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evaluation_packages")),
        sa.UniqueConstraint("package_hash", name=op.f("uq_evaluation_packages_package_hash")),
    )
    op.create_table(
        "submission_files",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("original_name", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760", name=op.f("ck_submission_files_size_limit")
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["submissions.id"],
            name=op.f("fk_submission_files_submission_id_submissions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_submission_files")),
    )
    op.create_table(
        "evaluation_jobs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("package_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), server_default="PENDING", nullable=False),
        sa.Column("recoveries", sa.Integer(), server_default="0", nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('PENDING', 'A_DONE', 'A_FAILED', 'B_DONE', 'B_FAILED', 'VERIFIED', 'AUTO_FINALIZED', 'SENT_FOR_REVIEW', 'FINALIZED')",
            name=op.f("ck_evaluation_jobs_state_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["package_id"],
            ["evaluation_packages.id"],
            name=op.f("fk_evaluation_jobs_package_id_evaluation_packages"),
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["submissions.id"],
            name=op.f("fk_evaluation_jobs_submission_id_submissions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evaluation_jobs")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_evaluation_jobs_idempotency_key")),
    )
    op.create_table(
        "evaluations",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("evaluator", sa.Text(), nullable=False),
        sa.Column("model_requested", sa.Text(), nullable=False),
        sa.Column("model_reported", sa.Text(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("schema_version", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("validation_status", sa.Text(), nullable=True),
        sa.Column("failure_kind", sa.Text(), nullable=True),
        sa.Column("raw_output", sa.Text(), nullable=True),
        sa.Column(
            "attempts", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column("reported_total", sa.Numeric(), nullable=True),
        sa.Column("server_total", sa.Numeric(), nullable=True),
        sa.Column("suspected_injection", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("evaluator IN ('A', 'B')", name=op.f("ck_evaluations_evaluator_valid")),
        sa.CheckConstraint(
            "outcome IN ('COMPLETED', 'FAILED', 'MISSING')",
            name=op.f("ck_evaluations_outcome_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["evaluation_jobs.id"], name=op.f("fk_evaluations_job_id_evaluation_jobs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evaluations")),
        sa.UniqueConstraint("job_id", "evaluator", name=op.f("uq_evaluations_job_id_evaluator")),
    )
    op.create_table(
        "manual_reviews",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("judge_id", sa.Uuid(), nullable=False),
        sa.Column("final_score", sa.Numeric(precision=5, scale=1), nullable=True),
        sa.Column("criterion_scores", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("justification", sa.Text(), nullable=False),
        sa.Column("student_comment", sa.Text(), nullable=True),
        sa.Column("judge_notes", sa.Text(), nullable=True),
        sa.Column(
            "finalized_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(justification) >= 30",
            name=op.f("ck_manual_reviews_justification_min_length"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["evaluation_jobs.id"],
            name=op.f("fk_manual_reviews_job_id_evaluation_jobs"),
        ),
        sa.ForeignKeyConstraint(
            ["judge_id"], ["users.id"], name=op.f("fk_manual_reviews_judge_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_manual_reviews")),
        sa.UniqueConstraint("job_id", name=op.f("uq_manual_reviews_job_id")),
    )
    op.create_table(
        "review_assignments",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("judge_id", sa.Uuid(), nullable=False),
        sa.Column("assigned_by", sa.Uuid(), nullable=False),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by"], ["users.id"], name=op.f("fk_review_assignments_assigned_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["evaluation_jobs.id"],
            name=op.f("fk_review_assignments_job_id_evaluation_jobs"),
        ),
        sa.ForeignKeyConstraint(
            ["judge_id"], ["users.id"], name=op.f("fk_review_assignments_judge_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_assignments")),
        sa.UniqueConstraint(
            "job_id", "judge_id", name=op.f("uq_review_assignments_job_id_judge_id")
        ),
    )
    op.create_table(
        "spot_checks",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("share", sa.Numeric(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("checked_by", sa.Uuid(), nullable=True),
        sa.Column(
            "selected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["checked_by"], ["users.id"], name=op.f("fk_spot_checks_checked_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["evaluation_jobs.id"], name=op.f("fk_spot_checks_job_id_evaluation_jobs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spot_checks")),
    )
    op.create_table(
        "verification_results",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("reasons", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("sa", sa.Numeric(), nullable=True),
        sa.Column("sb", sa.Numeric(), nullable=True),
        sa.Column("d", sa.Numeric(), nullable=True),
        sa.Column("gap_limit", sa.Numeric(), nullable=False),
        sa.Column("final_score", sa.Numeric(precision=5, scale=1), nullable=True),
        sa.Column("method", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(decision = 'AUTO_FINALIZED') = (final_score IS NOT NULL)",
            name=op.f("ck_verification_results_score_only_when_auto"),
        ),
        sa.CheckConstraint(
            "decision IN ('AUTO_FINALIZED', 'MANUAL_REVIEW')",
            name=op.f("ck_verification_results_decision_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["evaluation_jobs.id"],
            name=op.f("fk_verification_results_job_id_evaluation_jobs"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_verification_results")),
        sa.UniqueConstraint("job_id", name=op.f("uq_verification_results_job_id")),
    )
    op.create_table(
        "criterion_scores",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("criterion_id", sa.Text(), nullable=False),
        sa.Column("score", sa.Numeric(), nullable=False),
        sa.Column("insufficient_evidence", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("insufficient_evidence_reason", sa.Text(), nullable=True),
        sa.Column("justification", sa.Text(), nullable=False),
        sa.Column("feedback", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["evaluation_id"],
            ["evaluations.id"],
            name=op.f("fk_criterion_scores_evaluation_id_evaluations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_criterion_scores")),
    )
    op.create_table(
        "evidence_references",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("criterion_score_id", sa.Uuid(), nullable=False),
        sa.Column("unit_id", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["criterion_score_id"],
            ["criterion_scores.id"],
            name=op.f("fk_evidence_references_criterion_score_id_criterion_scores"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_references")),
    )
    op.create_index(
        op.f("ix_config_changes_changed_by"), "config_changes", ["changed_by"], unique=False
    )
    op.create_index(op.f("ix_hackathons_owner_id"), "hackathons", ["owner_id"], unique=False)
    op.create_index(
        op.f("ix_notification_outbox_recipient_id"),
        "notification_outbox",
        ["recipient_id"],
        unique=False,
    )
    op.create_index(op.f("ix_user_roles_granted_by"), "user_roles", ["granted_by"], unique=False)
    op.create_index(
        op.f("ix_benchmark_runs_accepted_by"), "benchmark_runs", ["accepted_by"], unique=False
    )
    op.create_index(
        op.f("ix_benchmark_runs_hackathon_id"), "benchmark_runs", ["hackathon_id"], unique=False
    )
    op.create_index(op.f("ix_rubrics_approved_by"), "rubrics", ["approved_by"], unique=False)
    op.create_index(op.f("ix_rubrics_hackathon_id"), "rubrics", ["hackathon_id"], unique=False)
    op.create_index(op.f("ix_teams_created_by"), "teams", ["created_by"], unique=False)
    op.create_index(op.f("ix_teams_hackathon_id"), "teams", ["hackathon_id"], unique=False)
    op.create_index(
        op.f("ix_rubric_criteria_rubric_id"), "rubric_criteria", ["rubric_id"], unique=False
    )
    op.create_index(
        op.f("ix_submissions_hackathon_id"), "submissions", ["hackathon_id"], unique=False
    )
    op.create_index(op.f("ix_team_members_user_id"), "team_members", ["user_id"], unique=False)
    op.create_index(
        op.f("ix_corrections_corrected_by"), "corrections", ["corrected_by"], unique=False
    )
    op.create_index(
        op.f("ix_corrections_submission_id"), "corrections", ["submission_id"], unique=False
    )
    op.create_index(
        op.f("ix_evaluation_packages_rubric_id"), "evaluation_packages", ["rubric_id"], unique=False
    )
    op.create_index(
        op.f("ix_evaluation_packages_submission_id"),
        "evaluation_packages",
        ["submission_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_submission_files_submission_id"),
        "submission_files",
        ["submission_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_evaluation_jobs_package_id"), "evaluation_jobs", ["package_id"], unique=False
    )
    op.create_index(
        op.f("ix_evaluation_jobs_state_locked_until"),
        "evaluation_jobs",
        ["state", "locked_until"],
        unique=False,
    )
    op.create_index(
        op.f("ix_evaluation_jobs_submission_id"), "evaluation_jobs", ["submission_id"], unique=False
    )
    op.create_index(op.f("ix_evaluations_job_id"), "evaluations", ["job_id"], unique=False)
    op.create_index(
        op.f("ix_manual_reviews_judge_id"), "manual_reviews", ["judge_id"], unique=False
    )
    op.create_index(
        op.f("ix_review_assignments_assigned_by"),
        "review_assignments",
        ["assigned_by"],
        unique=False,
    )
    op.create_index(
        op.f("ix_review_assignments_job_id"), "review_assignments", ["job_id"], unique=False
    )
    op.create_index(
        op.f("ix_review_assignments_judge_id"), "review_assignments", ["judge_id"], unique=False
    )
    op.create_index(op.f("ix_spot_checks_checked_by"), "spot_checks", ["checked_by"], unique=False)
    op.create_index(op.f("ix_spot_checks_job_id"), "spot_checks", ["job_id"], unique=False)
    op.create_index(
        op.f("ix_criterion_scores_evaluation_id"),
        "criterion_scores",
        ["evaluation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_evidence_references_criterion_score_id"),
        "evidence_references",
        ["criterion_score_id"],
        unique=False,
    )

    op.execute(FORBID_CHANGE)
    for table in APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION forbid_change()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION forbid_change()"
        )
    op.execute(GUARD_RUBRIC)
    op.execute(
        "CREATE TRIGGER rubrics_immutable_once_approved BEFORE UPDATE OR DELETE ON rubrics "
        "FOR EACH ROW EXECUTE FUNCTION guard_rubric()"
    )
    op.execute(GUARD_RUBRIC_CRITERIA)
    op.execute(
        "CREATE TRIGGER rubric_criteria_immutable_once_approved "
        "BEFORE INSERT OR UPDATE OR DELETE ON rubric_criteria "
        "FOR EACH ROW EXECUTE FUNCTION guard_rubric_criteria()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS rubric_criteria_immutable_once_approved ON rubric_criteria")
    op.execute("DROP TRIGGER IF EXISTS rubrics_immutable_once_approved ON rubrics")
    for table in APPEND_ONLY:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_truncate ON {table}")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table}")

    op.drop_table("evidence_references")
    op.drop_table("criterion_scores")
    op.drop_table("verification_results")
    op.drop_table("spot_checks")
    op.drop_table("review_assignments")
    op.drop_table("manual_reviews")
    op.drop_table("evaluations")
    op.drop_table("evaluation_jobs")
    op.drop_table("submission_files")
    op.drop_table("evaluation_packages")
    op.drop_table("corrections")
    op.drop_table("team_members")
    op.drop_table("submissions")
    op.drop_table("rubric_criteria")
    op.drop_table("teams")
    op.drop_table("rubrics")
    op.drop_table("benchmark_runs")
    op.drop_table("user_roles")
    op.drop_table("user_profiles")
    op.drop_table("notification_outbox")
    op.drop_table("hackathons")
    op.drop_table("config_changes")
    op.drop_table("users")
    op.drop_table("audit_logs")

    op.execute("DROP FUNCTION IF EXISTS guard_rubric_criteria()")
    op.execute("DROP FUNCTION IF EXISTS guard_rubric()")
    op.execute("DROP FUNCTION IF EXISTS forbid_change()")
