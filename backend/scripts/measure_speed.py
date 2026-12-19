"""Measure the speed with a large hackathon (NFR-01, BD-09).

    cd backend; uv run python -m scripts.measure_speed

It builds its own database, ``dual_lens_speed``, on the local Postgres of ``docker compose`` and
wipes it each time; nothing else is touched. It fills one hackathon with many evaluated
submissions through the real worker, with scripted evaluators, and then times what the pages ask
the API for, as the organizer, a judge and a team would. Each request goes through the whole API
and the real database, but not through a network.

What it cannot measure is the time a real AI model takes. That part comes from the limits each
call has (``MAX_ATTEMPTS`` of at most ``MAX_TIMEOUT_SECONDS``), and the report adds it.

The result is written to ``docs/evidence/speed/report.md``.
"""

import argparse
import asyncio
import math
import os
import platform
import secrets
import statistics
import tempfile
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import httpx
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from alembic import command
from app.db.models import APP_ROLE
from app.evaluation.retry import MAX_ATTEMPTS, MAX_TIMEOUT_SECONDS, RetryPolicy
from app.intake.github import TOTAL_SECONDS as GITHUB_SECONDS
from app.package.builder import build_package
from tests.support.api import application, client
from tests.support.benchmarks import add_accepted
from tests.support.builders import A80, A82, B85, B85_01, raw_output
from tests.support.judging import adopt
from tests.support.people import Person
from tests.support.worker import NOW, at, change, config, ready, rows
from tests.unit.package.test_builder import inputs
from worker.building import BUILD_SECONDS
from worker.runner import process_next

BACKEND: Final = Path(__file__).resolve().parents[1]
REPORT: Final = BACKEND.parent / "docs" / "evidence" / "speed" / "report.md"
DATABASE: Final = "dual_lens_speed"
LOGIN: Final = "dual_lens_speed_login"
PAGE_SECONDS: Final = 3.0
JOB_SECONDS: Final = 600.0
MODEL_SECONDS: Final = 30  # a model that answers in half a minute, for the estimate


def percentile(values: Sequence[float], share: float) -> float:
    """The smallest value that at least this share of the values does not exceed."""
    if not values:
        msg = "no values"
        raise ValueError(msg)
    ordered = sorted(values)
    rank = max(1, math.ceil(len(ordered) * share))  # rounded up, as in "95 percent of requests"
    return ordered[rank - 1]


def worst_call_seconds(policy: RetryPolicy) -> float:
    """The longest one evaluator can take: every attempt runs out of time, with every pause."""
    pauses = sum(
        policy.backoff_base_seconds * 2**attempt + policy.backoff_jitter_seconds
        for attempt in range(policy.max_attempts - 1)
    )
    return float(policy.max_attempts * policy.timeout_seconds + pauses)


def concurrency_for(size: int, model_seconds: float, limit_seconds: float) -> int:
    """How many jobs must run at once so that all of them are done in time."""
    return max(1, math.ceil(size * model_seconds / limit_seconds))


@dataclass(frozen=True, slots=True)
class Timing:
    who: str
    page: str
    seconds: list[float]
    failures: int


def _url(database: str) -> URL:
    values = dotenv_values(BACKEND.parent / ".env") | dict(os.environ)
    return URL.create(
        "postgresql+asyncpg",
        username=values.get("POSTGRES_USER") or "dual_lens",
        password=values.get("POSTGRES_PASSWORD"),
        host="127.0.0.1",
        port=int(values.get("POSTGRES_PORT") or 5432),
        database=database,
    )


async def _database() -> tuple[AsyncEngine, AsyncEngine]:
    """A fresh database, its owner, and the limited login that the API and the worker use."""
    admin = create_async_engine(_url("postgres"), isolation_level="AUTOCOMMIT")
    async with admin.connect() as connection:
        await connection.execute(text(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)"))
        await connection.execute(text(f"CREATE DATABASE {DATABASE}"))
    await admin.dispose()
    os.environ["DATABASE_URL"] = _url(DATABASE).render_as_string(hide_password=False)
    await asyncio.to_thread(command.upgrade, Config(str(BACKEND / "alembic.ini")), "head")
    owner = create_async_engine(_url(DATABASE))
    await add_accepted(owner, ("model-a", "model-b"))  # as in the tests: scores by the rule
    password = secrets.token_hex(16)
    async with owner.begin() as connection:
        await connection.execute(text(f"DROP ROLE IF EXISTS {LOGIN}"))
        await connection.execute(
            text(f"CREATE ROLE {LOGIN} LOGIN PASSWORD '{password}' IN ROLE {APP_ROLE}")
        )
    limited = create_async_engine(_url(DATABASE).set(username=LOGIN, password=password))
    return owner, limited


async def _fill(
    owner: AsyncEngine, limited: AsyncEngine, size: int
) -> tuple[uuid.UUID, list[float]]:
    """One hackathon with ``size`` evaluated submissions; every second one waits for a judge."""
    first = await ready(owner)
    for _ in range(size - 1):
        await ready(owner, like=first)
    job_seconds = []
    for index in range(size):
        a, b = (A80, B85_01) if index % 2 else (A82, B85)
        started = time.perf_counter()
        if not await process_next(limited, config(raw_output(a), raw_output(b)), clock=at(NOW)):
            msg = "a job was missing"
            raise RuntimeError(msg)
        job_seconds.append(time.perf_counter() - started)
    return first.hackathon, job_seconds


async def _time(who: str, page: str, person: Person, path: str, repeat: int) -> Timing:
    seconds, failures = [], 0
    for _ in range(repeat):
        started = time.perf_counter()
        response = await person.send("GET", path)
        seconds.append(time.perf_counter() - started)
        failures += response.status_code != httpx.codes.OK
    return Timing(who, page, seconds, failures)


async def _one(owner: AsyncEngine, sql: str, **params: object) -> dict[str, object]:
    [row] = await rows(owner, sql, **params)
    return dict(row)


async def _pages(
    owner: AsyncEngine, limited: AsyncEngine, hackathon: uuid.UUID, repeat: int
) -> list[Timing]:
    with tempfile.TemporaryDirectory() as folder:
        async with client(application(engine=limited, root=Path(folder))) as api:
            found = await _one(owner, "SELECT owner_id FROM hackathons WHERE id = :h", h=hackathon)
            organizer_id = found["owner_id"]
            assert isinstance(organizer_id, uuid.UUID)  # noqa: S101 - the column says so
            organizer = await adopt(owner, api, organizer_id, "Olga Organizer", "ORGANIZER")
            judge_id = uuid.uuid4()
            await change(
                owner, "INSERT INTO users (id, email) VALUES (:u, 'jo@judge.example')", u=judge_id
            )
            judge = await adopt(owner, api, judge_id, "Jo Judge", "JUDGE")
            await change(
                owner,
                "INSERT INTO review_assignments (job_id, judge_id, assigned_by) "
                "SELECT id, :j, :o FROM evaluation_jobs WHERE state = 'SENT_FOR_REVIEW'",
                j=judge_id,
                o=organizer_id,
            )
            # The release itself waits for the spot check; only the page of a result counts here.
            await change(
                owner,
                "UPDATE submissions SET state = 'RELEASED' WHERE id = "
                "(SELECT id FROM submissions WHERE state = 'AUTO_FINALIZED' LIMIT 1)",
            )
            member = await _one(
                owner,
                "SELECT tm.user_id, s.id AS submission FROM team_members tm "
                "JOIN submissions s ON s.team_id = tm.team_id "
                "WHERE s.state = 'RELEASED' LIMIT 1",
            )
            member_id = member["user_id"]
            assert isinstance(member_id, uuid.UUID)  # noqa: S101 - the column says so
            student = await adopt(owner, api, member_id, "Asha Rao")
            review = await _one(
                owner, "SELECT id FROM evaluation_jobs WHERE state = 'SENT_FOR_REVIEW' LIMIT 1"
            )
            base = f"/hackathons/{hackathon}"
            plan = [
                ("Organizer", "List of hackathons", organizer, "/hackathons"),
                ("Organizer", "Overview", organizer, base),
                ("Organizer", "Submissions", organizer, f"{base}/submissions"),
                ("Organizer", "Report", organizer, f"{base}/report"),
                ("Organizer", "Report as a table (CSV)", organizer, f"{base}/report.csv"),
                ("Judge", "Queue", judge, "/reviews"),
                ("Judge", "Comparison of one project", judge, f"/reviews/{review['id']}"),
                ("Team", "Own result", student, f"/submissions/{member['submission']}/result"),
                ("Anybody", "Own account", student, "/account"),
            ]
            return [await _time(*step, repeat) for step in plan]


def _build_seconds() -> float:
    started = time.perf_counter()
    build_package(inputs())
    return time.perf_counter() - started


def _ms(seconds: float) -> str:
    return f"{seconds * 1000:,.0f} ms"


def report(
    size: int, repeat: int, pages: Sequence[Timing], jobs: Sequence[float], build: float
) -> str:
    worst_call = worst_call_seconds(RetryPolicy())
    worst_job = GITHUB_SECONDS + BUILD_SECONDS + worst_call + max(jobs)
    typical_job = percentile(jobs, 0.95) + build + MODEL_SECONDS
    lines = "\n".join(
        f"| {one.who} | {one.page} | {_ms(statistics.median(one.seconds))} | "
        f"{_ms(percentile(one.seconds, 0.95))} | {_ms(max(one.seconds))} | {one.failures} |"
        for one in pages
    )
    slowest = max(percentile(one.seconds, 0.95) for one in pages)
    verdict = "under" if slowest < PAGE_SECONDS else "OVER"
    needed = concurrency_for(size, MODEL_SECONDS, JOB_SECONDS)
    jobs_at_once = "1 job" if needed == 1 else f"{needed} jobs"
    parts = [
        (
            f"The worker's own work, without the AI (95% of {size} jobs)",
            _ms(percentile(jobs, 0.95)),
        ),
        ("Reading a public repository on GitHub, at most", f"{GITHUB_SECONDS:g} s"),
        ("Building the evidence of a small submission", _ms(build)),
        (
            "Building the evidence of the largest allowed submission, at most",
            f"{BUILD_SECONDS:g} s",
        ),
        (
            f"One evaluator at its worst: {MAX_ATTEMPTS} attempts of {MAX_TIMEOUT_SECONDS:g} s",
            f"{worst_call:g} s",
        ),
        (
            f"A usual job: small evidence, a model that answers in {MODEL_SECONDS} s",
            f"{typical_job:.0f} s",
        ),
        (
            "One job at its very worst: every one of these limits reached",
            f"{worst_job / 60:.1f} min",
        ),
    ]
    table = "\n".join(f"| {part} | {time_} |" for part, time_ in parts)
    return f"""# Speed with a large hackathon (NFR-01, BD-09)

Measured on {datetime.now(UTC):%d %b %Y} with
`uv run python -m scripts.measure_speed --size {size} --repeat {repeat}`, on {platform.system()}
{platform.release()} with {os.cpu_count()} logical processors, Python {platform.python_version()},
and Postgres 16 in Docker on the same computer.

## Pages: under {PAGE_SECONDS:g} s for 95% of requests

One hackathon with **{size} evaluated submissions**. Half of them wait for a judge, who has all of
them in the queue. Each request ran {repeat} times, one after the other, through the whole API
and the database, without a network in between. A page asks for one or two of these at once.

| Who | What the page asks for | Median | 95% | Slowest | Failed |
|---|---|---|---|---|---|
{lines}

**Result:** the highest 95% value is {_ms(slowest)}, {verdict} the {PAGE_SECONDS:g} s target. A
browser adds the network and the drawing of the page. The website's own code is loaded once.

## Evaluation jobs: under 10 minutes for 95%

| Part of one job | Time |
|---|---|
{table}

A usual job is done in well under a minute after its own start. Only a job that reaches every
limit at once (GitHub, the largest upload and three attempts that each run out of time) could take
{worst_job / 60:.1f} minutes, and such a job ends with a judge in any case. This is far less than
5% of the jobs unless the AI provider fails, and then NFR-03 applies: the jobs go to review.

A whole hackathon takes longer than one job, because only `MAX_CONCURRENT_EVALUATIONS` jobs run at
once. With {size} submissions and a model that answers in {MODEL_SECONDS} s, {jobs_at_once} at once
would finish all of them within 10 minutes of the start, if the provider's rate limits allow it
(NFR-02).
"""


async def measure(size: int, repeat: int) -> str:
    owner, limited = await _database()
    try:
        hackathon, jobs = await _fill(owner, limited, size)
        pages = await _pages(owner, limited, hackathon, repeat)
    finally:
        await limited.dispose()
        await owner.dispose()
    return report(size, repeat, pages, jobs, _build_seconds())


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure the speed with a large hackathon.")
    parser.add_argument("--size", type=int, default=300, help="submissions in the hackathon")
    parser.add_argument("--repeat", type=int, default=40, help="requests for each page")
    options = parser.parse_args(arguments)
    result = asyncio.run(measure(options.size, options.repeat))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(result, encoding="utf-8", newline="\n")
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
