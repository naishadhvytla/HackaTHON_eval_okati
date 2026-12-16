"""Synthetic rows for the integration tests: everything a job needs, with no real data."""

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from sqlalchemy import insert, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.models import (
    evaluation_packages,
    hackathons,
    rubric_criteria,
    rubrics,
    submissions,
    teams,
    users,
)
from app.package.hashing import canonical_json, package_hash, rubric_fingerprint
from app.package.models import FrozenPackage
from tests.support.builders import sample_package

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


async def seed_package(
    connection: AsyncConnection, package: FrozenPackage | None = None, *, like: Seed | None = None
) -> Seed:
    """Insert a hackathon, a DRAFT rubric, a team, its draft submission and a frozen package.

    ``like`` adds another team to the hackathon of an earlier seed, with the same rubric.
    """
    package = package or sample_package()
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
            name=str(seed.team),
            join_code=str(seed.team),
            created_by=seed.user,
        )
    )
    await connection.execute(
        insert(submissions).values(
            id=seed.submission, hackathon_id=seed.hackathon, team_id=seed.team, **DETAILS
        )
    )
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


async def seed_ready(
    connection: AsyncConnection, package: FrozenPackage, *, like: Seed | None = None
) -> Seed:
    """A seed ready for evaluation: its rubric is APPROVED and its submission is SUBMITTED."""
    seed = await seed_package(connection, package, like=like)
    if like is None:
        await connection.execute(
            insert(rubric_criteria),
            [
                {
                    "rubric_id": seed.rubric,
                    "criterion_id": criterion.criterion_id,
                    "name": criterion.name,
                    "max_marks": criterion.max_marks,
                    "position": position,
                }
                for position, criterion in enumerate(package.rubric.criteria)
            ],
        )
        await connection.execute(
            update(rubrics)
            .where(rubrics.c.id == seed.rubric)
            .values(
                version=package.rubric.version,
                state="APPROVED",
                fingerprint=rubric_fingerprint(package.rubric),
                approved_by=seed.user,
            )
        )
    moment = datetime(2026, 12, 15, tzinfo=UTC)
    await connection.execute(
        update(submissions)
        .where(submissions.c.id == seed.submission)
        .values(state="SUBMITTED", submitted_at=moment, consent_at=moment)
    )
    return seed
