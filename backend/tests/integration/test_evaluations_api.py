"""Starting evaluations and following them (FR-07, UC-07, UC-08, TC-06, TC-08)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.audit.store import AUDIT_LOCK_KEY
from app.intake.storage import LocalStorage
from tests.support.api import application, client
from tests.support.builders import A82, B85, raw_output
from tests.support.files import markdown_upload
from tests.support.people import (
    PROJECT,
    Person,
    approved,
    deadline_passed,
    person,
    published,
    submitted,
    team,
)
from tests.support.worker import change, config, events, rows
from worker.runner import process_next

pytestmark = pytest.mark.integration


@pytest.fixture
async def api(app_engine: AsyncEngine, tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    async with client(application(engine=app_engine, root=tmp_path)) as session:
        yield session


@pytest.fixture
async def organizer(engine: AsyncEngine, api: httpx.AsyncClient) -> Person:
    return await person(engine, api, "Olga Organizer", "ORGANIZER")


@pytest.fixture
async def ours(
    engine: AsyncEngine, api: httpx.AsyncClient, organizer: Person
) -> tuple[str, list[str]]:
    """An open hackathon with three submitted projects and a team that never submits."""
    hackathon_id = await published(organizer)
    names = ("Asha Rao", "Ben Li", "Chitra Das")
    people = [await person(engine, api, name) for name in names]
    projects = [await submitted(one, hackathon_id, f"Team {n}") for n, one in enumerate(people)]
    await team(await person(engine, api, "Dev Nair"), hackathon_id, "Late")
    return f"/hackathons/{hackathon_id}", projects


def _answer(started: int, remaining: int = 0) -> dict[str, int]:
    return {"started": started, "remaining": remaining}


async def _close(engine: AsyncEngine, organizer: Person, path: str) -> None:
    hackathon_id = path.rsplit("/", 1)[1]
    await approved(organizer, hackathon_id)
    await deadline_passed(engine, hackathon_id)
    await organizer.call("POST", f"{path}/close")


async def test_tc08_the_organizer_starts_every_submitted_project_once(
    engine: AsyncEngine, organizer: Person, ours: tuple[str, list[str]]
) -> None:
    path, projects = ours
    await _close(engine, organizer, path)
    start = f"{path}/evaluations"
    one = {"submission_ids": projects[:1]}
    assert await organizer.call("POST", start, one, status=202) == _answer(1)
    assert (await organizer.call("GET", path))["state"] == "EVALUATION"
    assert await organizer.call("POST", start, status=202) == _answer(2)
    assert await organizer.call("POST", start, {}, status=202) == _answer(0)
    assert await organizer.call("POST", start, one, status=202) == _answer(0)
    jobs = await rows(engine, "SELECT submission_id FROM evaluation_jobs")
    assert sorted(str(job["submission_id"]) for job in jobs) == sorted(projects)
    started = await events(engine, "evaluation.started")
    assert {(e["actor_id"], e["actor_role"]) for e in started} == {(str(organizer.id), "ORGANIZER")}


async def test_more_projects_than_fit_into_one_step(
    engine: AsyncEngine,
    organizer: Person,
    ours: tuple[str, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.api.evaluations.STEP", 2)
    await _close(engine, organizer, ours[0])
    answer = await organizer.call("POST", f"{ours[0]}/evaluations", {}, status=202)
    assert answer == _answer(3)


async def test_tc06_nothing_starts_too_early_or_without_an_approved_rubric(
    engine: AsyncEngine, organizer: Person, ours: tuple[str, list[str]]
) -> None:
    path, _ = ours
    start = f"{path}/evaluations"
    assert "Close the submissions first" in await organizer.refused("POST", start, {})
    await organizer.call("POST", f"{path}/close")
    assert "Approve a rubric first" in await organizer.refused("POST", start, {})
    await organizer.call("PUT", f"{path}/rubrics/draft", {"criteria": []})
    assert "Approve a rubric first" in await organizer.refused("POST", start, {})
    assert await rows(engine, "SELECT id FROM evaluation_jobs") == []
    (row,) = await rows(engine, "SELECT state FROM hackathons")
    assert row["state"] == "SUBMISSIONS_CLOSED"


async def test_only_submitted_projects_of_this_hackathon_start(
    engine: AsyncEngine, organizer: Person, ours: tuple[str, list[str]]
) -> None:
    path, projects = ours
    start = f"{path}/evaluations"
    await _close(engine, organizer, path)
    (draft,) = await rows(engine, "SELECT id FROM submissions WHERE state = 'DRAFT'")
    both = {"submission_ids": [projects[0], str(draft["id"])]}
    assert "not been submitted" in await organizer.refused("POST", start, both)
    unknown = {"submission_ids": [str(uuid.uuid4())]}
    await organizer.refused("POST", start, unknown, status=403)
    assert await rows(engine, "SELECT id FROM evaluation_jobs") == []
    await change(engine, "UPDATE hackathons SET spot_check_drawn_at = now()")
    assert "spot check" in await organizer.refused("POST", start, {})


async def test_tc02_others_neither_start_nor_follow_evaluations(
    engine: AsyncEngine, api: httpx.AsyncClient, organizer: Person, ours: tuple[str, list[str]]
) -> None:
    path, projects = ours
    other = await person(engine, api, "Omar Organizer", "ORGANIZER")
    await other.refused("GET", f"{path}/submissions", status=403)  # although it can be browsed
    await _close(engine, organizer, path)
    student = await person(engine, api, "Eva Student")
    for someone in (other, student):
        for body in ({}, {"submission_ids": projects}):
            await someone.refused("POST", f"{path}/evaluations", body, status=403)
        await someone.refused("GET", f"{path}/submissions", status=403)
    assert await rows(engine, "SELECT id FROM evaluation_jobs") == []
    (row,) = await rows(engine, "SELECT state FROM hackathons")
    assert row["state"] == "SUBMISSIONS_CLOSED"


async def test_the_organizer_follows_the_progress(
    engine: AsyncEngine,
    organizer: Person,
    ours: tuple[str, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, projects = ours
    await _close(engine, organizer, path)
    first_only = {"submission_ids": projects[:1]}
    await organizer.call("POST", f"{path}/evaluations", first_only, status=202)
    await change(engine, "UPDATE evaluation_jobs SET postponements = 1, not_before = now()")
    everything = await organizer.call("GET", f"{path}/submissions")
    assert everything["counts"] == {"DRAFT": 1, "SUBMITTED": 2, "UNDER_EVALUATION": 1}
    teams = [row["team"] for row in everything["submissions"]]
    assert teams == ["Team 0", "Team 1", "Team 2", "Late"]
    first, second, *_ = everything["submissions"]
    assert (first["id"], first["title"], first["files"]) == (projects[0], "Queue Helper", 0)
    job = first["job"]
    assert (job["state"], job["postponements"], job["issues"]) == ("PENDING", 1, [])
    assert second["job"] is None

    waiting = await organizer.call("GET", f"{path}/submissions?state=SUBMITTED")
    assert [row["team"] for row in waiting["submissions"]] == ["Team 1", "Team 2"]
    monkeypatch.setattr("app.db.monitor.PAGE_SIZE", 3)
    last = await organizer.call("GET", f"{path}/submissions?page=2")
    assert ([row["team"] for row in last["submissions"]], last["has_more"]) == (["Late"], False)


async def test_starting_is_limited(organizer: Person, ours: tuple[str, list[str]]) -> None:
    for _ in range(10):
        await organizer.refused("POST", f"{ours[0]}/evaluations", {})
    await organizer.refused("POST", f"{ours[0]}/evaluations", {}, status=429)


async def test_a_project_goes_from_the_form_to_the_judge(
    engine: AsyncEngine,
    app_engine: AsyncEngine,
    api: httpx.AsyncClient,
    organizer: Person,
    tmp_path: Path,
) -> None:
    """Form, upload, submitting, starting, and the real worker with the same storage."""
    hackathon_id = await published(organizer)
    asha = await person(engine, api, "Asha Rao")
    project = f"/submissions/{(await team(asha, hackathon_id))['submission_id']}"
    await asha.call("PUT", project, PROJECT | {"github_url": None})
    notes = markdown_upload("notes.md", "# Results\nAsha Rao measured 40% shorter queues.")
    await asha.call("POST", f"{project}/files", files=notes, status=201)
    await asha.call("POST", f"{project}/submit", {"consent": True})
    path = f"/hackathons/{hackathon_id}"
    await _close(engine, organizer, path)
    await organizer.call("POST", f"{path}/evaluations", {}, status=202)

    # These answers belong to another rubric, so they are INVALID and a judge has to decide.
    worker = config(raw_output(A82), raw_output(B85), storage=LocalStorage(tmp_path))
    assert await process_next(app_engine, worker)
    (package,) = await rows(engine, "SELECT package_json FROM evaluation_packages")
    assert "measured 40% shorter queues" in package["package_json"]
    assert "Asha" not in package["package_json"]
    (row,) = (await organizer.call("GET", f"{path}/submissions"))["submissions"]
    assert (row["state"], row["job"]["state"]) == ("PENDING_HUMAN_REVIEW", "SENT_FOR_REVIEW")
    # The team must not see from the state whether the evaluators agreed.
    assert (await asha.call("GET", project))["state"] == "UNDER_EVALUATION"
    assert (await organizer.call("GET", project))["state"] == "PENDING_HUMAN_REVIEW"


async def test_a_large_hackathon_is_started_in_several_requests(
    engine: AsyncEngine,
    organizer: Person,
    ours: tuple[str, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.api.evaluations.MOST_AT_ONCE", 2)
    monkeypatch.setattr("app.api.evaluations.STEP", 1)
    await _close(engine, organizer, ours[0])
    start = f"{ours[0]}/evaluations"
    assert await organizer.call("POST", start, status=202) == _answer(2, remaining=1)
    assert await organizer.call("POST", start, status=202) == _answer(1)


async def test_without_any_submitted_project_the_rubric_stays_open(
    engine: AsyncEngine, organizer: Person
) -> None:
    path = f"/hackathons/{await published(organizer)}"
    await _close(engine, organizer, path)
    reason = await organizer.refused("POST", f"{path}/evaluations")
    assert reason == "No project has been submitted."
    assert (await organizer.call("GET", path))["state"] == "SUBMISSIONS_CLOSED"


async def test_two_starts_at_once_do_not_block_each_other(
    engine: AsyncEngine, organizer: Person, ours: tuple[str, list[str]]
) -> None:
    """Both used to wait for each other: one for a project, the other for the audit log."""
    path, projects = ours
    await _close(engine, organizer, path)
    start = f"{path}/evaluations"
    last = {"submission_ids": projects[-1:]}
    async with engine.begin() as busy:  # both requests begin while the log is in use
        await busy.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": AUDIT_LOCK_KEY})
        requests = [
            asyncio.create_task(organizer.send("POST", start, body)) for body in (last, {}, last)
        ]
        await asyncio.sleep(0.5)
    answers = [await request for request in requests]
    assert [answer.status_code for answer in answers] == [202] * 3
    assert sum(answer.json()["started"] for answer in answers) == 3
    assert len(await rows(engine, "SELECT id FROM evaluation_jobs")) == 3
