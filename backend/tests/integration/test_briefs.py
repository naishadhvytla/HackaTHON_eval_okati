"""The brief for the judge: who gets one, and that it can never touch a result (DEC-127)."""

import asyncio
import json
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import ModelPrice
from app.db.jobs import hackathon_spending
from app.db.report import load_projects
from app.evaluation.adapters import FixtureEvaluator
from app.verification.outcomes import FailureKind
from tests.support.api import application, client
from tests.support.builders import A80, A82, B85, B85_01, raw_output
from tests.support.judging import REASON, adopt
from tests.support.people import person
from tests.support.worker import (
    NOW,
    PRICES,
    Evaluator,
    at,
    change,
    config,
    events,
    outcome,
    ready,
    rows,
)
from tests.unit.extensions.test_brief import answer
from worker import briefing
from worker.runner import WorkerConfig, process_next

pytestmark = pytest.mark.integration
DISPUTED = raw_output(A80), raw_output(B85_01)
ADVISOR_ON = "/admin/settings/advisor_enabled"


@pytest.fixture
async def api(app_engine: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    async with client(application(engine=app_engine, advisor_model="adviser")) as session:
        yield session


def with_advisor(*script: str | FailureKind, **options: Any) -> WorkerConfig:
    advisor = FixtureEvaluator("adviser", list(script))
    defaults: dict[str, Any] = {"advisor": advisor, "advisor_enabled": True}
    a, b = options.pop("answers", DISPUTED)
    return config(a, b, **(defaults | options))


async def _briefs(engine: AsyncEngine) -> list[Any]:
    return list(await rows(engine, "SELECT * FROM judge_briefs"))


async def test_a_judge_gets_a_brief_for_a_disputed_project(
    engine: AsyncEngine, app_engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    seed = await ready(engine)
    assert await process_next(app_engine, with_advisor(answer()), clock=at(NOW))
    [brief] = await _briefs(engine)
    assert (brief["status"], brief["model"], brief["problem"]) == ("READY", "adviser", None)
    assert brief["raw_output"] == answer()
    assert await outcome(engine) == (
        "SENT_FOR_REVIEW", "PENDING_HUMAN_REVIEW", ["D_ABOVE_THRESHOLD"],
    )  # fmt: skip
    [event] = await events(engine, "brief.recorded")
    assert event["details"]["status"] == "READY"

    organizer = await adopt(engine, api, seed.user, "Olga Organizer", "ORGANIZER")
    [job] = await rows(engine, "SELECT id FROM evaluation_jobs")
    shown = (await organizer.call("GET", f"/reviews/{job['id']}"))["brief"]
    assert shown["model"] == "adviser"
    assert shown["criteria"][0]["difference"] == "Both rely on the same page."
    assert shown["open_questions"] == ["Was the test done on campus?"]


async def test_a_brief_that_breaks_a_rule_is_stored_but_not_shown(
    engine: AsyncEngine, app_engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    seed = await ready(engine)
    await process_next(app_engine, with_advisor(answer("A deserves more.")), clock=at(NOW))
    [brief] = await _briefs(engine)
    assert (brief["status"], brief["problem"], brief["content"]) == (
        "REFUSED", "RECOMMENDATION", None,
    )  # fmt: skip
    organizer = await adopt(engine, api, seed.user, "Olga Organizer", "ORGANIZER")
    [job] = await rows(engine, "SELECT id FROM evaluation_jobs")
    assert (await organizer.call("GET", f"/reviews/{job['id']}"))["brief"] is None


@pytest.mark.parametrize(
    ("answers", "options"),
    [
        ((raw_output(A82), raw_output(B85)), {}),  # they agree, so no judge decides
        ((raw_output(A80), FailureKind.CLIENT_ERROR), {}),  # there is nothing to compare
        (DISPUTED, {"advisor_enabled": False}),
        (DISPUTED, {"advisor": None}),
    ],
)
async def test_without_need_nobody_is_asked(
    engine: AsyncEngine, app_engine: AsyncEngine, answers: Any, options: dict[str, Any]
) -> None:
    await ready(engine)
    worker = with_advisor(answer(), answers=answers, **options)
    assert await process_next(app_engine, worker, clock=at(NOW))
    assert await _briefs(engine) == []
    if isinstance(worker.advisor, FixtureEvaluator):
        assert worker.advisor.calls == []


async def test_if_the_third_model_fails_the_result_stays(
    engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    await ready(engine)
    await process_next(app_engine, with_advisor(FailureKind.TIMEOUT), clock=at(NOW))
    [brief] = await _briefs(engine)
    assert (brief["status"], brief["problem"]) == ("FAILED", "TIMEOUT")
    assert (await outcome(engine))[2] == ["D_ABOVE_THRESHOLD"]
    # It is not asked again: there is nothing left to do for the worker.
    assert not await process_next(app_engine, with_advisor(answer()), clock=at(NOW))


async def test_a_defect_in_the_brief_never_reaches_the_result(
    engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    await ready(engine)
    await change(engine, "REVOKE INSERT ON judge_briefs FROM dual_lens_app")
    assert await process_next(app_engine, with_advisor(answer()), clock=at(NOW))
    assert await _briefs(engine) == []
    assert (await outcome(engine))[0] == "SENT_FOR_REVIEW"


async def test_a_result_that_could_not_be_stored_gets_no_brief(
    engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    await ready(engine)
    await change(engine, "REVOKE INSERT ON evidence_references FROM dual_lens_app")
    worker = with_advisor(answer(), save_retry_seconds=(0,))
    assert await process_next(app_engine, worker, clock=at(NOW))
    assert (await outcome(engine))[2] == ["VERIFICATION_MISSING"]
    assert await _briefs(engine) == []


async def test_the_brief_counts_towards_the_budget(
    engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    prices = PRICES | {"adviser": ModelPrice(input=Decimal(1000), output=Decimal(1000))}
    await ready(engine)
    await change(engine, "UPDATE hackathons SET budget_cap = 1")
    worker = with_advisor(answer(), prices=prices)
    await process_next(app_engine, worker, clock=at(NOW))
    assert await _briefs(engine) == []
    assert (await outcome(engine))[2] == ["D_ABOVE_THRESHOLD"]

    await change(engine, "UPDATE hackathons SET budget_cap = 100")
    await ready(engine)
    await process_next(app_engine, with_advisor(FailureKind.TIMEOUT, prices=prices), clock=at(NOW))
    [brief] = await _briefs(engine)
    assert brief["cost"] > 2  # the estimate counts if nobody knows the tokens
    [project] = await rows(
        engine,
        "SELECT s.hackathon_id, j.cost FROM judge_briefs b JOIN evaluation_jobs j ON j.id = b.job_id "
        "JOIN submissions s ON s.id = j.submission_id",
    )
    async with app_engine.connect() as connection:
        spent = await hackathon_spending(connection, project["hackathon_id"])
        [reported] = await load_projects(connection, project["hackathon_id"])
    assert spent == reported.cost == project["cost"] + brief["cost"]


async def test_an_endless_answer_is_given_up(
    engine: AsyncEngine, app_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def forever() -> None:
        await asyncio.sleep(60)

    monkeypatch.setattr(briefing, "TIMEOUT_SECONDS", 0.01)
    await ready(engine)
    slow = Evaluator("adviser", answer(), before=forever)
    await process_next(app_engine, with_advisor(advisor=slow), clock=at(NOW))
    [brief] = await _briefs(engine)
    assert (brief["status"], brief["problem"]) == ("FAILED", "TIMEOUT")


async def test_the_database_allows_one_brief_and_only_for_a_judge(
    engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    statement = (
        "INSERT INTO judge_briefs (job_id, model, prompt_version, status, problem) "
        "SELECT id, 'm', 'p', 'FAILED', 'TIMEOUT' FROM evaluation_jobs"
    )
    await ready(engine)
    with pytest.raises(DBAPIError, match="no place for a brief"):
        await change(engine, statement)
    await process_next(app_engine, with_advisor(answer()), clock=at(NOW))
    with pytest.raises(DBAPIError, match="uq_judge_briefs_job_id"):
        await change(engine, statement)
    with pytest.raises(DBAPIError, match="append-only"):
        await change(engine, "UPDATE judge_briefs SET problem = NULL")


async def test_the_brief_is_switched_on_only_if_a_model_is_configured(
    engine: AsyncEngine, app_engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    admin = await person(engine, api, "Ada Admin", "ADMINISTRATOR")
    wanted = {"value": "true", "justification": REASON}
    await admin.call("PUT", ADVISOR_ON, wanted, status=204)
    async with client(application(engine=app_engine)) as without:
        other = await person(engine, without, "Otto Admin", "ADMINISTRATOR")
        await admin.call("PUT", ADVISOR_ON, wanted | {"value": "false"}, status=204)
        assert "ADVISOR_MODEL" in await other.refused("PUT", ADVISOR_ON, wanted)


def test_the_answer_used_here_is_a_good_one() -> None:
    assert json.loads(answer())["open_questions"]
