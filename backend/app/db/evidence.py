"""What a package is built from, and storing it once (FR-05, FR-06, BR-02, SEC-13).

``load_sources`` refuses a submission whose members are not all known by name: a name nobody told
us cannot be removed, and no name may reach an evaluator.
"""

import uuid
from datetime import datetime
from typing import Final

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.jobs import ClaimedJob, jobs, renew_lease
from app.db.models import (
    evaluation_jobs,
    evaluation_packages,
    hackathons,
    rubrics,
    submission_files,
    submissions,
    team_members,
    teams,
    user_profiles,
    users,
)
from app.db.rubrics import load_rubric
from app.domain.states import SUBMISSION, SubmissionState
from app.guard.links import college_sites
from app.guard.redaction import Identity
from app.intake.gather import Sources, StoredFile
from app.intake.github import account_of
from app.intake.validate import FileKind
from app.package.builder import BuiltPackage, ProjectForm
from app.package.hashing import canonical_json, package_hash, rubric_fingerprint

_TEXT_DELETED: Final = "the text of the submission has been deleted"


class UnusableSubmissionError(Exception):
    """The evidence must not be read or sent. The message is safe to store."""


async def _identity(
    connection: AsyncConnection, team_id: uuid.UUID, team: str, github_url: str | None
) -> Identity:
    found = await connection.execute(
        select(users.c.email, user_profiles.c.display_name, user_profiles.c.college)
        .select_from(team_members)
        .join(users, users.c.id == team_members.c.user_id)
        .outerjoin(user_profiles, user_profiles.c.user_id == users.c.id)
        .where(team_members.c.team_id == team_id)
        .order_by(users.c.id)
    )
    members = found.all()
    if not members or any(not (member.display_name or "").strip() for member in members):
        msg = "the name of a team member is not known"
        raise UnusableSubmissionError(msg)
    account = account_of(github_url)
    return Identity(
        people=tuple(member.display_name for member in members),
        teams=(team,),
        colleges=tuple(member.college for member in members if member.college),
        accounts=() if account is None else (account,),
        sites=college_sites(member.email for member in members),
    )


async def load_sources(connection: AsyncConnection, job: ClaimedJob) -> Sources | None:
    """Everything the package is built from. None if the submission is already UNSUPPORTED."""
    found = await connection.execute(
        select(
            submissions,
            hackathons.c.problem_statement,
            teams.c.name.label("team"),
            rubrics.c.fingerprint,
        )
        .join(hackathons, hackathons.c.id == submissions.c.hackathon_id)
        .join(teams, teams.c.id == submissions.c.team_id)
        .join(rubrics, rubrics.c.id == job.rubric_id)
        .where(submissions.c.id == job.submission_id)
    )
    row = found.one()
    if row.state == SubmissionState.UNSUPPORTED:
        return None
    if row.raw_text_deleted_at is not None:
        raise UnusableSubmissionError(_TEXT_DELETED)
    rubric = await load_rubric(connection, job.rubric_id)
    if rubric_fingerprint(rubric) != row.fingerprint:
        msg = "the rubric does not match its approved fingerprint"
        raise UnusableSubmissionError(msg)
    files = await connection.execute(
        select(submission_files)
        .where(submission_files.c.submission_id == job.submission_id)
        .order_by(submission_files.c.uploaded_at, submission_files.c.id)
    )
    return Sources(
        problem_statement=row.problem_statement,
        rubric=rubric,
        form=ProjectForm(row.title, row.abstract, row.alignment, row.technologies),
        files=tuple(
            StoredFile(path=file.storage_path, kind=FileKind(file.kind), sha256=file.sha256)
            for file in files
        ),
        github_url=row.github_url,
        identity=await _identity(connection, row.team_id, row.team, row.github_url),
    )


async def store_package(
    connection: AsyncConnection,
    job: ClaimedJob,
    built: BuiltPackage,
    *,
    until: datetime,
    now: datetime,
) -> None:
    """Give the job its package and keep the job until then, or mark it UNSUPPORTED.

    Only the worker that still holds the job may do this, and the database allows it once.
    """
    await renew_lease(connection, job, until=until, now=now)
    found = await connection.execute(
        select(submissions.c.state, submissions.c.raw_text_deleted_at)
        .where(submissions.c.id == job.submission_id)
        .with_for_update(key_share=True)  # the text cannot be deleted in the meantime
    )
    submission = found.one()
    if submission.raw_text_deleted_at is not None:
        raise UnusableSubmissionError(_TEXT_DELETED)
    issues = list(built.issues)
    package_id = None
    details: dict[str, object] = {
        "job_id": str(job.id),
        "issues": issues,
        "hidden_characters": built.hidden_characters,
        "redactions": dict(built.redactions),
    }
    if built.package is None:
        action = "submission.unsupported"
        SUBMISSION.require(SubmissionState(submission.state), SubmissionState.UNSUPPORTED)
        await connection.execute(
            update(submissions)
            .where(submissions.c.id == job.submission_id)
            .values(state=SubmissionState.UNSUPPORTED.value, updated_at=now)
        )
    else:
        action = "package.frozen"
        package, digest = built.package, package_hash(built.package)
        package_id = uuid.uuid4()
        await connection.execute(
            insert(evaluation_packages).values(
                id=package_id,
                submission_id=job.submission_id,
                rubric_id=job.rubric_id,
                package_hash=digest,
                prompt_version=package.prompt_version,
                package_json=canonical_json(package).decode("utf-8"),
                hidden_characters=built.hidden_characters,
                redactions=dict(built.redactions),
            )
        )
        details |= {
            "package_hash": digest,
            "units": len(package.units),
            "truncated": package.truncation.truncated,
            "prescan_flags": list(package.prescan_flags),
        }
    await connection.execute(
        update(evaluation_jobs)
        .where(jobs.id == job.id)
        .values(package_id=package_id, issues=issues)
    )
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=None,
        actor_role="system",
        action=action,
        entity_type="submission",
        entity_id=str(job.submission_id),
        details=details,
    )
