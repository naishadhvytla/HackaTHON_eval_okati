"""From a submitted project to a frozen package, inside the worker (FR-05, FR-06, FR-07, SEC-13).

These tests use real files, the real file reader, a fake GitHub and a storage held in memory.
"""

import hashlib
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import insert, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.jobs import MAX_RECOVERIES
from app.db.models import submission_files, submissions
from app.intake.storage import StorageError
from app.package.models import FrozenPackage
from tests.support.builders import A82, B85, raw_output, sample_rubric
from tests.support.database import (
    COLLEGE,
    MEMBER_NAME,
    Seed,
    approve_rubric,
    open_evaluation,
    seed_draft,
    seed_package,
    submit,
)
from tests.support.files import pdf_bytes
from tests.support.worker import NOW, at, calls, change, config, events, outcome, rows, start
from worker.runner import WorkerConfig, process_next

pytestmark = pytest.mark.integration

OWNER = "asha-codes"
REPOSITORY = f"https://github.com/{OWNER}/campus-queue"
REPORT = pdf_bytes(
    [f"{MEMBER_NAME} of {COLLEGE} built this. See https://arxiv.org/abs/1706.03762 for the idea."]
)
README = f"# Campus Queue\nBy {OWNER}, https://cse.hilltop.edu/lab"


@dataclass
class Storage:
    files: dict[str, bytes] = field(default_factory=dict)
    down: bool = False
    reads: int = 0

    async def read(self, path: str) -> bytes | None:
        self.reads += 1
        if self.down:
            raise StorageError
        return self.files.get(path)


@dataclass
class GitHub:
    """Answers for one public repository with a README and one file."""

    status: int = 200
    requests: int = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        if self.status != 200:
            return httpx.Response(self.status, headers={"retry-after": "60"})
        path = request.url.path
        if path.endswith("/readme"):
            return httpx.Response(200, content=README.encode())
        if "/git/trees/" in path:
            tree = [{"path": f"src/{OWNER}.py", "type": "blob"}]
            return httpx.Response(200, json={"tree": tree, "truncated": False})
        return httpx.Response(200, json={"private": False, "default_branch": "main"})


@dataclass
class Project:
    seed: Seed
    storage: Storage
    github: GitHub

    def worker(self, **options: Any) -> WorkerConfig:
        client = httpx.AsyncClient(transport=httpx.MockTransport(self.github))
        a, b = (_citing(raw_output(scores), ["F1:p1:1"]) for scores in (A82, B85))
        return config(a, b, **({"storage": self.storage, "github": client} | options))


def _citing(raw: str, units: list[str]) -> str:
    output = json.loads(raw)
    for criterion in output["criteria"]:
        criterion["evidence_refs"] = units
    return json.dumps(output)


async def _project(
    engine: AsyncEngine,
    files: Mapping[str, bytes] | None = None,
    *,
    github_url: str | None = REPOSITORY,
    before: str | None = None,
) -> Project:
    """A submitted project whose evaluation has been started, with nothing frozen yet."""
    files = {"report": REPORT} if files is None else files
    async with engine.begin() as connection:
        seed = await seed_draft(connection)
        for number, (path, data) in enumerate(files.items()):
            await connection.execute(
                insert(submission_files).values(
                    submission_id=seed.submission,
                    storage_path=path,
                    original_name=f"{path}.pdf",
                    kind="PDF",
                    size_bytes=len(data),
                    sha256=hashlib.sha256(data).hexdigest(),
                    uploaded_at=NOW + timedelta(seconds=number),
                )
            )
        await connection.execute(update(submissions).values(github_url=github_url))
        await approve_rubric(connection, seed, sample_rubric())
        await open_evaluation(connection, seed)
        await submit(connection, seed)
        if before is not None:
            await connection.execute(text(before))
    await start(engine, seed)
    return Project(seed, Storage(dict(files)), GitHub())


async def _package(engine: AsyncEngine) -> tuple[FrozenPackage, dict[str, Any]]:
    (row,) = await rows(
        engine,
        "SELECT p.package_json, p.package_hash, p.redactions, j.issues FROM evaluation_jobs j "
        "JOIN evaluation_packages p ON p.id = j.package_id",
    )
    return FrozenPackage.model_validate_json(row["package_json"]), dict(row)


# ---------------------------------------------------------------- the whole way
async def test_a_submitted_project_is_read_frozen_and_scored(engine: AsyncEngine) -> None:
    project = await _project(engine)
    worker = project.worker()
    assert await process_next(engine, worker, clock=at(NOW))

    assert await outcome(engine) == ("AUTO_FINALIZED", "AUTO_FINALIZED", [])
    package, stored = await _package(engine)
    assert [unit.unit_id for unit in package.units] == [
        "FORM:title:1",
        "FORM:abstract:1",
        "FORM:alignment:1",
        "FORM:tech:1",
        "F1:p1:1",
        "README:h1:1",
        "TREE:t1:1",
    ]
    assert "https://arxiv.org/abs/1706.03762" in stored["package_json"]
    assert calls(worker) == [1, 1]
    (event,) = await events(engine, "package.frozen")
    assert event["details"]["package_hash"] == stored["package_hash"]
    assert event["details"]["issues"] == []


async def test_nothing_that_names_the_team_is_sent(engine: AsyncEngine) -> None:
    """Their names, team, college, its web site and the account on GitHub (SEC-13)."""
    project = await _project(engine)
    worker = project.worker()
    await process_next(engine, worker, clock=at(NOW))
    (team,) = await rows(engine, "SELECT name FROM teams")
    sent = str([evaluator.calls for evaluator in worker.evaluators]).casefold()  # type: ignore[attr-defined]
    for secret in ("asha", "rao", "hilltop", OWNER, team["name"], "@student"):
        assert secret.casefold() not in sent
    _, stored = await _package(engine)
    assert stored["redactions"]["PERSON"] >= 1
    assert stored["redactions"]["COLLEGE"] >= 2
    assert stored["redactions"]["ACCOUNT"] >= 2


async def test_the_package_is_frozen_once(engine: AsyncEngine) -> None:
    """After a crash the same package is used, even if the files have changed meanwhile."""
    project = await _project(engine)

    async def crash(*_: object) -> None:
        raise ConnectionError

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("worker.runner.load_context", crash)
        with pytest.raises(ConnectionError):
            await process_next(engine, project.worker(), clock=at(NOW))
    _, first = await _package(engine)
    reads = project.storage.reads, project.github.requests
    project.storage.files.clear()
    assert await process_next(engine, project.worker(), clock=at(NOW + timedelta(hours=1)))
    assert (await _package(engine))[1] == first
    assert (project.storage.reads, project.github.requests) == reads
    assert (await outcome(engine))[0] == "AUTO_FINALIZED"


# ---------------------------------------------------------------- incomplete or missing evidence
async def test_incomplete_evidence_is_scored_but_a_judge_decides(engine: AsyncEngine) -> None:
    project = await _project(engine, {"report": REPORT, "broken": b"%PDF-1.7 broken"})
    worker = project.worker()
    await process_next(engine, worker, clock=at(NOW))
    assert await outcome(engine) == (
        "SENT_FOR_REVIEW",
        "PENDING_HUMAN_REVIEW",
        ["EVIDENCE_INCOMPLETE:F2:CORRUPT"],
    )
    assert calls(worker) == [1, 1]
    assert (await _package(engine))[1]["issues"] == ["F2:CORRUPT"]


async def test_a_private_repository_is_flagged_for_the_judge(engine: AsyncEngine) -> None:
    project = await _project(engine)
    project.github.status = 404
    await process_next(engine, project.worker(), clock=at(NOW))
    assert (await outcome(engine))[2] == ["EVIDENCE_INCOMPLETE:REPOSITORY:NOT_FOUND"]


async def test_tc05_a_submission_without_readable_evidence_gets_no_score(
    engine: AsyncEngine,
) -> None:
    project = await _project(engine, {"broken": b"%PDF-1.7 broken"}, github_url=None)
    worker = project.worker()
    await process_next(engine, worker, clock=at(NOW))
    assert await outcome(engine) == (
        "SENT_FOR_REVIEW",
        "PENDING_HUMAN_REVIEW",
        ["UNSUPPORTED", "EVIDENCE_INCOMPLETE:F1:CORRUPT"],
    )
    assert calls(worker) == [0, 0]
    assert await rows(engine, "SELECT id FROM evaluation_packages") == []
    (event,) = await events(engine, "submission.unsupported")
    assert event["details"]["issues"] == ["F1:CORRUPT"]
    stored = await rows(engine, "SELECT outcome, server_total, raw_output FROM evaluations")
    assert stored == [{"outcome": "MISSING", "server_total": None, "raw_output": None}] * 2


async def test_an_unsupported_submission_stays_unsupported_after_a_crash(
    engine: AsyncEngine,
) -> None:
    project = await _project(engine, {"broken": b"%PDF-1.7 broken"}, github_url=None)

    async def crash(*_: object) -> None:
        raise ConnectionError

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("worker.runner.load_context", crash)
        with pytest.raises(ConnectionError):
            await process_next(engine, project.worker(), clock=at(NOW))
    assert await rows(engine, "SELECT state FROM submissions") == [{"state": "UNSUPPORTED"}]
    project.storage.files["broken"] = REPORT
    await process_next(engine, project.worker(), clock=at(NOW + timedelta(hours=1)))
    assert (await outcome(engine))[2] == ["UNSUPPORTED", "EVIDENCE_INCOMPLETE:F1:CORRUPT"]


# ---------------------------------------------------------------- something outside is down
async def _job(engine: AsyncEngine) -> dict[str, Any]:
    (job,) = await rows(
        engine,
        "SELECT state, recoveries, postponements, not_before, locked_by FROM evaluation_jobs",
    )
    return dict(job)


async def _note(engine: AsyncEngine) -> str | None:
    """What the judge is told if there is no score."""
    (row,) = await rows(engine, "SELECT note FROM verification_results")
    note: str | None = row["note"]
    return note


async def test_a_job_waits_while_the_storage_is_down(engine: AsyncEngine) -> None:
    project = await _project(engine)
    project.storage.down = True
    worker = project.worker(postpone=(timedelta(minutes=5), timedelta(hours=1)))
    assert await process_next(engine, worker, clock=at(NOW))
    assert await _job(engine) == {
        "state": "PENDING",
        "recoveries": 0,
        "postponements": 1,
        "not_before": NOW + timedelta(minutes=5),
        "locked_by": None,
    }
    (event,) = await events(engine, "job.postponed")
    assert event["details"]["reason"] == "STORAGE_UNAVAILABLE"
    assert not await process_next(engine, worker, clock=at(NOW + timedelta(minutes=4)))

    project.storage.down = False
    assert await process_next(engine, worker, clock=at(NOW + timedelta(minutes=5)))
    assert await outcome(engine) == ("AUTO_FINALIZED", "AUTO_FINALIZED", [])
    assert (await _job(engine))["recoveries"] == 0  # waiting is not a crash


async def test_waiting_and_crashing_are_counted_apart(engine: AsyncEngine) -> None:
    project = await _project(engine)
    await change(engine, "UPDATE evaluation_jobs SET recoveries = :r", r=MAX_RECOVERIES)
    project.storage.down = True
    await process_next(engine, project.worker(), clock=at(NOW))
    assert (await _job(engine))["postponements"] == 1
    project.storage.down = False
    await process_next(engine, project.worker(), clock=at(NOW + timedelta(hours=1)))
    assert (await outcome(engine))[0] == "AUTO_FINALIZED"


async def test_a_job_waits_while_the_database_is_away(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await _project(engine)

    async def away(*_: object) -> None:
        raise ConnectionRefusedError

    with monkeypatch.context() as patch:
        patch.setattr("worker.runner.load_sources", away)
        assert await process_next(engine, project.worker(), clock=at(NOW))
    (event,) = await events(engine, "job.postponed")
    assert event["details"]["reason"] == "ConnectionRefusedError"
    assert await process_next(engine, project.worker(), clock=at(NOW + timedelta(hours=1)))
    assert (await outcome(engine))[0] == "AUTO_FINALIZED"


async def _run_until_finished(engine: AsyncEngine, project: Project) -> list[int]:
    """Run the job as often as it takes. Return how often each evaluator was called."""
    worker = project.worker()
    for number in range(len(worker.postpone) + 1):
        assert (await _job(engine))["state"] == "PENDING"
        assert await process_next(engine, worker, clock=at(NOW + timedelta(hours=2 * number)))
    assert (await _job(engine))["state"] != "PENDING"
    return calls(worker)


async def test_a_storage_that_stays_down_means_review_without_a_score(
    engine: AsyncEngine,
) -> None:
    project = await _project(engine)
    project.storage.down = True
    assert await _run_until_finished(engine, project) == [0, 0]
    # Nothing is known about the files, so this is not UNSUPPORTED.
    assert await outcome(engine) == (
        "SENT_FOR_REVIEW",
        "PENDING_HUMAN_REVIEW",
        ["VERIFICATION_MISSING"],
    )
    assert await _note(engine) == "the evidence could not be read: STORAGE_UNAVAILABLE"


async def test_a_github_limit_that_never_ends_is_flagged_and_the_files_are_scored(
    engine: AsyncEngine,
) -> None:
    project = await _project(engine)
    project.github.status = 429
    assert await _run_until_finished(engine, project) == [1, 1]
    assert (await outcome(engine))[2] == ["EVIDENCE_INCOMPLETE:REPOSITORY:RATE_LIMITED"]


async def test_an_outage_never_makes_a_submission_unsupported(engine: AsyncEngine) -> None:
    """The repository may hold everything. Nobody could look."""
    project = await _project(engine, {})
    project.github.status = 429
    assert await _run_until_finished(engine, project) == [0, 0]
    assert (await outcome(engine))[2] == [
        "VERIFICATION_MISSING",
        "EVIDENCE_INCOMPLETE:REPOSITORY:RATE_LIMITED",
    ]
    assert await _note(engine) == "the evidence could not be read"
    assert await events(engine, "submission.unsupported") == []


async def test_a_package_the_database_refuses_is_not_tried_again(engine: AsyncEngine) -> None:
    """Trying again cannot help, and every try reads everything once more."""
    project = await _project(engine)
    await change(
        engine,
        "INSERT INTO evaluation_packages (submission_id, rubric_id, package_hash, prompt_version, "
        "package_json) SELECT submission_id, rubric_id, "
        "'sha256:' || encode(sha256(convert_to('{}', 'UTF8')), 'hex'), 'p', '{}' "
        "FROM evaluation_jobs",
    )
    assert await process_next(engine, project.worker(), clock=at(NOW))
    assert (await outcome(engine))[2] == ["VERIFICATION_MISSING"]
    assert (await _note(engine) or "").endswith("IntegrityError (SQLSTATE 23505)")


# ---------------------------------------------------------------- fail closed
@pytest.mark.parametrize(
    ("damage", "note"),
    [
        ("DELETE FROM user_profiles", "the name of a team member is not known"),
        ("UPDATE user_profiles SET display_name = ' '", "the name of a team member is not known"),
        ("DELETE FROM team_members", "the name of a team member is not known"),
    ],
)
async def test_nothing_is_sent_if_a_name_could_not_be_removed(
    engine: AsyncEngine, damage: str, note: str
) -> None:
    project = await _project(engine)
    # Only the owner of the database can still do this to a submitted project.
    await change(engine, "ALTER TABLE team_members DISABLE TRIGGER USER")
    await change(engine, damage)
    worker = project.worker()
    await process_next(engine, worker, clock=at(NOW))
    assert (await outcome(engine))[2] == ["VERIFICATION_MISSING"]
    assert calls(worker) == [0, 0]
    assert await _note(engine) == note  # the judge sees why there is no score


async def _delete_text(engine: AsyncEngine) -> None:
    await change(engine, "ALTER TABLE submissions DISABLE TRIGGER USER")
    await change(
        engine,
        "UPDATE submissions SET raw_text_deleted_at = now(), abstract = NULL, "
        "alignment = NULL, technologies = NULL, github_url = NULL, demo_url = NULL",
    )
    await change(engine, "ALTER TABLE submissions ENABLE TRIGGER USER")


async def test_a_submission_whose_text_is_gone_is_not_read(engine: AsyncEngine) -> None:
    project = await _project(engine)
    await _delete_text(engine)
    await process_next(engine, project.worker(), clock=at(NOW))
    assert project.storage.reads == 0
    assert await _note(engine) == "the text of the submission has been deleted"


async def test_text_deleted_while_it_is_being_read_is_not_frozen(engine: AsyncEngine) -> None:
    project = await _project(engine)

    class Deleting(Storage):
        async def read(self, path: str) -> bytes | None:
            await _delete_text(engine)
            return await super().read(path)

    project.storage = Deleting(project.storage.files)
    await process_next(engine, project.worker(), clock=at(NOW))
    assert await rows(engine, "SELECT id FROM evaluation_packages") == []
    assert await _note(engine) == "the text of the submission has been deleted"


async def test_a_rubric_that_is_not_the_approved_one_is_not_used(engine: AsyncEngine) -> None:
    project = await _project(engine)
    await change(engine, "ALTER TABLE rubric_criteria DISABLE TRIGGER USER")
    await change(engine, "UPDATE rubric_criteria SET name = 'Changed' WHERE criterion_id = 'C1'")
    worker = project.worker()
    await process_next(engine, worker, clock=at(NOW))
    assert calls(worker) == [0, 0]
    (event,) = await events(engine, "job.evaluated")
    assert event["details"]["note"] == "the rubric does not match its approved fingerprint"


async def test_a_defect_while_building_means_review_and_leaks_nothing(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await _project(engine)

    def broken(_: object) -> None:
        msg = "secret student text"
        raise ZeroDivisionError(msg)

    monkeypatch.setattr("worker.building.build_package", broken)
    await process_next(engine, project.worker(), clock=at(NOW))
    (event,) = await events(engine, "job.evaluated")
    assert event["details"]["note"] == "the evidence could not be prepared: ZeroDivisionError"


async def test_a_worker_that_lost_the_job_freezes_nothing(engine: AsyncEngine) -> None:
    project = await _project(engine)

    class TakenOver(Storage):
        async def read(self, path: str) -> bytes | None:
            await change(engine, "UPDATE evaluation_jobs SET locked_by = 'another'")
            return await super().read(path)

    project.storage = TakenOver(project.storage.files)
    assert await process_next(engine, project.worker(), clock=at(NOW))
    assert await rows(engine, "SELECT id FROM evaluation_packages") == []
    assert (await _job(engine))["state"] == "PENDING"


# ---------------------------------------------------------------- what the database refuses
async def test_a_jobs_package_cannot_be_replaced(engine: AsyncEngine) -> None:
    """A second package would be a second chance (BR-09)."""
    project = await _project(engine)
    await process_next(engine, project.worker(), clock=at(NOW))
    for attack in (
        "UPDATE evaluation_jobs SET package_id = NULL",
        "UPDATE evaluation_jobs SET issues = '[\"x\"]'",
        "UPDATE evaluation_jobs SET idempotency_key = 'x'",
    ):
        with pytest.raises(DBAPIError, match="cannot be changed this way"):
            await change(engine, attack)


async def _ready_to_start(engine: AsyncEngine, *, approve: bool = True) -> Seed:
    async with engine.begin() as connection:
        seed = await seed_package(connection)
        if approve:
            await approve_rubric(connection, seed, sample_rubric())
    return seed


NEW_JOB = (
    "INSERT INTO evaluation_jobs (submission_id, rubric_id, package_id, idempotency_key) "
    "VALUES (:s, :r, :p, 'k')"
)


async def test_m1_a_job_needs_an_approved_rubric_of_its_own_hackathon(engine: AsyncEngine) -> None:
    draft = await _ready_to_start(engine, approve=False)
    other = await _ready_to_start(engine)
    for rubric in (draft.rubric, other.rubric):
        with pytest.raises(DBAPIError, match="needs the approved rubric of its hackathon"):
            await change(engine, NEW_JOB, s=draft.submission, r=rubric, p=None)


async def test_the_list_of_problems_is_written_once(engine: AsyncEngine) -> None:
    """Otherwise it could be emptied before the result becomes final."""
    seed = await _ready_to_start(engine)
    await change(engine, NEW_JOB, s=seed.submission, r=seed.rubric, p=None)
    await change(engine, "UPDATE evaluation_jobs SET issues = '[\"F1:CORRUPT\"]'")
    for attack in ("issues = '[]'", f"package_id = '{seed.package}'"):
        with pytest.raises(DBAPIError, match="cannot be changed this way"):
            await change(engine, f"UPDATE evaluation_jobs SET {attack}")


async def test_a_submission_has_one_package(engine: AsyncEngine) -> None:
    await _ready_to_start(engine)
    with pytest.raises(DBAPIError, match="uq_evaluation_packages_submission_id"):
        await change(
            engine,
            "INSERT INTO evaluation_packages (submission_id, rubric_id, package_hash, "
            "prompt_version, package_json) SELECT submission_id, rubric_id, "
            "'sha256:' || encode(sha256(convert_to('{}', 'UTF8')), 'hex'), 'p', '{}' "
            "FROM evaluation_packages",
        )


@pytest.mark.parametrize(
    ("table", "damage"),
    [
        ("evaluation_jobs", "UPDATE evaluation_jobs SET issues = '[\"TRUNCATED\"]'"),
        ("verification_results", "DELETE FROM verification_results"),
        (
            "evaluations",
            "UPDATE evaluations SET validation_status = 'INVALID', server_total = NULL,"
            " reported_total = NULL WHERE evaluator = 'B'",
        ),
        (None, ""),
    ],
    ids=["incomplete evidence", "no decision", "one invalid output", "nothing wrong"],
)
async def test_a_job_is_final_only_with_the_proof(
    engine: AsyncEngine, table: str | None, damage: str
) -> None:
    """Two valid outputs, a decision and complete evidence, whatever the application says."""
    project = await _project(engine)
    await process_next(engine, project.worker(), clock=at(NOW))
    for name, sql in (
        ("evaluation_jobs", "UPDATE evaluation_jobs SET state = 'PENDING'"),
        (table, damage),
    ):
        if name is not None:
            await change(engine, f"ALTER TABLE {name} DISABLE TRIGGER USER")
            await change(engine, sql)
            await change(engine, f"ALTER TABLE {name} ENABLE TRIGGER USER")
    finish = "UPDATE evaluation_jobs SET state = 'AUTO_FINALIZED'"
    if table is None:
        await change(engine, finish)
        return
    with pytest.raises(DBAPIError, match="final only with two valid outputs"):
        await change(engine, finish)


async def test_a_hackathon_has_one_approved_rubric(engine: AsyncEngine) -> None:
    seed = await _ready_to_start(engine)
    second = uuid.uuid4()
    await change(
        engine,
        "INSERT INTO rubrics (id, hackathon_id, version) VALUES (:r, :h, 'v2')",
        r=second,
        h=seed.hackathon,
    )
    other = replace(seed, rubric=second)
    rubric = sample_rubric().model_copy(update={"version": "2"})
    async with engine.connect() as connection:
        with pytest.raises(DBAPIError, match="uq_rubrics_one_approved"):
            await approve_rubric(connection, other, rubric)
