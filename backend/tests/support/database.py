"""Synthetic rows for the integration tests: everything a job needs, with no real data."""

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import insert, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.models import (
    evaluation_packages,
    hackathons,
    rubric_criteria,
    rubrics,
    submissions,
    team_members,
    teams,
    user_profiles,
    users,
)
from app.db.rubrics import load_rubric
from app.package.hashing import canonical_json, package_hash, rubric_fingerprint
from app.package.models import FrozenPackage
from app.verification.models import Rubric
from tests.support.builders import sample_package

MOMENT = datetime(2026, 12, 15, tzinfo=UTC)
# What a team types in (FR-04). Invented, like everything else here.
DETAILS = {
    "title": "Synthetic project",
    "abstract": "Shorter queues on campus.",
    "alignment": "It answers the problem statement.",
    "technologies": "Python, Postgres",
    "github_url": "https://github.com/example/project",
    "demo_url": "https://example.test/demo",
}


@dataclass(frozen=True, slots=True)
class Seed:
    user: uuid.UUID
    hackathon: uuid.UUID
    team: uuid.UUID
    submission: uuid.UUID
    rubric: uuid.UUID
    package: uuid.UUID


# The member of every seeded team. None of this may ever reach an evaluator (SEC-13).
MEMBER_NAME = "Asha Rao"
COLLEGE = "Hilltop College"


async def seed_draft(connection: AsyncConnection, *, like: Seed | None = None) -> Seed:
    """Insert a hackathon, a DRAFT rubric, a team with one member and its draft submission.

    ``like`` adds another team to the hackathon of an earlier seed, with the same rubric.
    """
    seed = Seed(*(uuid.uuid4() for _ in range(6)))
    if like is not None:
        seed = replace(seed, user=like.user, hackathon=like.hackathon, rubric=like.rubric)
    else:
        await connection.execute(
            insert(users).values(id=seed.user, email=f"{seed.user}@example.test")
        )
        await connection.execute(
            insert(hackathons).values(
                id=seed.hackathon, title="Synthetic", problem_statement="p", owner_id=seed.user
            )
        )
        await connection.execute(
            insert(rubrics).values(id=seed.rubric, hackathon_id=seed.hackathon, version="v1")
        )
    await connection.execute(
        insert(teams).values(
            id=seed.team,
            hackathon_id=seed.hackathon,
            name=f"Team {seed.team.hex[:8]}",
            join_code=str(seed.team),
            created_by=seed.user,
        )
    )
    member = uuid.uuid4()
    await connection.execute(
        insert(users).values(id=member, email=f"asha.{member.hex[:8]}@student.hilltop.edu")
    )
    await connection.execute(
        insert(user_profiles).values(user_id=member, display_name=MEMBER_NAME, college=COLLEGE)
    )
    await connection.execute(
        insert(team_members).values(team_id=seed.team, hackathon_id=seed.hackathon, user_id=member)
    )
    await connection.execute(
        insert(submissions).values(
            id=seed.submission, hackathon_id=seed.hackathon, team_id=seed.team, **DETAILS
        )
    )
    return seed


async def seed_package(
    connection: AsyncConnection, package: FrozenPackage | None = None, *, like: Seed | None = None
) -> Seed:
    """A draft submission and a frozen package for it, which no job uses yet."""
    package = package or sample_package()
    seed = await seed_draft(connection, like=like)
    await connection.execute(
        insert(evaluation_packages).values(
            id=seed.package,
            submission_id=seed.submission,
            rubric_id=seed.rubric,
            package_hash=package_hash(package),
            prompt_version=package.prompt_version,
            package_json=canonical_json(package).decode("utf-8"),
        )
    )
    return seed


async def approve_rubric(
    connection: AsyncConnection, seed: Seed, rubric: Rubric, *, fingerprint: str | None = None
) -> None:
    """Approve the seeded rubric. The fingerprint is the stored rubric's unless one is given."""
    await connection.execute(
        insert(rubric_criteria),
        [
            {
                "rubric_id": seed.rubric,
                "position": position,
                **criterion.model_dump(exclude={"bands"}),
                "bands": [band.model_dump() for band in criterion.bands],
            }
            for position, criterion in enumerate(rubric.criteria)
        ],
    )
    this = rubrics.c.id == seed.rubric
    await connection.execute(update(rubrics).where(this).values(version=rubric.version))
    fingerprint = fingerprint or rubric_fingerprint(await load_rubric(connection, seed.rubric))
    await connection.execute(
        update(rubrics)
        .where(this)
        .values(state="APPROVED", fingerprint=fingerprint, approved_by=seed.user)
    )


async def open_evaluation(connection: AsyncConnection, seed: Seed) -> None:
    """Take the hackathon through its stages, up to the one in which jobs can start."""
    this = hackathons.c.id == seed.hackathon
    await connection.execute(
        update(hackathons)
        .where(this)
        .values(starts_at=MOMENT - timedelta(days=2), submission_deadline=MOMENT)
    )
    for state in ("PUBLISHED", "SUBMISSIONS_CLOSED", "EVALUATION"):
        await connection.execute(update(hackathons).where(this).values(state=state))


async def submit(connection: AsyncConnection, seed: Seed) -> None:
    await connection.execute(
        update(submissions)
        .where(submissions.c.id == seed.submission)
        .values(state="SUBMITTED", submitted_at=MOMENT, consent_at=MOMENT)
    )


async def seed_ready(
    connection: AsyncConnection, package: FrozenPackage, *, like: Seed | None = None
) -> Seed:
    """A seed whose evaluation can start: approved rubric, open evaluation, submitted project."""
    seed = await seed_package(connection, package, like=like)
    if like is None:
        fingerprint = rubric_fingerprint(package.rubric)
        await approve_rubric(connection, seed, package.rubric, fingerprint=fingerprint)
        await open_evaluation(connection, seed)
    await submit(connection, seed)
    return seed
