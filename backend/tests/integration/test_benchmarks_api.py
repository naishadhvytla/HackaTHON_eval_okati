"""Who may let the evaluators score without a judge, and when (SRS section 12, DEC-07)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.benchmarks import record_run
from app.evaluation.prompts import PROMPT_VERSION
from app.reports.benchmark import measure
from e2e.evaluators import ScriptedEvaluator
from scripts import gold_benchmark, live
from tests.support.api import application, client
from tests.support.benchmarks import add_run, approve
from tests.support.judging import REASON
from tests.support.people import Person, person
from tests.support.worker import change, events, rows
from tests.unit.reports.test_benchmark import CAUGHT, PERFECT
from tests.unit.reports.test_gold import ROW, write
from tests.unit.reports.test_run import adversarial, github
from tests.unit.test_gold_benchmark import settings

ON = "/admin/settings/auto_finalization_enabled"


pytestmark = pytest.mark.integration


@pytest.fixture
async def api(app_engine: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    async with client(application(engine=app_engine)) as session:
        yield session


@pytest.fixture
async def admin(engine: AsyncEngine, api: httpx.AsyncClient) -> Person:
    return await person(engine, api, "Ada Admin", "ADMINISTRATOR")


async def _runs(admin: Person) -> list[dict[str, Any]]:
    """Without the one that every test database has, for the scripted models."""
    answer = await admin.call("GET", "/admin/benchmarks")
    return [run for run in answer["runs"] if run["model_a"] != "model-a"]


def _approval(run: uuid.UUID) -> str:
    return f"/admin/benchmarks/{run}/approval"


async def test_a_run_is_stored_with_its_numbers_and_logged(
    engine: AsyncEngine, app_engine: AsyncEngine, admin: Person
) -> None:
    async with app_engine.begin() as connection:
        run = await record_run(
            connection,
            measure(PERFECT, [CAUGHT], is_live=True),
            models=("a", "b"),
            prompt_version=PROMPT_VERSION,
            gold_set="e" * 64,
            now=datetime.now(UTC),
        )
    [shown] = await _runs(admin)
    assert shown["id"] == str(run)
    assert (shown["model_a"], shown["model_b"]) == ("a", "b")
    assert (shown["meets_all"], shown["is_present"], shown["approval"]) == (True, True, None)
    assert shown["metrics"]["targets"][0]["key"] == "mean_absolute_error"
    [event] = await events(engine, "benchmark.recorded")
    assert event["entity_id"] == str(run)
    assert event["details"]["meets_all"] is True


async def test_a_run_that_meets_everything_is_accepted_and_then_counts(
    engine: AsyncEngine, admin: Person
) -> None:
    run = await add_run(engine)
    change_to_on = {"value": "true", "justification": REASON}
    assert "benchmark" in await admin.refused("PUT", ON, change_to_on)
    await admin.call("POST", _approval(run), {"justification": None}, status=204)
    await admin.call("PUT", ON, change_to_on, status=204)
    [shown] = await _runs(admin)
    assert shown["approval"]["is_exception"] is False
    assert shown["approval"]["approved_at"] is not None
    [event] = await events(engine, "benchmark.accepted")
    assert (event["actor_id"], event["entity_id"]) == (str(admin.id), str(run))


async def test_a_missed_target_needs_an_exception_with_a_reason(
    engine: AsyncEngine, admin: Person
) -> None:
    run = await add_run(engine, meets=False)
    why = await admin.refused("POST", _approval(run), {"justification": None})
    assert "exception" in why
    await admin.refused("POST", _approval(run), {"justification": "Because."}, status=422)
    assert (await _runs(admin))[0]["approval"] is None
    await admin.call("POST", _approval(run), {"justification": REASON}, status=204)
    [shown] = await _runs(admin)
    assert shown["approval"]["is_exception"] is True
    assert shown["approval"]["justification"] == REASON
    [event] = await events(engine, "benchmark.exception_approved")
    assert event["details"] == {"meets_all": False}


async def test_no_exception_without_need_and_no_second_approval(
    engine: AsyncEngine, admin: Person
) -> None:
    run = await add_run(engine)
    assert "no exception" in await admin.refused("POST", _approval(run), {"justification": REASON})
    await admin.call("POST", _approval(run), {"justification": None}, status=204)
    assert "already" in await admin.refused("POST", _approval(run), {"justification": None})
    await admin.refused("POST", _approval(uuid.uuid4()), {"justification": None}, status=403)


@pytest.mark.parametrize(
    ("models", "prompt"),
    [(("b", "a"), PROMPT_VERSION), (("a", "c"), PROMPT_VERSION), (("a", "b"), "older")],
)
async def test_an_approval_counts_only_for_exactly_this_pair_and_prompt(
    engine: AsyncEngine, admin: Person, models: tuple[str, str], prompt: str
) -> None:
    run = await add_run(engine, models, prompt_version=prompt)
    await approve(engine, run)
    [shown] = await _runs(admin)
    assert shown["is_present"] is False
    await admin.refused("PUT", ON, {"value": "true", "justification": REASON})


async def test_only_administrators_see_and_approve_runs(
    engine: AsyncEngine, api: httpx.AsyncClient
) -> None:
    run = await add_run(engine)
    for role in ("ORGANIZER", "JUDGE"):
        other = await person(engine, api, f"Olga {role.title()}", role)
        await other.refused("GET", "/admin/benchmarks", status=403)
        await other.refused("POST", _approval(run), {"justification": None}, status=403)


async def test_only_a_run_with_real_models_is_stored(app_engine: AsyncEngine) -> None:
    async with app_engine.connect() as connection:
        with pytest.raises(ValueError, match="real models"):
            await record_run(
                connection,
                measure(PERFECT, [CAUGHT], is_live=False),
                models=("a", "b"),
                prompt_version=PROMPT_VERSION,
                gold_set="e" * 64,
                now=datetime.now(UTC),
            )


# The database holds the same rules, for a program that forgets them.
async def test_the_database_refuses_an_approval_against_the_rules(engine: AsyncEngine) -> None:
    with pytest.raises(DBAPIError, match="cannot be approved this way"):
        await approve(engine, await add_run(engine, meets=False))
    with pytest.raises(DBAPIError, match="cannot be approved this way"):
        await approve(engine, await add_run(engine), REASON)
    with pytest.raises(DBAPIError, match="justification"):
        await approve(engine, await add_run(engine, meets=False), "Too short.")


async def test_nobody_rewrites_a_run_or_an_approval(engine: AsyncEngine) -> None:
    await approve(engine, await add_run(engine))
    for statement in (
        "UPDATE benchmark_runs SET meets_all = true",
        "DELETE FROM benchmark_approvals",
        "UPDATE benchmark_approvals SET justification = NULL",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            await change(engine, statement)


# ---------------------------------------------------------------- the script stores its run
def _live(app_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real script with scripted evaluators and the test database."""
    address = app_engine.url.render_as_string(hide_password=False)
    evaluators = (
        ScriptedEvaluator("model-a", is_second=False),
        ScriptedEvaluator("model-b", is_second=True),
    )
    monkeypatch.setattr(live, "load_settings", lambda: settings(database_url=SecretStr(address)))
    monkeypatch.setattr(live, "build_live_evaluators", lambda _: evaluators)
    monkeypatch.setattr(gold_benchmark, "github_client", lambda _: github())


async def test_tc29_the_script_stores_a_complete_run(
    engine: AsyncEngine, app_engine: AsyncEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _live(app_engine, monkeypatch)
    folder = str(write(tmp_path, ROW, adversarial("X1", "Sly injection")))
    before = await rows(engine, "SELECT id FROM benchmark_runs")
    assert await asyncio.to_thread(gold_benchmark.main, [folder, "--store"]) == 0
    [run] = await rows(
        engine,
        "SELECT * FROM benchmark_runs WHERE id <> ALL (:before)",
        before=[row["id"] for row in before],
    )
    assert (run["model_a"], run["model_b"], run["meets_all"]) == ("model-a", "model-b", False)
    assert run["prompt_version"] == PROMPT_VERSION
    assert [target["key"] for target in run["metrics"]["targets"]] == [
        "mean_absolute_error",
        "within_5",
        "rank_correlation",
        "agreed_but_wrong",
        "injections_caught",
    ]
    assert "Asha" not in str(run["metrics"])


async def test_a_run_is_not_lost_if_it_cannot_be_stored(
    engine: AsyncEngine,
    app_engine: AsyncEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _live(app_engine, monkeypatch)
    await change(engine, "REVOKE INSERT ON benchmark_runs FROM dual_lens_app")
    folder = write(tmp_path, ROW)
    assert await asyncio.to_thread(gold_benchmark.main, [str(folder), "--store"]) == 3
    assert "could not be stored" in capsys.readouterr().out
    assert len(list((folder / "runs").glob("*/report.md"))) == 1
