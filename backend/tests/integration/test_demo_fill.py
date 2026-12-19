"""The demo pack goes through the whole system like real projects: the API, the worker, the files."""

import asyncio
import uuid
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from app.intake.storage import LocalStorage
from e2e.evaluators import ScriptedAdvisor
from e2e.fill import TITLE, fill
from e2e.recorded import recorded_evaluators
from e2e.stack import FREE
from tests.support.api import application, client
from tests.support.auth import bearer
from tests.support.benchmarks import add_accepted
from tests.support.people import person
from tests.support.worker import config, rows
from worker.runner import run_worker

pytestmark = pytest.mark.integration


async def test_every_demo_project_ends_where_it_should(
    engine: AsyncEngine, app_engine: AsyncEngine, tmp_path: Path
) -> None:
    await add_accepted(engine, ("recorded-a", "recorded-b"))
    storage = LocalStorage(tmp_path)
    people: dict[str, uuid.UUID] = {}

    def token(email: str) -> str:
        who = people.setdefault(email, uuid.uuid4())
        return bearer(who, email)["Authorization"].removeprefix("Bearer ")

    worker = config(
        "",
        "",
        evaluators=recorded_evaluators(),
        storage=storage,
        advisor=ScriptedAdvisor(),
        advisor_enabled=True,
        prices=dict.fromkeys(("recorded-a", "recorded-b", "scripted-brief"), FREE),
    )
    stop = asyncio.Event()
    async with client(application(engine=app_engine, root=tmp_path)) as api:
        people["organizer@demo.test"] = (await person(engine, api, "Olga", "ORGANIZER")).id
        await person(engine, api, "Jo", "JUDGE")
        running = asyncio.create_task(run_worker(app_engine, worker, stop))
        try:
            await fill(api, token)
        finally:
            stop.set()
            await running
    results = await rows(
        engine,
        "SELECT s.title, v.decision, v.reasons, a.judge_id IS NOT NULL AS has_judge "
        "FROM submissions s JOIN evaluation_jobs j ON j.submission_id = s.id "
        "JOIN verification_results v ON v.job_id = j.id "
        "LEFT JOIN review_assignments a ON a.job_id = j.id ORDER BY s.submitted_at",
    )
    assert [(row["title"], row["reasons"]) for row in results] == [
        ("Queue Helper", []),
        ("Lab Slot Finder", []),
        ("Night Bus Board", ["D_ABOVE_THRESHOLD"]),
        ("Canteen Waste Watch", ["D_ABOVE_THRESHOLD"]),
        ("Library Seat Map", ["EVALUATOR_B_FAILED:TIMEOUT"]),
        ("Notes Exchange", ["EVALUATOR_A_INVALID"]),
        ("Attendance Scanner", ["INJECTION_PRESCAN", "INJECTION_FLAG_B"]),
        ("Solar Charging Bench", ["CRITERION_GAP:C3"]),
        ("Study Room Radio", ["UNSUPPORTED", "EVIDENCE_INCOMPLETE:F1:ENCRYPTED"]),
    ]
    assert all(row["has_judge"] for row in results if row["decision"] == "MANUAL_REVIEW")
    [hackathon] = await rows(engine, "SELECT title, state FROM hackathons")
    assert (hackathon["title"], hackathon["state"]) == (TITLE, "EVALUATION")
    # Where two valid answers differ, the judge has a brief, and every one of them keeps the rules.
    # The scanner has none: a hidden text in it tries to influence the evaluators.
    briefs = await rows(
        engine,
        "SELECT s.title, b.status, b.problem FROM judge_briefs b JOIN evaluation_jobs j "
        "ON j.id = b.job_id JOIN submissions s ON s.id = j.submission_id ORDER BY s.submitted_at",
    )
    assert [tuple(row.values()) for row in briefs] == [
        (title, "READY", None)
        for title in (
            "Night Bus Board",
            "Canteen Waste Watch",
            "Solar Charging Bench",
        )
    ]
