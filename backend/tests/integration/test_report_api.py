"""The report of a hackathon over the API, from evaluations that really ran (FR-17, UC-08)."""

import csv
import io
import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.api import application, client
from tests.support.builders import A82, B85, raw_output
from tests.support.judging import REASON, Judged, evaluate, judged
from tests.support.people import person
from tests.support.worker import change, events, rows

pytestmark = pytest.mark.integration


@pytest.fixture
async def api(app_engine: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    async with client(application(engine=app_engine)) as session:
        yield session


@pytest.fixture
async def world(engine: AsyncEngine, api: httpx.AsyncClient) -> Judged:
    return await judged(engine, api)


async def _report(world: Judged) -> dict[str, Any]:
    return dict(await world.organizer.call("GET", f"{world.path}/report"))


async def test_fr17_the_report_matches_the_stored_records(
    engine: AsyncEngine, world: Judged
) -> None:
    report = await _report(world)
    states = await rows(engine, "SELECT state, count(*) AS n FROM submissions GROUP BY state")
    assert report["states"] == {row["state"]: row["n"] for row in states}
    decisions = await rows(
        engine, "SELECT decision, count(*) AS n FROM verification_results GROUP BY decision"
    )
    stored = {row["decision"]: row["n"] for row in decisions}
    assert report["auto_finalized"] == stored["AUTO_FINALIZED"] == 1
    assert report["to_judge"] == stored["MANUAL_REVIEW"] == 2
    assert report["escalation_percent"] == "66.7"
    groups = {group["label"]: group["count"] for group in report["d_groups"] if group["count"]}
    assert groups == {"over 2 to 3": 1, "over 5 to 10": 1}
    assert report["without_d"] == 1
    assert {reason["label"] for reason in report["reasons"]} == {"D_ABOVE_THRESHOLD", "UNSUPPORTED"}


async def test_the_models_have_their_own_numbers(engine: AsyncEngine, world: Judged) -> None:
    models = (await _report(world))["models"]
    assert [(one["evaluator"], one["model"], one["evaluations"]) for one in models] == [
        ("A", "model-a", 2),
        ("B", "model-b", 2),
    ]
    stored = await rows(
        engine,
        "SELECT evaluator, sum((attempt->>'prompt_tokens')::int) AS tokens FROM evaluations, "
        "json_array_elements(attempts) AS attempt GROUP BY evaluator ORDER BY evaluator",
    )
    assert [one["prompt_tokens"] for one in models] == [row["tokens"] or 0 for row in stored]


async def test_the_work_of_the_judges_is_counted(world: Judged) -> None:
    await world.assign(world.empty)
    await world.decide(world.disputed, "81.5")
    report = await _report(world)
    assert (report["reviews_assigned"], report["reviews_decided"]) == (2, 1)
    await world.organizer.call("POST", f"{world.path}/spot-check")
    report = await _report(world)
    assert (report["spot_checks"], report["spot_checks_answered"]) == (1, 0)


async def test_the_export_has_every_submission_and_is_in_the_log(
    engine: AsyncEngine, world: Judged
) -> None:
    await world.decide(world.disputed, "81.5")
    answer = await world.organizer.send("GET", f"{world.path}/report.csv")
    assert answer.status_code == 200
    assert answer.headers["content-type"] == "text/csv; charset=utf-8"
    assert answer.headers["content-disposition"] == 'attachment; filename="hackathon-report.csv"'
    lines = list(csv.DictReader(io.StringIO(answer.text.lstrip("\ufeff"), newline="")))
    assert len(lines) == len(await rows(engine, "SELECT id FROM submissions"))
    disputed = next(line for line in lines if line["scored_by"] == "judge")
    assert Decimal(disputed["score"]) == Decimal("81.5")
    assert Decimal(disputed["difference"]) == Decimal("5.01")
    assert disputed["judge"] == "Jo Judge"
    assert REASON not in answer.text
    [event] = await events(engine, "report.exported")
    assert event["entity_id"] == world.path.rsplit("/", 1)[1]
    assert event["actor_id"] == str(world.organizer.id)
    assert event["details"] == {"submissions": len(lines)}


async def test_looking_at_the_report_is_not_an_export(engine: AsyncEngine, world: Judged) -> None:
    await _report(world)
    assert await events(engine, "report.exported") == []


async def test_only_the_organizer_and_administrators_see_it(
    engine: AsyncEngine, api: httpx.AsyncClient, world: Judged
) -> None:
    admin = await person(engine, api, "Ada Admin", "ADMINISTRATOR")
    assert (await admin.call("GET", f"{world.path}/report"))["evaluated"] == 3
    other = await person(engine, api, "Otto Organizer", "ORGANIZER")
    for stranger in (other, world.judge, world.student):
        for path in ("report", "report.csv"):
            await stranger.refused("GET", f"{world.path}/{path}", status=403)
    for path in ("report", "report.csv"):
        await admin.refused("GET", f"/hackathons/{uuid.uuid4()}/{path}", status=403)


async def test_an_organizer_who_takes_part_elsewhere_gets_no_report_of_it(
    engine: AsyncEngine, world: Judged
) -> None:
    """The student may see the hackathon, and organizes another one. That is not enough."""
    await change(
        engine,
        "INSERT INTO user_roles (user_id, role) VALUES (:who, 'ORGANIZER')",
        who=world.student.id,
    )
    await world.student.call("GET", world.path)
    for path in ("report", "report.csv"):
        await world.student.refused("GET", f"{world.path}/{path}", status=403)


async def test_a_report_never_mixes_two_hackathons(
    engine: AsyncEngine, api: httpx.AsyncClient, world: Judged
) -> None:
    """An administrator may see both, so only the question itself keeps them apart."""
    other = await evaluate(engine, raw_output(A82), raw_output(B85))
    assert not world.path.endswith(str(other.hackathon))
    admin = await person(engine, api, "Ada Admin", "ADMINISTRATOR")
    first = await admin.call("GET", f"{world.path}/report")
    second = await admin.call("GET", f"/hackathons/{other.hackathon}/report")
    assert (first["evaluated"], second["evaluated"]) == (3, 1)
    assert [one["evaluations"] for one in first["models"]] == [2, 2]
    assert [one["evaluations"] for one in second["models"]] == [1, 1]
