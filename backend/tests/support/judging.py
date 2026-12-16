"""A hackathon whose projects have been evaluated, and the people who deal with the results."""

import json
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.rubrics import load_rubric
from app.evaluation.adapters import Scripted
from app.package.hashing import rubric_fingerprint
from tests.support.builders import A80, A82, B85, B85_01, raw_output
from tests.support.database import Seed, seed_draft, submit
from tests.support.people import Person
from tests.support.worker import NOW, at, change, config, ready, rows, start
from worker.runner import process_next

DISPUTED = raw_output(A80), raw_output(B85_01)  # D = 5.01
REASON = "The evidence supports the lower of the two scores."


async def adopt(
    engine: AsyncEngine, api: httpx.AsyncClient, user_id: uuid.UUID, name: str, *roles: str
) -> Person:
    """Someone whose rows were seeded can now use the API."""
    await change(
        engine,
        "INSERT INTO user_profiles (user_id, display_name) VALUES (:u, :n) "
        "ON CONFLICT (user_id) DO UPDATE SET display_name = :n",
        u=user_id,
        n=name,
    )
    for role in ("STUDENT", *roles):
        await change(
            engine,
            "INSERT INTO user_roles (user_id, role) VALUES (:u, :r) ON CONFLICT DO NOTHING",
            u=user_id,
            r=role,
        )
    return Person(api, name, user_id)


def with_feedback(scores: dict[str, str], feedback: str, **other: object) -> str:
    """An evaluator's answer in which every criterion has this feedback."""
    output: dict[str, Any] = json.loads(raw_output(scores)) | other
    for criterion in output["criteria"]:
        criterion["feedback"] = feedback
    return json.dumps(output)


@dataclass(frozen=True)
class Judged:
    """``agreed`` was finalized by the rule, ``disputed`` needs a judge, ``empty`` has nothing to
    read.
    """

    path: str
    organizer: Person
    judge: Person
    student: Person  # a member of the disputed team
    other_student: Person  # a member of the agreed team
    agreed: Seed
    disputed: Seed
    empty: Seed
    jobs: dict[uuid.UUID, uuid.UUID]  # from the submission to its job

    def review(self, seed: Seed) -> str:
        return f"/reviews/{self.jobs[seed.submission]}"

    async def assign(self, seed: Seed, judge: Person | None = None) -> None:
        body = {"judge_id": str((judge or self.judge).id)}
        await self.organizer.call("PUT", f"/submissions/{seed.submission}/judge", body, status=204)

    async def decide(self, seed: Seed, score: str | None = "81.5") -> None:
        await self.assign(seed)
        body = {"final_score": score, "justification": REASON}
        await self.judge.call("POST", f"{self.review(seed)}/decision", body)


async def _true_fingerprint(engine: AsyncEngine, seed: Seed) -> None:
    """The seeded rubric has the fingerprint of the sample package, with another ID in it."""
    async with engine.begin() as connection:
        fingerprint = rubric_fingerprint(await load_rubric(connection, seed.rubric))
        await connection.execute(text("ALTER TABLE rubrics DISABLE TRIGGER USER"))
        await connection.execute(
            text("UPDATE rubrics SET fingerprint = :f WHERE id = :r"),
            {"f": fingerprint, "r": seed.rubric},
        )
        await connection.execute(text("ALTER TABLE rubrics ENABLE TRIGGER USER"))


async def evaluate(engine: AsyncEngine, a: Scripted, b: Scripted, like: Seed | None = None) -> Seed:
    seed = await ready(engine, like=like)
    assert await process_next(engine, config(a, b), clock=at(NOW))
    return seed


async def judged(
    engine: AsyncEngine,
    api: httpx.AsyncClient,
    *,
    a: Scripted = DISPUTED[0],
    b: Scripted = DISPUTED[1],
) -> Judged:
    disputed = await evaluate(engine, a, b)
    agreed = await evaluate(engine, raw_output(A82), raw_output(B85), like=disputed)
    async with engine.begin() as connection:
        empty = await seed_draft(connection, like=disputed)
        await connection.execute(
            text("UPDATE submissions SET github_url = NULL WHERE id = :s"), {"s": empty.submission}
        )
        await submit(connection, empty)
    await _true_fingerprint(engine, empty)
    await start(engine, empty)
    assert await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))

    members = {
        row["team_id"]: row["user_id"]
        for row in await rows(engine, "SELECT team_id, user_id FROM team_members")
    }
    jobs = await rows(engine, "SELECT id, submission_id FROM evaluation_jobs")
    judge_id = uuid.uuid4()
    await change(
        engine, "INSERT INTO users (id, email) VALUES (:u, 'jo@judge.example')", u=judge_id
    )
    return Judged(
        path=f"/hackathons/{disputed.hackathon}",
        organizer=await adopt(engine, api, disputed.user, "Olga Organizer", "ORGANIZER"),
        judge=await adopt(engine, api, judge_id, "Jo Judge", "JUDGE"),
        student=await adopt(engine, api, members[disputed.team], "Asha Rao"),
        other_student=await adopt(engine, api, members[agreed.team], "Ben Li"),
        agreed=agreed,
        disputed=disputed,
        empty=empty,
        jobs={row["submission_id"]: row["id"] for row in jobs},
    )
