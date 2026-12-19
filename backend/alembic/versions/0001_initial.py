"""Initial schema: SRS section 9 entities, DEC-36 tables and the rules tables cannot express.

Revision ID: 0001
Revises:
Create Date: 2026-12-15

The table and index operations were rendered from ``app.db.models`` with Alembic's operation
renderer, and an integration test compares the two on a real database. The SQL below is
hand-written:
- Append-only tables reject UPDATE, DELETE and TRUNCATE (FR-15, FR-18, NFR-12).
- A rubric is approved only if it totals exactly 100 (BR-01). After that, the rubric and its
  criteria cannot change, except to become SUPERSEDED (FR-03).
- An audit row must continue the hash chain (FR-18).
- A hackathon, rubric, submission and job start in their first state and move only as the state
  machines in ``app.domain.states`` allow (a test compares them).
- A job uses the approved rubric of its hackathon and one package, which is set once (BR-09).
- A submission and its files cannot change once it is submitted (FR-04). 180 days after release,
  or after the deadline if it is never released, its text can be deleted and nothing else (SEC-10).
- Row-level security is on everywhere and Supabase's API roles have no access. The API names the
  person it works for (``app.person``), and then sees and changes only what that person may (SEC-02).
  Without a person, as in the worker, the application sees everything.
- The application connects as a member of ``dual_lens_app``. That role does not own the tables, so
  it can neither disable a trigger nor change history. The owner still could, and the hash chain
  is what exposes that (TC-26).

Triggers are ENABLE ALWAYS: plain triggers are skipped when session_replication_role is replica.
Functions pin an empty search_path, so a caller cannot substitute its own tables.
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
    "config_changes",
    "benchmark_runs",
    "benchmark_approvals",
    "judge_briefs",
)
MUTABLE = (
    "users",
    "user_profiles",
    "user_roles",
    "hackathons",
    "teams",
    "team_members",
    "rubrics",
    "rubric_criteria",
    "submissions",
    "submission_files",
    "evaluation_jobs",
    "review_assignments",
    "spot_checks",
    "notification_outbox",
)

FORBID_CHANGE = """
CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    RAISE EXCEPTION 'table % is append-only: % is not allowed', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'restrict_violation';
END
$$;
"""

# The first argument is the first state. The others are the moves, such as 'DRAFT>SUBMITTED'.
GUARD_STATE = """
CREATE FUNCTION guard_state() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.state <> TG_ARGV[0] THEN
            RAISE EXCEPTION 'a row in % must start as %, not %', TG_TABLE_NAME, TG_ARGV[0], NEW.state
                USING ERRCODE = 'restrict_violation';
        END IF;
    ELSIF NEW.state <> OLD.state AND NOT (OLD.state || '>' || NEW.state) = ANY (TG_ARGV) THEN
        RAISE EXCEPTION 'a row in % cannot move from % to %', TG_TABLE_NAME, OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END
$$;
"""
# A job stores only the states it rests in. Those between are in its audit event (DEC-66).
MOVES = {
    "hackathons": (
        "DRAFT",
        "DRAFT>PUBLISHED",
        "PUBLISHED>SUBMISSIONS_CLOSED",
        "SUBMISSIONS_CLOSED>EVALUATION",
        "EVALUATION>COMPLETED",
    ),
    "rubrics": ("DRAFT", "DRAFT>APPROVED", "APPROVED>SUPERSEDED"),
    "submissions": (
        "DRAFT",
        "DRAFT>SUBMITTED",
        "SUBMITTED>UNDER_EVALUATION",
        "UNDER_EVALUATION>AUTO_FINALIZED",
        "UNDER_EVALUATION>PENDING_HUMAN_REVIEW",
        "UNDER_EVALUATION>UNSUPPORTED",
        "UNSUPPORTED>PENDING_HUMAN_REVIEW",
        "PENDING_HUMAN_REVIEW>FINALIZED",
        "AUTO_FINALIZED>RELEASED",
        "FINALIZED>RELEASED",
    ),
    "evaluation_jobs": (
        "PENDING",
        "PENDING>AUTO_FINALIZED",
        "PENDING>SENT_FOR_REVIEW",
        "SENT_FOR_REVIEW>FINALIZED",
    ),
}

# SEC-10 counts 180 days from the release. Without one, they start at the hackathon's deadline, and
# the submission itself must be as old: a mistyped deadline must not delete new work (DEC-86).
TEXT_IS_DUE = """
CREATE FUNCTION submission_text_is_due(submission uuid) RETURNS boolean
LANGUAGE sql STABLE SET search_path = '' AS $$
    SELECT EXISTS (
        SELECT FROM public.submissions s JOIN public.hackathons h ON h.id = s.hackathon_id
            WHERE s.id = submission AND CASE
                WHEN s.released_at IS NOT NULL THEN s.released_at <= now() - interval '180 days'
                ELSE h.submission_deadline <= now() - interval '180 days'
                    AND coalesce(s.submitted_at, s.created_at) <= now() - interval '180 days'
            END)
$$;
"""

# Once submitted, only the state moves on. Both times are set here: a release dated back would let
# the text be deleted at once, and the time of deletion is the proof that it happened. A CHECK
# makes sure that all of the text goes. Afterwards nothing can be typed in again.
GUARD_SUBMISSION = """
CREATE FUNCTION guard_submission() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    may_change text[] := ARRAY['state', 'updated_at'];
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.state = 'DRAFT' THEN
            RETURN OLD;
        END IF;
    ELSIF NEW.raw_text_deleted_at IS DISTINCT FROM OLD.raw_text_deleted_at THEN
        NEW.raw_text_deleted_at := now();
        may_change := ARRAY[
            'updated_at', 'raw_text_deleted_at', 'abstract', 'alignment', 'technologies',
            'github_url', 'demo_url'];
        IF OLD.raw_text_deleted_at IS NULL AND public.submission_text_is_due(OLD.id)
            AND to_jsonb(NEW) - may_change = to_jsonb(OLD) - may_change
        THEN
            RETURN NEW;
        END IF;
    ELSIF OLD.state = 'DRAFT' THEN
        IF OLD.raw_text_deleted_at IS NULL THEN
            RETURN NEW;
        END IF;
    ELSE
        IF NEW.state = 'RELEASED' AND OLD.state <> 'RELEASED' THEN
            NEW.released_at := now();
            may_change := may_change || 'released_at'::text;
        END IF;
        IF to_jsonb(NEW) - may_change = to_jsonb(OLD) - may_change THEN
            RETURN NEW;
        END IF;
    END IF;
    RAISE EXCEPTION 'submission % is locked', OLD.id USING ERRCODE = 'restrict_violation';
END
$$;
"""

# FOR SHARE waits for a submission that is being locked, and then sees the result.
GUARD_SUBMISSION_FILES = """
CREATE FUNCTION guard_submission_files() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    parent uuid;
    is_open boolean;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.storage_path IS NULL
        AND to_jsonb(NEW) - ARRAY['storage_path', 'original_name']
            = to_jsonb(OLD) - ARRAY['storage_path', 'original_name']
        AND public.submission_text_is_due(OLD.submission_id)
    THEN
        RETURN NEW;
    END IF;
    FOR parent IN
        SELECT DISTINCT s FROM unnest(ARRAY[OLD.submission_id, NEW.submission_id]) AS s
            WHERE s IS NOT NULL ORDER BY s
    LOOP
        SELECT state = 'DRAFT' AND raw_text_deleted_at IS NULL INTO is_open
            FROM public.submissions WHERE id = parent FOR SHARE;
        IF is_open IS NOT TRUE THEN
            RAISE EXCEPTION 'submission % is locked', parent USING ERRCODE = 'restrict_violation';
        END IF;
    END LOOP;
    IF TG_OP <> 'DELETE' AND NEW.storage_path IS NULL THEN
        RAISE EXCEPTION 'a row in submission_files has no file'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN COALESCE(NEW, OLD);
END
$$;
"""

# The hash stays, so a copy of the package could still be checked against it.
GUARD_PACKAGE = """
CREATE FUNCTION guard_package() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.package_json IS NULL THEN
            RAISE EXCEPTION 'a new row in evaluation_packages has no package'
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    ELSIF NEW.package_json IS NULL
        AND to_jsonb(NEW) - 'package_json' = to_jsonb(OLD) - 'package_json'
        AND public.submission_text_is_due(OLD.submission_id)
    THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'table evaluation_packages is append-only until its text is due for deletion'
        USING ERRCODE = 'restrict_violation';
END
$$;
"""

# A job uses the rubric that was approved when it started, and one package. A second package would be
# a second chance (BR-09). FOR SHARE keeps the rubric approved until the job is stored. The package
# and the problems of the evidence are written once. A job becomes final without a judge only if two
# valid outputs and the decision are already stored and no evidence is missing (FR-11, DEC-79).
GUARD_JOB = """
CREATE FUNCTION guard_job() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    may_change text[] := ARRAY[
        'state', 'recoveries', 'cost', 'postponements', 'not_before', 'locked_until', 'locked_by',
        'updated_at'];
BEGIN
    IF TG_OP = 'INSERT' THEN
        PERFORM FROM public.rubrics r
            JOIN public.submissions s ON s.hackathon_id = r.hackathon_id
            WHERE r.id = NEW.rubric_id AND s.id = NEW.submission_id AND r.state = 'APPROVED'
            FOR SHARE OF r;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'a job needs the approved rubric of its hackathon'
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.state = 'PENDING' AND OLD.package_id IS NULL AND OLD.issues = '[]' THEN
        may_change := may_change || ARRAY['package_id', 'issues'];
    END IF;
    IF NEW.state = 'AUTO_FINALIZED' AND OLD.state = 'PENDING' AND NOT (
        NEW.package_id IS NOT NULL AND NEW.issues = '[]'
        AND EXISTS (
            SELECT FROM public.verification_results
                WHERE job_id = OLD.id AND decision = 'AUTO_FINALIZED')
        AND 2 = (
            SELECT count(*) FROM public.evaluations
                WHERE job_id = OLD.id AND validation_status = 'VALID'))
    THEN
        RAISE EXCEPTION 'job % is final only with two valid outputs, a decision and all evidence',
            OLD.id USING ERRCODE = 'restrict_violation';
    END IF;
    IF to_jsonb(NEW) - may_change = to_jsonb(OLD) - may_change THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'job % cannot be changed this way', OLD.id USING ERRCODE = 'restrict_violation';
END
$$;
"""

# Every team is scored on the same task, so it is fixed once a team has submitted. The budget and
# the deadline can still change.
GUARD_HACKATHON = """
CREATE FUNCTION guard_hackathon() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    IF NEW.spot_check_drawn_at IS DISTINCT FROM OLD.spot_check_drawn_at
        AND OLD.spot_check_drawn_at IS NOT NULL
    THEN
        RAISE EXCEPTION 'the spot check of hackathon % is drawn once', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state NOT IN ('DRAFT', 'PUBLISHED')
        AND (NEW.problem_statement, NEW.min_team_size, NEW.max_team_size, NEW.owner_id)
            IS DISTINCT FROM
            (OLD.problem_statement, OLD.min_team_size, OLD.max_team_size, OLD.owner_id)
        OR NEW.problem_statement <> OLD.problem_statement AND EXISTS (
            SELECT FROM public.submissions WHERE hackathon_id = OLD.id AND state <> 'DRAFT')
    THEN
        RAISE EXCEPTION 'the task of hackathon % is fixed', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END
$$;
"""

# The members' names were removed from the evidence, and the score is theirs. A person adds only
# the first member, when making the team; joining checks the code and the size without a person.
# FOR SHARE waits for a project that is being submitted. SECURITY DEFINER, so that the project is
# always found.
GUARD_TEAM_MEMBERS = """
CREATE FUNCTION guard_team_members() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    team uuid := COALESCE(NEW.team_id, OLD.team_id);
    project_state text;
BEGIN
    SELECT state INTO project_state FROM public.submissions WHERE team_id = team FOR SHARE;
    IF project_state <> 'DRAFT' THEN
        RAISE EXCEPTION 'team % has submitted its project', team
            USING ERRCODE = 'restrict_violation';
    ELSIF TG_OP = 'INSERT' AND public.current_person() IS NOT NULL
        AND EXISTS (SELECT FROM public.team_members WHERE team_id = team)
    THEN
        RAISE EXCEPTION 'this person may not join team % without its code', team
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN COALESCE(NEW, OLD);
END
$$;
"""

# Comparing whole rows means a column added later is protected without editing this function. The
# row is already locked here, so no criterion can change between the sum and the approval.
GUARD_RUBRIC = """
CREATE FUNCTION guard_rubric() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    total numeric;
BEGIN
    IF TG_OP = 'UPDATE' AND public.current_person() IS NOT NULL AND NOT (
        EXISTS (SELECT FROM public.hackathons
            WHERE id = OLD.hackathon_id AND owner_id = public.current_person())
        AND (NEW.approved_by IS NOT DISTINCT FROM OLD.approved_by
            OR NEW.approved_by = public.current_person()))
    THEN
        RAISE EXCEPTION 'this person may not change or approve rubric %', OLD.id
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'DELETE' THEN
        IF OLD.state = 'DRAFT' THEN
            RETURN OLD;
        END IF;
    ELSIF OLD.state = 'DRAFT' AND NEW.state = 'DRAFT' THEN
        RETURN NEW;
    ELSIF OLD.state = 'DRAFT' AND NEW.state = 'APPROVED' THEN
        SELECT COALESCE(sum(max_marks), 0) INTO total
            FROM public.rubric_criteria WHERE rubric_id = OLD.id;
        IF total <> 100 THEN
            RAISE EXCEPTION 'rubric % totals % marks, not exactly 100', OLD.id, total
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    ELSIF OLD.state = 'APPROVED' AND NEW.state = 'SUPERSEDED'
        AND to_jsonb(NEW) - 'state' = to_jsonb(OLD) - 'state'
    THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'rubric % is % and cannot be changed this way', OLD.id, OLD.state
        USING ERRCODE = 'restrict_violation';
END
$$;
"""

# Moving a criterion changes two rubrics, so both are checked. FOR SHARE waits for an approval
# that is still in progress and then sees its result. The fixed order prevents deadlocks.
GUARD_RUBRIC_CRITERIA = """
CREATE FUNCTION guard_rubric_criteria() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    parent uuid;
    parent_state text;
BEGIN
    FOR parent IN
        SELECT DISTINCT r FROM unnest(ARRAY[OLD.rubric_id, NEW.rubric_id]) AS r
            WHERE r IS NOT NULL ORDER BY r
    LOOP
        SELECT state INTO parent_state FROM public.rubrics WHERE id = parent FOR SHARE;
        IF parent_state IS DISTINCT FROM 'DRAFT' THEN
            RAISE EXCEPTION 'criteria of a % rubric cannot be changed', parent_state
                USING ERRCODE = 'restrict_violation';
        END IF;
    END LOOP;
    RETURN COALESCE(NEW, OLD);
END
$$;
"""

# The lock key and the genesis hash equal AUDIT_LOCK_KEY and GENESIS_HASH in app.audit (a test
# compares them). The application takes the same lock first, so this never waits twice.
GUARD_AUDIT_CHAIN = """
CREATE FUNCTION guard_audit_chain() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    head record;
BEGIN
    PERFORM pg_advisory_xact_lock(7238799094370889331);
    SELECT sequence, row_hash INTO head
        FROM public.audit_logs ORDER BY sequence DESC LIMIT 1;
    IF NEW.sequence <> COALESCE(head.sequence, 0) + 1
        OR NEW.previous_hash <> COALESCE(
            head.row_hash, '0000000000000000000000000000000000000000000000000000000000000000')
        OR NEW.row_hash <> encode(
            sha256(convert_to(NEW.previous_hash || NEW.event_json, 'UTF8')), 'hex')
    THEN
        RAISE EXCEPTION 'row % does not continue the audit chain', NEW.sequence
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END
$$;
"""

# Roles belong to the whole server, so the role may already exist. It cannot log in: a deployment
# creates a login user and makes it a member.
CREATE_APP_ROLE = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dual_lens_app') THEN
        CREATE ROLE dual_lens_app NOLOGIN;
    END IF;
END
$$;
"""

# Supabase grants its API roles ALL on every new table in public. This application never uses
# that API for tables, so no API role needs access. A plain Postgres has no such roles, hence
# the loop.
CLOSE_PUBLIC_API = """
DO $$
DECLARE
    api_role text;
BEGIN
    FOR api_role IN SELECT rolname FROM pg_roles
        WHERE rolname IN ('anon', 'authenticated', 'service_role')
    LOOP
        EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', api_role);
        EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM %I', api_role);
        EXECUTE format(
            'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM %I', api_role);
        EXECUTE format(
            'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM %I', api_role);
    END LOOP;
END
$$;
"""


def _asks(name: str, parameter: str, condition: str) -> str:
    """A question about the current person. The parameter is named as no column is: Postgres would
    silently prefer the column.
    """
    return f"""
CREATE FUNCTION {name}({parameter}) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$ SELECT {condition} $$;
"""


def _lists(name: str, query: str) -> str:
    """The IDs of all rows of one kind that the current person has to do with.

    A policy asks for the whole list, so Postgres works it out once for each query. Asking about
    every single row took half a minute with 3,000 submissions. SECURITY DEFINER, because the list
    depends on rows that the person cannot see.
    """
    return f"""
CREATE FUNCTION {name}() RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$ {query} $$;
"""


CURRENT_PERSON = """
CREATE FUNCTION current_person() RETURNS uuid LANGUAGE sql STABLE SET search_path = '' AS $$
    SELECT nullif(current_setting('app.person', true), '')::uuid
$$;
"""
# The order matters: each one uses only those before it.
RULES = {
    "holds": _asks(
        "holds",
        "asked_role text",
        "EXISTS (SELECT FROM public.user_roles "
        "WHERE user_id = public.current_person() AND role = asked_role)",
    ),
    "sees_all": _asks(
        "sees_all", "", "public.current_person() IS NULL OR public.holds('ADMINISTRATOR')"
    ),
    "my_teams": _lists(
        "my_teams",
        "SELECT team_id FROM public.team_members WHERE user_id = public.current_person()",
    ),
    "my_hackathons": _lists(
        "my_hackathons",
        "SELECT id FROM public.hackathons "
        "WHERE owner_id = public.current_person() AND public.holds('ORGANIZER')",
    ),
    "my_review_jobs": _lists(
        "my_review_jobs",
        "SELECT job_id FROM public.review_assignments "
        "WHERE judge_id = public.current_person() AND public.holds('JUDGE')",
    ),
    "my_reviews": _lists(
        "my_reviews",
        "SELECT submission_id FROM public.evaluation_jobs "
        "WHERE id IN (SELECT public.my_review_jobs())",
    ),
    "my_submissions": _lists(
        "my_submissions",
        "SELECT id FROM public.submissions WHERE team_id IN (SELECT public.my_teams())",
    ),
    "managed_submissions": _lists(
        "managed_submissions",
        "SELECT id FROM public.submissions WHERE hackathon_id IN (SELECT public.my_hackathons())",
    ),
    "managed_jobs": _lists(
        "managed_jobs",
        "SELECT id FROM public.evaluation_jobs "
        "WHERE submission_id IN (SELECT public.managed_submissions())",
    ),
    "managed_rubrics": _lists(
        "managed_rubrics",
        "SELECT id FROM public.rubrics WHERE hackathon_id IN (SELECT public.my_hackathons())",
    ),
    # For those who deal with a result. A team gets its score from the API, after the release.
    "may_see_result": _asks(
        "may_see_result",
        "asked_id uuid",
        "public.sees_all() OR EXISTS (SELECT FROM public.submissions WHERE id = asked_id "
        "AND (hackathon_id IN (SELECT public.my_hackathons()) "
        "OR id IN (SELECT public.my_reviews())))",
    ),
    "reviewed_submissions": _lists(
        "reviewed_submissions",
        "SELECT public.managed_submissions() UNION SELECT public.my_reviews()",
    ),
    # Those one takes part in or reviews. The open ones are for everyone.
    "my_events": _lists(
        "my_events",
        "SELECT hackathon_id FROM public.team_members WHERE user_id = public.current_person() "
        "UNION SELECT hackathon_id FROM public.submissions WHERE id IN (SELECT public.my_reviews())",
    ),
    "visible_jobs": _lists(
        "visible_jobs",
        "SELECT id FROM public.evaluation_jobs "
        "WHERE submission_id IN (SELECT public.reviewed_submissions())",
    ),
    "visible_evaluations": _lists(
        "visible_evaluations",
        "SELECT id FROM public.evaluations WHERE job_id IN (SELECT public.visible_jobs())",
    ),
    "visible_scores": _lists(
        "visible_scores",
        "SELECT id FROM public.criterion_scores "
        "WHERE evaluation_id IN (SELECT public.visible_evaluations())",
    ),
    # Oneself, the own team, and for an organizer the own teams and all judges.
    "visible_people": _lists(
        "visible_people",
        "SELECT public.current_person() UNION SELECT user_id FROM public.team_members "
        "WHERE team_id IN (SELECT public.my_teams()) "
        "OR hackathon_id IN (SELECT public.my_hackathons()) "
        "UNION SELECT user_id FROM public.user_roles "
        "WHERE role = 'JUDGE' AND public.holds('ORGANIZER')",
    ),
}
# The score that counts: the latest correction, else the judge's, else the one by the rule (FR-15).
CURRENT_SCORE = """
CREATE FUNCTION current_score(asked_id uuid) RETURNS numeric
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    SELECT coalesce(
        (SELECT new_score FROM public.corrections WHERE submission_id = asked_id
            ORDER BY corrected_at DESC LIMIT 1),
        r.final_score, v.final_score)
    FROM public.submissions s JOIN public.evaluation_jobs j ON j.submission_id = s.id
        LEFT JOIN public.manual_reviews r ON r.job_id = j.id
        LEFT JOIN public.verification_results v ON v.job_id = j.id
    WHERE s.id = asked_id AND public.may_see_result(asked_id)
$$;
"""
# What has to happen before a result can be released, or NULL. A result by the rule waits for the
# draw of the spot check, and if it was drawn, for the judge. If the judge disagrees, the organizer
# answers with a correction (FR-13).
RELEASE_WAITS_FOR = """
CREATE FUNCTION release_waits_for(asked_id uuid) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    SELECT CASE
        WHEN s.state IN ('DRAFT', 'SUBMITTED', 'UNDER_EVALUATION') THEN 'EVALUATION'
        WHEN s.state IN ('UNSUPPORTED', 'PENDING_HUMAN_REVIEW') THEN 'JUDGE'
        WHEN s.state <> 'AUTO_FINALIZED' THEN NULL
        WHEN h.spot_check_drawn_at IS NULL THEN 'SPOT_CHECK_DRAW'
        WHEN c.id IS NOT NULL AND c.outcome IS NULL THEN 'SPOT_CHECK'
        WHEN c.outcome = 'DISAGREES' AND NOT EXISTS (
            SELECT FROM public.corrections k
                WHERE k.submission_id = s.id AND k.corrected_at >= c.checked_at)
            THEN 'CORRECTION'
    END
    FROM public.submissions s
        JOIN public.hackathons h ON h.id = s.hackathon_id
        LEFT JOIN public.evaluation_jobs j ON j.submission_id = s.id
        LEFT JOIN public.spot_checks c ON c.job_id = j.id
    WHERE s.id = asked_id AND public.may_see_result(asked_id)
$$;
"""

# A judge decides once, about a job that waits for one. Only a project without any evidence can stay
# without a score (DEC-24).
GUARD_MANUAL_REVIEW = """
CREATE FUNCTION guard_manual_review() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    job_state text;
BEGIN
    SELECT state INTO job_state FROM public.evaluation_jobs WHERE id = NEW.job_id;
    IF job_state IS DISTINCT FROM 'SENT_FOR_REVIEW' THEN
        RAISE EXCEPTION 'job % is not waiting for a judge', NEW.job_id
            USING ERRCODE = 'restrict_violation';
    ELSIF NEW.final_score IS NULL AND NOT EXISTS (
        SELECT FROM public.verification_results
            WHERE job_id = NEW.job_id AND reasons ? 'UNSUPPORTED')
    THEN
        RAISE EXCEPTION 'job % may have evidence, so it needs a score', NEW.job_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    NEW.finalized_at := clock_timestamp();
    RETURN NEW;
END
$$;
"""
# Nobody judges in a hackathon they take part in (FR-14(c)), and nobody is replaced after deciding.
# FOR KEY SHARE waits for an administrator who is taking the role away.
GUARD_REVIEW_ASSIGNMENT = """
CREATE FUNCTION guard_review_assignment() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    IF public.current_person() IS NULL THEN
        RETURN COALESCE(NEW, OLD);
    END IF;
    IF TG_OP <> 'DELETE' THEN
        PERFORM FROM public.user_roles
            WHERE user_id = NEW.judge_id AND role = 'JUDGE' FOR KEY SHARE;
    END IF;
    IF NOT EXISTS (
        SELECT FROM public.evaluation_jobs j LEFT JOIN public.spot_checks c ON c.job_id = j.id
            WHERE j.id = COALESCE(NEW.job_id, OLD.job_id)
            AND (j.state = 'SENT_FOR_REVIEW' OR (c.id IS NOT NULL AND c.outcome IS NULL)))
    THEN
        RAISE EXCEPTION 'this job is not waiting for a judge' USING ERRCODE = 'restrict_violation';
    ELSIF TG_OP <> 'DELETE' AND (
        NOT EXISTS (
            SELECT FROM public.user_roles WHERE user_id = NEW.judge_id AND role = 'JUDGE')
        OR EXISTS (
            SELECT FROM public.evaluation_jobs j
                JOIN public.submissions s ON s.id = j.submission_id
                JOIN public.team_members m ON m.hackathon_id = s.hackathon_id
                WHERE j.id = NEW.job_id AND m.user_id = NEW.judge_id))
    THEN
        RAISE EXCEPTION 'this person may not judge this job' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN COALESCE(NEW, OLD);
END
$$;
"""
GUARD_SPOT_CHECK = """
CREATE FUNCTION guard_spot_check() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    may_change text[] := ARRAY['outcome', 'note', 'checked_by', 'checked_at'];
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.outcome IS NULL AND EXISTS (
            SELECT FROM public.evaluation_jobs WHERE id = NEW.job_id AND state = 'AUTO_FINALIZED')
        THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'only a result by the rule is drawn for a spot check'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.outcome IS NOT NULL OR NEW.outcome IS NULL
        OR to_jsonb(NEW) - may_change <> to_jsonb(OLD) - may_change
        OR NEW.checked_by <> coalesce(public.current_person(), NEW.checked_by)
    THEN
        RAISE EXCEPTION 'a spot check is answered once, by its judge'
            USING ERRCODE = 'restrict_violation';
    END IF;
    NEW.checked_at := clock_timestamp();
    RETURN NEW;
END
$$;
"""
# The latest change counts, so nobody may choose its time.
GUARD_CONFIG_CHANGE = """
CREATE FUNCTION guard_config_change() RETURNS trigger LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    NEW.changed_at := clock_timestamp();
    RETURN NEW;
END
$$;
"""
# A run that misses a target needs an exception with a reason, and only such a run may have one.
GUARD_BENCHMARK_APPROVAL = """
CREATE FUNCTION guard_benchmark_approval() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM public.benchmark_runs
        WHERE id = NEW.run_id AND meets_all = (NEW.justification IS NULL))
    THEN
        RAISE EXCEPTION 'benchmark run % cannot be approved this way', NEW.run_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    NEW.approved_at := clock_timestamp();
    RETURN NEW;
END
$$;
"""
# A brief exists only for a project that a judge decides. It comes after the result.
GUARD_JUDGE_BRIEF = """
CREATE FUNCTION guard_judge_brief() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM public.evaluation_jobs
        WHERE id = NEW.job_id AND state IN ('SENT_FOR_REVIEW', 'FINALIZED'))
    THEN
        RAISE EXCEPTION 'job % has no place for a brief', NEW.job_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END
$$;
"""
# Each correction names the score it replaces. The lock makes two at once wait for each other.
GUARD_CORRECTION = """
CREATE FUNCTION guard_correction() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    project record;
BEGIN
    SELECT state, team_id INTO project FROM public.submissions
        WHERE id = NEW.submission_id FOR NO KEY UPDATE;
    IF project.state NOT IN ('AUTO_FINALIZED', 'FINALIZED', 'RELEASED')
        OR NEW.previous_score IS DISTINCT FROM public.current_score(NEW.submission_id)
        OR EXISTS (SELECT FROM public.team_members
            WHERE team_id = project.team_id AND user_id = NEW.corrected_by)
    THEN
        RAISE EXCEPTION 'submission % cannot be corrected this way', NEW.submission_id
            USING ERRCODE = 'restrict_violation';
    END IF;
    NEW.corrected_at := clock_timestamp();
    RETURN NEW;
END
$$;
"""
# Adding to the log needs its last row, which people may not read.
AUDIT_HEAD = """
CREATE FUNCTION audit_head() RETURNS TABLE (last_sequence bigint, last_hash text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    SELECT sequence, row_hash FROM public.audit_logs ORDER BY sequence DESC LIMIT 1
$$;
"""

# Who may take which step. The state machine alone would let a team release its own result. A draft
# can change only while its hackathon is open (FR-02(b)), and the time of submitting is the real one.
# FOR SHARE waits for an organizer who is closing it; a student may not lock that row, which is why
# this is SECURITY DEFINER.
GUARD_SUBMISSION_BY_PERSON = """
CREATE FUNCTION guard_submission_by_person() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    is_allowed boolean := false;
BEGIN
    IF public.current_person() IS NULL THEN
        RETURN COALESCE(NEW, OLD);
    END IF;
    IF OLD.state = 'DRAFT' THEN
        SELECT state = 'PUBLISHED' AND submission_deadline >= clock_timestamp() INTO is_allowed
            FROM public.hackathons WHERE id = OLD.hackathon_id FOR SHARE;
        is_allowed := is_allowed AND OLD.team_id IN (SELECT public.my_teams());
        IF is_allowed AND TG_OP = 'UPDATE' AND NEW.state = 'SUBMITTED' THEN
            SELECT starts_at <= clock_timestamp() AND min_team_size <= (
                SELECT count(*) FROM public.team_members WHERE team_id = OLD.team_id)
                INTO is_allowed FROM public.hackathons WHERE id = OLD.hackathon_id;
            NEW.submitted_at := clock_timestamp();
            NEW.consent_at := NEW.submitted_at;
        END IF;
    ELSIF TG_OP = 'UPDATE' AND (
        (OLD.state = 'SUBMITTED' AND NEW.state = 'UNDER_EVALUATION')
        OR (OLD.state <> 'RELEASED' AND NEW.state = 'RELEASED'
            AND public.release_waits_for(OLD.id) IS NULL))
    THEN
        is_allowed := public.holds('ADMINISTRATOR')
            OR OLD.hackathon_id IN (SELECT public.my_hackathons());
    ELSIF TG_OP = 'UPDATE' AND OLD.state = 'PENDING_HUMAN_REVIEW' AND NEW.state = 'FINALIZED' THEN
        is_allowed := OLD.id IN (SELECT public.my_reviews()) AND EXISTS (
            SELECT FROM public.manual_reviews r JOIN public.evaluation_jobs j ON j.id = r.job_id
                WHERE j.submission_id = OLD.id AND r.judge_id = public.current_person());
    END IF;
    IF is_allowed THEN
        RETURN COALESCE(NEW, OLD);
    END IF;
    RAISE EXCEPTION 'this person may not change submission % this way', OLD.id
        USING ERRCODE = 'insufficient_privilege';
END
$$;
"""
# An organizer starts a job and a judge finishes it, after storing the decision. Everything else is
# the worker's.
GUARD_JOB_BY_PERSON = """
CREATE FUNCTION guard_job_by_person() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    may_change text[] := ARRAY['state', 'updated_at'];
BEGIN
    IF public.current_person() IS NULL THEN
        RETURN NEW;
    ELSIF TG_OP = 'INSERT' THEN
        IF NEW.package_id IS NULL AND NEW.issues = '[]' AND NEW.cost = 0 AND NEW.recoveries = 0
            AND NEW.postponements = 0 AND NEW.not_before IS NULL AND NEW.locked_by IS NULL
        THEN
            RETURN NEW;
        END IF;
    ELSIF OLD.state = 'SENT_FOR_REVIEW' AND NEW.state = 'FINALIZED'
        AND OLD.id IN (SELECT public.my_review_jobs())
        AND EXISTS (SELECT FROM public.manual_reviews
            WHERE job_id = OLD.id AND judge_id = public.current_person())
        AND to_jsonb(NEW) - may_change = to_jsonb(OLD) - may_change
    THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'this person may not change job % this way', NEW.id
        USING ERRCODE = 'insufficient_privilege';
END
$$;
"""

ME = "public.current_person()"
SEEN_HACKATHON = "hackathon_id IN (SELECT id FROM public.hackathons)"  # by the rules of that table


def _in(column: str, *lists: str) -> str:
    return " OR ".join(f"{column} IN (SELECT public.{name}())" for name in lists)


# For each table: the rows a person sees, may add, and may change or delete (the same as adding if
# it is left out). ``sees_all`` is added to each. They look at the row's own columns, because a new
# row is not yet in any list. A table that is missing here cannot be reached for a person.
PERSONAL: dict[str, tuple[str, ...]] = {
    "users": (_in("id", "visible_people"), f"id = {ME}"),
    "user_profiles": (_in("user_id", "visible_people"), f"user_id = {ME}"),
    # Registering adds the own role Student. Everything else is for administrators.
    "user_roles": (
        _in("user_id", "visible_people"),
        f"user_id = {ME} AND role = 'STUDENT' AND granted_by IS NULL",
        "false",
    ),
    "hackathons": (
        f"state = 'PUBLISHED' OR owner_id = {ME} OR {_in('id', 'my_events')}",
        f"owner_id = {ME} AND public.holds('ORGANIZER')",
    ),
    "teams": (
        f"created_by = {ME} OR {_in('id', 'my_teams')} OR {_in('hackathon_id', 'my_hackathons')}",
        f"created_by = {ME} AND EXISTS (SELECT FROM public.hackathons h "
        "WHERE h.id = hackathon_id AND h.state = 'PUBLISHED' "
        f"AND h.submission_deadline >= now() AND h.owner_id <> {ME})",
        f"created_by = {ME} OR {_in('hackathon_id', 'my_hackathons')}",
    ),
    # Others join with the code of the team, which needs a step of its own (slice 4.10).
    "team_members": (
        f"user_id = {ME} OR {_in('team_id', 'my_teams')} OR {_in('hackathon_id', 'my_hackathons')}",
        f"user_id = {ME} AND EXISTS (SELECT FROM public.teams t "
        f"WHERE t.id = team_id AND t.created_by = {ME})",
        f"user_id = {ME} OR {_in('hackathon_id', 'my_hackathons')}",
    ),
    "rubrics": (
        f"{_in('hackathon_id', 'my_hackathons')} OR state <> 'DRAFT' AND {SEEN_HACKATHON}",
        _in("hackathon_id", "my_hackathons"),
    ),
    "rubric_criteria": (
        "rubric_id IN (SELECT id FROM public.rubrics)",
        _in("rubric_id", "managed_rubrics"),
    ),
    "submissions": (
        f"{_in('team_id', 'my_teams')} OR {_in('hackathon_id', 'my_hackathons')} "
        f"OR {_in('id', 'my_reviews')}",
        _in("team_id", "my_teams"),
        f"{_in('team_id', 'my_teams')} OR {_in('hackathon_id', 'my_hackathons')} "
        f"OR {_in('id', 'my_reviews')}",
    ),
    "submission_files": (
        _in("submission_id", "my_submissions", "reviewed_submissions"),
        _in("submission_id", "my_submissions"),
    ),
    "evaluation_packages": (_in("submission_id", "reviewed_submissions"), "false"),
    "evaluation_jobs": (
        _in("submission_id", "reviewed_submissions"),
        _in("submission_id", "managed_submissions"),
        _in("submission_id", "reviewed_submissions"),
    ),
    "evaluations": (_in("job_id", "visible_jobs"), "false"),
    "criterion_scores": (_in("evaluation_id", "visible_evaluations"), "false"),
    "evidence_references": (_in("criterion_score_id", "visible_scores"), "false"),
    "verification_results": (_in("job_id", "visible_jobs"), "false"),
    # Judges see only a brief that passed. Organizers see each one, because each one has cost.
    "judge_briefs": (
        f"{_in('job_id', 'managed_jobs')} OR status = 'READY' AND {_in('job_id', 'visible_jobs')}",
        "false",
    ),
    "manual_reviews": (
        _in("job_id", "visible_jobs"),
        f"judge_id = {ME} AND {_in('job_id', 'my_review_jobs')}",
    ),
    "review_assignments": (
        f"judge_id = {ME} OR {_in('job_id', 'managed_jobs')}",
        _in("job_id", "managed_jobs"),
    ),
    "corrections": (
        _in("submission_id", "reviewed_submissions"),
        f"corrected_by = {ME} AND {_in('submission_id', 'managed_submissions')}",
    ),
    # The organizer draws them, and only the judge answers.
    "spot_checks": (
        _in("job_id", "managed_jobs", "my_review_jobs"),
        _in("job_id", "managed_jobs"),
        _in("job_id", "my_review_jobs"),
    ),
    "notification_outbox": ("false", _in("recipient_id", "visible_people"), "false"),
    "audit_logs": ("false", "true"),
    # Drawing the spot check needs the present settings, which depend on an approved run.
    "benchmark_runs": ("(SELECT public.holds('ORGANIZER'))", "false"),
    "benchmark_approvals": (
        "(SELECT public.holds('ORGANIZER'))",
        f"approved_by = {ME} AND (SELECT public.holds('ADMINISTRATOR'))",
    ),
    # Drawing the spot check needs the present share.
    "config_changes": ("(SELECT public.holds('ORGANIZER'))", "false"),
}

FUNCTIONS = {
    "forbid_change": FORBID_CHANGE,
    "guard_state": GUARD_STATE,
    "submission_text_is_due": TEXT_IS_DUE,
    "guard_hackathon": GUARD_HACKATHON,
    "guard_team_members": GUARD_TEAM_MEMBERS,
    "guard_rubric": GUARD_RUBRIC,
    "guard_rubric_criteria": GUARD_RUBRIC_CRITERIA,
    "guard_submission": GUARD_SUBMISSION,
    "guard_submission_files": GUARD_SUBMISSION_FILES,
    "guard_package": GUARD_PACKAGE,
    "guard_job": GUARD_JOB,
    "guard_audit_chain": GUARD_AUDIT_CHAIN,
    "audit_head": AUDIT_HEAD,
    "current_person": CURRENT_PERSON,
    **RULES,
    "current_score": CURRENT_SCORE,
    "release_waits_for": RELEASE_WAITS_FOR,
    "guard_manual_review": GUARD_MANUAL_REVIEW,
    "guard_review_assignment": GUARD_REVIEW_ASSIGNMENT,
    "guard_spot_check": GUARD_SPOT_CHECK,
    "guard_correction": GUARD_CORRECTION,
    "guard_config_change": GUARD_CONFIG_CHANGE,
    "guard_benchmark_approval": GUARD_BENCHMARK_APPROVAL,
    "guard_judge_brief": GUARD_JUDGE_BRIEF,
    "guard_submission_by_person": GUARD_SUBMISSION_BY_PERSON,
    "guard_job_by_person": GUARD_JOB_BY_PERSON,
}


# The application calls these itself. The others run as triggers.
CALLED_DIRECTLY = (
    "submission_text_is_due",
    "audit_head",
    "current_person",
    "current_score",
    "release_waits_for",
    *RULES,
)


def _trigger(
    name: str, when: str, table: str, function: str, *args: str, each: str = "ROW"
) -> None:
    given = ", ".join(f"'{arg}'" for arg in args)
    op.execute(
        f"CREATE TRIGGER {name} {when} ON {table} "
        f"FOR EACH {each} EXECUTE FUNCTION {function}({given})"
    )
    op.execute(f"ALTER TABLE {table} ENABLE ALWAYS TRIGGER {name}")


def _create_triggers() -> None:
    for function in FUNCTIONS.values():
        op.execute(function)
    for table in APPEND_ONLY:
        when = "BEFORE DELETE" if table == "evaluation_packages" else "BEFORE UPDATE OR DELETE"
        _trigger(f"{table}_append_only", when, table, "forbid_change")
    _trigger(
        "evaluation_packages_text",
        "BEFORE INSERT OR UPDATE",
        "evaluation_packages",
        "guard_package",
    )
    for table, moves in MOVES.items():
        _trigger(f"{table}_state", "BEFORE INSERT OR UPDATE", table, "guard_state", *moves)
    # A deleted job would make room for a second evaluation (BR-09).
    _trigger("evaluation_jobs_no_delete", "BEFORE DELETE", "evaluation_jobs", "forbid_change")
    _trigger("evaluation_jobs_usage", "BEFORE INSERT OR UPDATE", "evaluation_jobs", "guard_job")
    _trigger("submissions_lock", "BEFORE UPDATE OR DELETE", "submissions", "guard_submission")
    _trigger(
        "submission_files_lock",
        "BEFORE INSERT OR UPDATE OR DELETE",
        "submission_files",
        "guard_submission_files",
    )
    for table in (*APPEND_ONLY, "rubrics", "rubric_criteria"):
        _trigger(
            f"{table}_no_truncate", "BEFORE TRUNCATE", table, "forbid_change", each="STATEMENT"
        )
    _trigger(
        "rubrics_immutable_once_approved", "BEFORE UPDATE OR DELETE", "rubrics", "guard_rubric"
    )
    _trigger(
        "rubric_criteria_immutable_once_approved",
        "BEFORE INSERT OR UPDATE OR DELETE",
        "rubric_criteria",
        "guard_rubric_criteria",
    )
    # Names that come first: who asks is checked before what is asked.
    _trigger(
        "submissions_by_person",
        "BEFORE UPDATE OR DELETE",
        "submissions",
        "guard_submission_by_person",
    )
    _trigger(
        "evaluation_jobs_by_person",
        "BEFORE INSERT OR UPDATE",
        "evaluation_jobs",
        "guard_job_by_person",
    )
    _trigger("manual_reviews_once", "BEFORE INSERT", "manual_reviews", "guard_manual_review")
    _trigger(
        "review_assignments_fair",
        "BEFORE INSERT OR UPDATE OR DELETE",
        "review_assignments",
        "guard_review_assignment",
    )
    _trigger("spot_checks_once", "BEFORE INSERT OR UPDATE", "spot_checks", "guard_spot_check")
    _trigger("config_changes_now", "BEFORE INSERT", "config_changes", "guard_config_change")
    _trigger(
        "benchmark_approvals_fit",
        "BEFORE INSERT",
        "benchmark_approvals",
        "guard_benchmark_approval",
    )
    _trigger("judge_briefs_after_the_result", "BEFORE INSERT", "judge_briefs", "guard_judge_brief")
    _trigger("spot_checks_no_delete", "BEFORE DELETE", "spot_checks", "forbid_change")
    _trigger("corrections_in_order", "BEFORE INSERT", "corrections", "guard_correction")
    _trigger("hackathons_task", "BEFORE UPDATE", "hackathons", "guard_hackathon")
    _trigger("team_members_fixed", "BEFORE INSERT OR DELETE", "team_members", "guard_team_members")
    _trigger("audit_logs_continue_chain", "BEFORE INSERT", "audit_logs", "guard_audit_chain")


def _personal_policies(table: str) -> None:
    sees, adds, *rest = PERSONAL[table]
    sees, adds, changes = (
        f"(SELECT public.sees_all()) OR ({rule})" for rule in (sees, adds, *(rest or [adds]))
    )
    for action, rule in (
        ("SELECT", f"USING ({sees})"),
        ("INSERT", f"WITH CHECK ({adds})"),
        ("UPDATE", f"USING ({changes}) WITH CHECK ({changes})"),
        ("DELETE", f"USING ({changes})"),
    ):
        name = f"{table}_{action.lower()}"
        op.execute(f"CREATE POLICY {name} ON {table} FOR {action} TO dual_lens_app {rule}")


def _set_access() -> None:
    op.execute(CREATE_APP_ROLE)
    op.execute("GRANT USAGE ON SCHEMA public TO dual_lens_app")
    op.execute("ALTER TABLE alembic_version ENABLE ROW LEVEL SECURITY")
    for table in (*APPEND_ONLY, *MUTABLE):
        rights = "SELECT, INSERT"
        if table in MUTABLE:
            # Moving a membership would be a way into any team without its code. Nothing else
            # about a team ever changes either.
            rights += ", DELETE" if table in {"teams", "team_members"} else ", UPDATE, DELETE"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"GRANT {rights} ON {table} TO dual_lens_app")
        _personal_policies(table)
    # Its trigger allows one change only: deleting the text when it is due.
    op.execute("GRANT UPDATE (package_json) ON evaluation_packages TO dual_lens_app")
    # Postgres lets everyone call a new function, and Supabase offers it over its API.
    for function in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")
    for function in CALLED_DIRECTLY:
        op.execute(f"GRANT EXECUTE ON FUNCTION {function} TO dual_lens_app")
    op.execute(CLOSE_PUBLIC_API)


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
        sa.UniqueConstraint("previous_hash", name=op.f("uq_audit_logs_previous_hash")),
        sa.UniqueConstraint("row_hash", name=op.f("uq_audit_logs_row_hash")),
    )
    op.create_table(
        "benchmark_runs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("model_a", sa.Text(), nullable=False),
        sa.Column("model_b", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("gold_set", sa.Text(), nullable=False),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("meets_all", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "gold_set ~ '^[0-9a-f]{64}$'", name=op.f("ck_benchmark_runs_gold_set_is_sha256")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_runs")),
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
    )
    op.create_index(
        "uq_users_email_lower", "users", [sa.literal_column("lower(email)")], unique=True
    )
    op.create_table(
        "benchmark_approvals",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("approved_by", sa.Uuid(), nullable=False),
        sa.Column("justification", sa.Text(), nullable=True),
        sa.Column(
            "approved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(btrim(justification, E' \\t\\r\\n')) >= 30",
            name=op.f("ck_benchmark_approvals_justification_min_length"),
        ),
        sa.ForeignKeyConstraint(
            ["approved_by"],
            ["users.id"],
            name=op.f("fk_benchmark_approvals_approved_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["benchmark_runs.id"],
            name=op.f("fk_benchmark_approvals_run_id_benchmark_runs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_approvals")),
        sa.UniqueConstraint("run_id", name=op.f("uq_benchmark_approvals_run_id")),
    )
    op.create_index(
        op.f("ix_benchmark_approvals_approved_by"),
        "benchmark_approvals",
        ["approved_by"],
        unique=False,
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
        sa.CheckConstraint(
            "key IN ('auto_finalization_enabled', 'criterion_gap_limit', 'spot_check_share', 'llm_max_attempts', 'quote_check_enabled', 'weak_evidence_check_enabled', 'cut_off_marks', 'advisor_enabled')",
            name=op.f("ck_config_changes_key_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["changed_by"],
            ["users.id"],
            name=op.f("fk_config_changes_changed_by_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_config_changes")),
    )
    op.create_index(
        op.f("ix_config_changes_changed_by"), "config_changes", ["changed_by"], unique=False
    )
    op.create_table(
        "hackathons",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("problem_statement", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.Text(), server_default="DRAFT", nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submission_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("min_team_size", sa.Integer(), server_default="1", nullable=False),
        sa.Column("max_team_size", sa.Integer(), server_default="4", nullable=False),
        sa.Column("budget_cap", sa.Numeric(precision=14, scale=6), nullable=True),
        sa.Column("spot_check_drawn_at", sa.DateTime(timezone=True), nullable=True),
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
            "budget_cap >= 0 AND budget_cap < 'Infinity'::numeric",
            name=op.f("ck_hackathons_budget_cap_range"),
        ),
        sa.CheckConstraint(
            "state = 'DRAFT' OR (starts_at IS NOT NULL AND submission_deadline IS NOT NULL)",
            name=op.f("ck_hackathons_published_with_dates"),
        ),
        sa.CheckConstraint(
            "state IN ('DRAFT', 'PUBLISHED', 'SUBMISSIONS_CLOSED', 'EVALUATION', 'COMPLETED')",
            name=op.f("ck_hackathons_state_valid"),
        ),
        sa.CheckConstraint(
            "min_team_size >= 1 AND max_team_size >= min_team_size",
            name=op.f("ck_hackathons_team_size"),
        ),
        sa.CheckConstraint(
            "submission_deadline > starts_at", name=op.f("ck_hackathons_deadline_after_start")
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name=op.f("fk_hackathons_owner_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hackathons")),
    )
    op.create_index(op.f("ix_hackathons_owner_id"), "hackathons", ["owner_id"], unique=False)
    op.create_table(
        "notification_outbox",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("recipient_id", sa.Uuid(), nullable=False),
        sa.Column("template", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), server_default="PENDING", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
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
            ["recipient_id"],
            ["users.id"],
            name=op.f("fk_notification_outbox_recipient_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notification_outbox")),
    )
    op.create_index(
        "ix_notification_outbox_pending",
        "notification_outbox",
        ["next_attempt_at", "id"],
        unique=False,
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.create_index(
        op.f("ix_notification_outbox_recipient_id"),
        "notification_outbox",
        ["recipient_id"],
        unique=False,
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
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_profiles_user_id_users"),
            ondelete="CASCADE",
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
            ["granted_by"],
            ["users.id"],
            name=op.f("fk_user_roles_granted_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_user_roles_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", "role", name=op.f("pk_user_roles")),
    )
    op.create_index(op.f("ix_user_roles_granted_by"), "user_roles", ["granted_by"], unique=False)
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
            ["approved_by"],
            ["users.id"],
            name=op.f("fk_rubrics_approved_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hackathon_id"],
            ["hackathons.id"],
            name=op.f("fk_rubrics_hackathon_id_hackathons"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rubrics")),
        sa.UniqueConstraint(
            "hackathon_id", "version", name=op.f("uq_rubrics_hackathon_id_version")
        ),
    )
    op.create_index(op.f("ix_rubrics_approved_by"), "rubrics", ["approved_by"], unique=False)
    op.create_index(
        "uq_rubrics_one_approved",
        "rubrics",
        ["hackathon_id"],
        unique=True,
        postgresql_where=sa.text("state = 'APPROVED'"),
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
            ["created_by"],
            ["users.id"],
            name=op.f("fk_teams_created_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hackathon_id"],
            ["hackathons.id"],
            name=op.f("fk_teams_hackathon_id_hackathons"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teams")),
        sa.UniqueConstraint("id", "hackathon_id", name=op.f("uq_teams_id_hackathon_id")),
        sa.UniqueConstraint("join_code", name=op.f("uq_teams_join_code")),
    )
    op.create_index(op.f("ix_teams_created_by"), "teams", ["created_by"], unique=False)
    op.create_index(
        "uq_teams_name_lower",
        "teams",
        ["hackathon_id", sa.literal_column("lower(name)")],
        unique=True,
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
        sa.CheckConstraint(
            "max_marks > 0 AND max_marks <= 100", name=op.f("ck_rubric_criteria_max_marks_range")
        ),
        sa.ForeignKeyConstraint(
            ["rubric_id"],
            ["rubrics.id"],
            name=op.f("fk_rubric_criteria_rubric_id_rubrics"),
            ondelete="RESTRICT",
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
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("abstract", sa.Text(), nullable=True),
        sa.Column("alignment", sa.Text(), nullable=True),
        sa.Column("technologies", sa.Text(), nullable=True),
        sa.Column("github_url", sa.Text(), nullable=True),
        sa.Column("demo_url", sa.Text(), nullable=True),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_text_deleted_at", sa.DateTime(timezone=True), nullable=True),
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
            "(state = 'RELEASED') = (released_at IS NOT NULL)",
            name=op.f("ck_submissions_released_with_its_time"),
        ),
        sa.CheckConstraint(
            "demo_url ~ '^https://[^/[:space:]]'", name=op.f("ck_submissions_demo_url_https")
        ),
        sa.CheckConstraint(
            "github_url ~ '^https://[^/[:space:]]'", name=op.f("ck_submissions_github_url_https")
        ),
        sa.CheckConstraint(
            "state = 'DRAFT' OR (btrim(coalesce(title, ''), E' \\t\\r\\n') <> '' AND (raw_text_deleted_at IS NOT NULL OR (btrim(coalesce(abstract, ''), E' \\t\\r\\n') <> '' AND btrim(coalesce(alignment, ''), E' \\t\\r\\n') <> '' AND btrim(coalesce(technologies, ''), E' \\t\\r\\n') <> '')))",
            name=op.f("ck_submissions_submitted_with_details"),
        ),
        sa.CheckConstraint(
            "state = 'DRAFT' OR (submitted_at IS NOT NULL AND consent_at IS NOT NULL)",
            name=op.f("ck_submissions_submitted_with_consent"),
        ),
        sa.CheckConstraint(
            "state IN ('DRAFT', 'SUBMITTED', 'UNDER_EVALUATION', 'AUTO_FINALIZED', 'PENDING_HUMAN_REVIEW', 'UNSUPPORTED', 'FINALIZED', 'RELEASED')",
            name=op.f("ck_submissions_state_valid"),
        ),
        sa.CheckConstraint(
            "raw_text_deleted_at IS NULL OR (abstract IS NULL AND alignment IS NULL AND technologies IS NULL AND github_url IS NULL AND demo_url IS NULL)",
            name=op.f("ck_submissions_text_is_deleted_completely"),
        ),
        sa.ForeignKeyConstraint(
            ["hackathon_id"],
            ["hackathons.id"],
            name=op.f("fk_submissions_hackathon_id_hackathons"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["team_id", "hackathon_id"],
            ["teams.id", "teams.hackathon_id"],
            name=op.f("fk_submissions_team_id_hackathon_id_teams"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_submissions")),
        sa.UniqueConstraint("team_id", name=op.f("uq_submissions_team_id")),
    )
    op.create_index(
        op.f("ix_submissions_hackathon_id_state"),
        "submissions",
        ["hackathon_id", "state"],
        unique=False,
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
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_team_members_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("team_id", "user_id", name=op.f("pk_team_members")),
        sa.UniqueConstraint(
            "hackathon_id", "user_id", name=op.f("uq_team_members_hackathon_id_user_id")
        ),
    )
    op.create_index(
        op.f("ix_team_members_user_id_team_id"),
        "team_members",
        ["user_id", "team_id"],
        unique=False,
    )
    op.create_table(
        "corrections",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("previous_score", sa.Numeric(), nullable=True),
        sa.Column("new_score", sa.Numeric(), nullable=False),
        sa.Column("justification", sa.Text(), nullable=False),
        sa.Column("corrected_by", sa.Uuid(), nullable=False),
        sa.Column(
            "corrected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(btrim(justification, E' \\t\\r\\n')) >= 30",
            name=op.f("ck_corrections_justification_min_length"),
        ),
        sa.CheckConstraint(
            "new_score = round(new_score, 1)", name=op.f("ck_corrections_new_score_one_decimal")
        ),
        sa.CheckConstraint(
            "new_score BETWEEN 0 AND 100", name=op.f("ck_corrections_new_score_range")
        ),
        sa.CheckConstraint(
            "previous_score = round(previous_score, 1)",
            name=op.f("ck_corrections_previous_score_one_decimal"),
        ),
        sa.CheckConstraint(
            "previous_score BETWEEN 0 AND 100", name=op.f("ck_corrections_previous_score_range")
        ),
        sa.ForeignKeyConstraint(
            ["corrected_by"],
            ["users.id"],
            name=op.f("fk_corrections_corrected_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["submissions.id"],
            name=op.f("fk_corrections_submission_id_submissions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_corrections")),
    )
    op.create_index(
        op.f("ix_corrections_corrected_by"), "corrections", ["corrected_by"], unique=False
    )
    op.create_index(
        op.f("ix_corrections_submission_id_corrected_at"),
        "corrections",
        ["submission_id", "corrected_at"],
        unique=False,
    )
    op.create_table(
        "evaluation_packages",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("rubric_id", sa.Uuid(), nullable=False),
        sa.Column("package_hash", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("package_json", sa.Text(), nullable=True),
        sa.Column("hidden_characters", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "redactions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "package_hash = 'sha256:' || encode(sha256(convert_to(package_json, 'UTF8')), 'hex')",
            name=op.f("ck_evaluation_packages_hash_matches_package"),
        ),
        sa.ForeignKeyConstraint(
            ["rubric_id"],
            ["rubrics.id"],
            name=op.f("fk_evaluation_packages_rubric_id_rubrics"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["submissions.id"],
            name=op.f("fk_evaluation_packages_submission_id_submissions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evaluation_packages")),
        sa.UniqueConstraint(
            "id",
            "submission_id",
            "rubric_id",
            name=op.f("uq_evaluation_packages_id_submission_id_rubric_id"),
        ),
        sa.UniqueConstraint("submission_id", name=op.f("uq_evaluation_packages_submission_id")),
    )
    op.create_index(
        op.f("ix_evaluation_packages_rubric_id"), "evaluation_packages", ["rubric_id"], unique=False
    )
    op.create_table(
        "submission_files",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=True),
        sa.Column("original_name", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('PDF', 'DOCX', 'PPTX', 'MARKDOWN')",
            name=op.f("ck_submission_files_kind_valid"),
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_submission_files_sha256_format")
        ),
        sa.CheckConstraint(
            "(storage_path IS NULL) = (original_name IS NULL)",
            name=op.f("ck_submission_files_file_is_deleted_completely"),
        ),
        sa.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760", name=op.f("ck_submission_files_size_limit")
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["submissions.id"],
            name=op.f("fk_submission_files_submission_id_submissions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_submission_files")),
    )
    op.create_index(
        op.f("ix_submission_files_submission_id"),
        "submission_files",
        ["submission_id"],
        unique=False,
    )
    op.create_table(
        "evaluation_jobs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("rubric_id", sa.Uuid(), nullable=False),
        sa.Column("package_id", sa.Uuid(), nullable=True),
        sa.Column(
            "issues", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), server_default="PENDING", nullable=False),
        sa.Column("recoveries", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cost", sa.Numeric(), server_default="0", nullable=True),
        sa.Column("postponements", sa.Integer(), server_default="0", nullable=False),
        sa.Column("not_before", sa.DateTime(timezone=True), nullable=True),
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
            "cost >= 0 AND cost < 'Infinity'::numeric", name=op.f("ck_evaluation_jobs_cost_range")
        ),
        sa.CheckConstraint(
            "state IN ('PENDING', 'A_DONE', 'A_FAILED', 'B_DONE', 'B_FAILED', 'VERIFIED', 'AUTO_FINALIZED', 'SENT_FOR_REVIEW', 'FINALIZED')",
            name=op.f("ck_evaluation_jobs_state_valid"),
        ),
        sa.CheckConstraint(
            "(locked_by IS NULL) = (locked_until IS NULL)",
            name=op.f("ck_evaluation_jobs_lease_has_owner"),
        ),
        sa.CheckConstraint(
            "recoveries >= 0", name=op.f("ck_evaluation_jobs_recoveries_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["package_id", "submission_id", "rubric_id"],
            [
                "evaluation_packages.id",
                "evaluation_packages.submission_id",
                "evaluation_packages.rubric_id",
            ],
            name="fk_evaluation_jobs_package",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["rubric_id"],
            ["rubrics.id"],
            name=op.f("fk_evaluation_jobs_rubric_id_rubrics"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["submissions.id"],
            name=op.f("fk_evaluation_jobs_submission_id_submissions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evaluation_jobs")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_evaluation_jobs_idempotency_key")),
        sa.UniqueConstraint("submission_id", name=op.f("uq_evaluation_jobs_submission_id")),
    )
    op.create_index(
        "ix_evaluation_jobs_claim",
        "evaluation_jobs",
        ["created_at", "id"],
        unique=False,
        postgresql_where=sa.text("state = 'PENDING'"),
    )
    op.create_index(
        op.f("ix_evaluation_jobs_package_id"), "evaluation_jobs", ["package_id"], unique=False
    )
    op.create_index(
        op.f("ix_evaluation_jobs_rubric_id"), "evaluation_jobs", ["rubric_id"], unique=False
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
        sa.Column("raw_output", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("attempts", sa.JSON(), server_default="[]", nullable=False),
        sa.Column("gates", sa.JSON(), server_default="[]", nullable=False),
        sa.Column("reported_total", sa.Numeric(), nullable=True),
        sa.Column("server_total", sa.Numeric(), nullable=True),
        sa.Column("suspected_injection", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(outcome = 'COMPLETED') = (validation_status IS NOT NULL) AND (outcome = 'COMPLETED') = (raw_output IS NOT NULL) AND (outcome = 'FAILED') = (failure_kind IS NOT NULL)",
            name=op.f("ck_evaluations_outcome_shape"),
        ),
        sa.CheckConstraint(
            "coalesce(validation_status = 'VALID', false) = (server_total IS NOT NULL) AND coalesce(validation_status = 'VALID', false) = (reported_total IS NOT NULL)",
            name=op.f("ck_evaluations_totals_only_when_valid"),
        ),
        sa.CheckConstraint("evaluator IN ('A', 'B')", name=op.f("ck_evaluations_evaluator_valid")),
        sa.CheckConstraint(
            "failure_kind IN ('TIMEOUT', 'RATE_LIMITED', 'TRANSPORT', 'PROVIDER_ERROR', 'CLIENT_ERROR', 'RECOVERY_EXHAUSTED')",
            name=op.f("ck_evaluations_failure_kind_valid"),
        ),
        sa.CheckConstraint(
            "outcome IN ('COMPLETED', 'FAILED', 'MISSING')",
            name=op.f("ck_evaluations_outcome_valid"),
        ),
        sa.CheckConstraint(
            "validation_status IN ('VALID', 'INVALID')",
            name=op.f("ck_evaluations_validation_status_valid"),
        ),
        sa.CheckConstraint(
            "server_total BETWEEN 0 AND 100 AND abs(reported_total - server_total) <= 0.01",
            name=op.f("ck_evaluations_total_range"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["evaluation_jobs.id"],
            name=op.f("fk_evaluations_job_id_evaluation_jobs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evaluations")),
        sa.UniqueConstraint("job_id", "evaluator", name=op.f("uq_evaluations_job_id_evaluator")),
    )
    op.create_table(
        "judge_briefs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("problem", sa.Text(), nullable=True),
        sa.Column(
            "content", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column("raw_output", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("cost", sa.Numeric(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(status = 'READY') = (content IS NOT NULL) AND (status = 'READY') = (problem IS NULL)",
            name=op.f("ck_judge_briefs_only_a_good_one_is_shown"),
        ),
        sa.CheckConstraint(
            "cost >= 0 AND cost < 'Infinity'::numeric", name=op.f("ck_judge_briefs_cost_range")
        ),
        sa.CheckConstraint(
            "status IN ('READY', 'REFUSED', 'FAILED')", name=op.f("ck_judge_briefs_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["evaluation_jobs.id"],
            name=op.f("fk_judge_briefs_job_id_evaluation_jobs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_judge_briefs")),
        sa.UniqueConstraint("job_id", name=op.f("uq_judge_briefs_job_id")),
    )
    op.create_table(
        "manual_reviews",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("judge_id", sa.Uuid(), nullable=False),
        sa.Column("final_score", sa.Numeric(), nullable=True),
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
            "char_length(btrim(justification, E' \\t\\r\\n')) >= 30",
            name=op.f("ck_manual_reviews_justification_min_length"),
        ),
        sa.CheckConstraint(
            "final_score = round(final_score, 1)",
            name=op.f("ck_manual_reviews_final_score_one_decimal"),
        ),
        sa.CheckConstraint(
            "final_score BETWEEN 0 AND 100", name=op.f("ck_manual_reviews_final_score_range")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["evaluation_jobs.id"],
            name=op.f("fk_manual_reviews_job_id_evaluation_jobs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["judge_id"],
            ["users.id"],
            name=op.f("fk_manual_reviews_judge_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_manual_reviews")),
        sa.UniqueConstraint("job_id", name=op.f("uq_manual_reviews_job_id")),
    )
    op.create_index(
        op.f("ix_manual_reviews_judge_id"), "manual_reviews", ["judge_id"], unique=False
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
            ["assigned_by"],
            ["users.id"],
            name=op.f("fk_review_assignments_assigned_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["evaluation_jobs.id"],
            name=op.f("fk_review_assignments_job_id_evaluation_jobs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["judge_id"],
            ["users.id"],
            name=op.f("fk_review_assignments_judge_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_assignments")),
        sa.UniqueConstraint("job_id", name=op.f("uq_review_assignments_job_id")),
    )
    op.create_index(
        op.f("ix_review_assignments_assigned_by"),
        "review_assignments",
        ["assigned_by"],
        unique=False,
    )
    op.create_index(
        op.f("ix_review_assignments_judge_id"), "review_assignments", ["judge_id"], unique=False
    )
    op.create_table(
        "spot_checks",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("share", sa.Numeric(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("checked_by", sa.Uuid(), nullable=True),
        sa.Column(
            "selected_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "char_length(btrim(note, E' \\t\\r\\n')) >= 30",
            name=op.f("ck_spot_checks_note_min_length"),
        ),
        sa.CheckConstraint(
            "outcome IN ('AGREES', 'DISAGREES')", name=op.f("ck_spot_checks_outcome_valid")
        ),
        sa.CheckConstraint(
            "outcome IS DISTINCT FROM 'DISAGREES' OR note IS NOT NULL",
            name=op.f("ck_spot_checks_disagreement_with_a_reason"),
        ),
        sa.CheckConstraint(
            "(outcome IS NULL) = (checked_by IS NULL) AND (outcome IS NULL) = (checked_at IS NULL)",
            name=op.f("ck_spot_checks_checked_completely"),
        ),
        sa.CheckConstraint("share > 0 AND share <= 1", name=op.f("ck_spot_checks_share_range")),
        sa.ForeignKeyConstraint(
            ["checked_by"],
            ["users.id"],
            name=op.f("fk_spot_checks_checked_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["evaluation_jobs.id"],
            name=op.f("fk_spot_checks_job_id_evaluation_jobs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spot_checks")),
        sa.UniqueConstraint("job_id", name=op.f("uq_spot_checks_job_id")),
    )
    op.create_index(op.f("ix_spot_checks_checked_by"), "spot_checks", ["checked_by"], unique=False)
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
        sa.Column("final_score", sa.Numeric(), nullable=True),
        sa.Column("method", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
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
            "decision <> 'AUTO_FINALIZED' OR (d IS NOT NULL AND d <= 5.00 AND method IS NOT NULL AND method = 'MEAN_OF_TWO')",
            name=op.f("ck_verification_results_auto_within_threshold"),
        ),
        sa.CheckConstraint(
            "decision IN ('AUTO_FINALIZED', 'MANUAL_REVIEW')",
            name=op.f("ck_verification_results_decision_valid"),
        ),
        sa.CheckConstraint(
            "d = abs(sa - sb)", name=op.f("ck_verification_results_d_is_the_difference")
        ),
        sa.CheckConstraint(
            "final_score = round(final_score, 1)",
            name=op.f("ck_verification_results_final_score_one_decimal"),
        ),
        sa.CheckConstraint(
            "final_score BETWEEN 0 AND 100", name=op.f("ck_verification_results_final_score_range")
        ),
        sa.CheckConstraint(
            "gap_limit > 0 AND gap_limit < 1", name=op.f("ck_verification_results_gap_limit_range")
        ),
        sa.CheckConstraint(
            "sa BETWEEN 0 AND 100 AND sb BETWEEN 0 AND 100 AND d BETWEEN 0 AND 100",
            name=op.f("ck_verification_results_score_range"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["evaluation_jobs.id"],
            name=op.f("fk_verification_results_job_id_evaluation_jobs"),
            ondelete="RESTRICT",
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
        sa.CheckConstraint("score BETWEEN 0 AND 100", name=op.f("ck_criterion_scores_score_range")),
        sa.ForeignKeyConstraint(
            ["evaluation_id"],
            ["evaluations.id"],
            name=op.f("fk_criterion_scores_evaluation_id_evaluations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_criterion_scores")),
        sa.UniqueConstraint(
            "evaluation_id",
            "criterion_id",
            name=op.f("uq_criterion_scores_evaluation_id_criterion_id"),
        ),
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
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_references")),
        sa.UniqueConstraint(
            "criterion_score_id",
            "unit_id",
            name=op.f("uq_evidence_references_criterion_score_id_unit_id"),
        ),
    )
    _create_triggers()
    _set_access()


def downgrade() -> None:
    # Dropping a table also drops its triggers, policies and grants.
    op.drop_table("evidence_references")
    op.drop_table("criterion_scores")
    op.drop_table("verification_results")
    op.drop_index(op.f("ix_spot_checks_checked_by"), table_name="spot_checks")
    op.drop_table("spot_checks")
    op.drop_index(op.f("ix_review_assignments_judge_id"), table_name="review_assignments")
    op.drop_index(op.f("ix_review_assignments_assigned_by"), table_name="review_assignments")
    op.drop_table("review_assignments")
    op.drop_index(op.f("ix_manual_reviews_judge_id"), table_name="manual_reviews")
    op.drop_table("manual_reviews")
    op.drop_table("judge_briefs")
    op.drop_table("evaluations")
    op.drop_index(op.f("ix_evaluation_jobs_rubric_id"), table_name="evaluation_jobs")
    op.drop_index(op.f("ix_evaluation_jobs_package_id"), table_name="evaluation_jobs")
    op.drop_index(
        "ix_evaluation_jobs_claim",
        table_name="evaluation_jobs",
        postgresql_where=sa.text("state = 'PENDING'"),
    )
    op.drop_table("evaluation_jobs")
    op.drop_index(op.f("ix_submission_files_submission_id"), table_name="submission_files")
    op.drop_table("submission_files")
    op.drop_index(op.f("ix_evaluation_packages_rubric_id"), table_name="evaluation_packages")
    op.drop_table("evaluation_packages")
    op.drop_index(op.f("ix_corrections_submission_id_corrected_at"), table_name="corrections")
    op.drop_index(op.f("ix_corrections_corrected_by"), table_name="corrections")
    op.drop_table("corrections")
    op.drop_index(op.f("ix_team_members_user_id_team_id"), table_name="team_members")
    op.drop_table("team_members")
    op.drop_index(op.f("ix_submissions_hackathon_id_state"), table_name="submissions")
    op.drop_table("submissions")
    op.drop_table("rubric_criteria")
    op.drop_index("uq_teams_name_lower", table_name="teams")
    op.drop_index(op.f("ix_teams_created_by"), table_name="teams")
    op.drop_table("teams")
    op.drop_index(
        "uq_rubrics_one_approved",
        table_name="rubrics",
        postgresql_where=sa.text("state = 'APPROVED'"),
    )
    op.drop_index(op.f("ix_rubrics_approved_by"), table_name="rubrics")
    op.drop_table("rubrics")
    op.drop_index(op.f("ix_user_roles_granted_by"), table_name="user_roles")
    op.drop_table("user_roles")
    op.drop_table("user_profiles")
    op.drop_index(op.f("ix_notification_outbox_recipient_id"), table_name="notification_outbox")
    op.drop_index(
        "ix_notification_outbox_pending",
        table_name="notification_outbox",
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.drop_table("notification_outbox")
    op.drop_index(op.f("ix_hackathons_owner_id"), table_name="hackathons")
    op.drop_table("hackathons")
    op.drop_index(op.f("ix_config_changes_changed_by"), table_name="config_changes")
    op.drop_table("config_changes")
    op.drop_index(op.f("ix_benchmark_approvals_approved_by"), table_name="benchmark_approvals")
    op.drop_table("benchmark_approvals")
    op.drop_index("uq_users_email_lower", table_name="users")
    op.drop_table("users")
    op.drop_table("benchmark_runs")
    op.drop_table("audit_logs")
    for function in FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {function}")
    # The role stays: other databases on this server may use it.
    op.execute("REVOKE USAGE ON SCHEMA public FROM dual_lens_app")
