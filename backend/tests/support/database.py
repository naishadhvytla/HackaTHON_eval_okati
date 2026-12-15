"""Synthetic rows for the integration tests: everything a job needs, with no real data."""

import uuid
from dataclasses import dataclass

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app.db.models import evaluation_packages, hackathons, rubrics, submissions, teams, users
from app.package.hashing import canonical_json, package_hash
from app.package.models import FrozenPackage
from tests.support.builders import sample_package


@dataclass(frozen=True, slots=True)
class Seed:
    user: uuid.UUID
    hackathon: uuid.UUID
    team: uuid.UUID
    submission: uuid.UUID
    rubric: uuid.UUID
    package: uuid.UUID


async def seed_package(connection: AsyncConnection, package: FrozenPackage | None = None) -> Seed:
    """Insert a hackathon, a DRAFT rubric, a team, its draft submission and a frozen package."""
    package = package or sample_package()
    seed = Seed(*(uuid.uuid4() for _ in range(6)))
    await connection.execute(insert(users).values(id=seed.user, email=f"{seed.user}@example.test"))
    await connection.execute(
        insert(hackathons).values(
            id=seed.hackathon, title="Synthetic", problem_statement="p", owner_id=seed.user
        )
    )
    await connection.execute(
        insert(teams).values(
            id=seed.team,
            hackathon_id=seed.hackathon,
            name="team",
            join_code=str(seed.team),
            created_by=seed.user,
        )
    )
    await connection.execute(
        insert(submissions).values(
            id=seed.submission, hackathon_id=seed.hackathon, team_id=seed.team
        )
    )
    await connection.execute(
        insert(rubrics).values(id=seed.rubric, hackathon_id=seed.hackathon, version="v1")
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
