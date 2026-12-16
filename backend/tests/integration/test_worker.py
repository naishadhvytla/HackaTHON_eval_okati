"""The worker against a real Postgres: one job in, one stored and audited decision out.

Covers TC-08 (no duplicates), TC-16 (failures reach review), TC-25 (audit rollback), NFR-02
(concurrency), NFR-04 (recovery), NFR-11 (traceability) and BD-14 (budget cap).
"""

import asyncio
import contextlib
import logging
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

import app.db.results
from app.audit.store import append_audit, verify_stored_chain
from app.config import ModelPrice
from app.db.jobs import (
    MAX_RECOVERIES,
    claim_next_job,
    database_time,
    load_context,
)
from app.evaluation.adapters import CallResult, FixtureEvaluator
from app.evaluation.budget import estimate_job_cost
from app.evaluation.prompts import PROMPT_VERSION, Message, prompt_length
from app.evaluation.retry import RetryPolicy
from app.evaluation.start import start_evaluation
from app.intake.gather import NotReadyError
from app.package.hashing import package_hash
from app.verification.outcomes import FailureKind
from tests.support.builders import (
    A80,
    A82,
    B85,
    B85_01,
    output_dict,
    raw_output,
    sample_package,
    to_json,
)
from tests.support.database import Seed, seed_ready
from tests.support.worker import (
    FAST,
    NOW,
    PRICES,
    Evaluator,
    at,
    calls,
    change,
    config,
    events,
    outcome,
    ready,
    rows,
    start,
    use_package,
)
from worker.runner import WorkerConfig, lease_for, process_next, run_worker

pytestmark = pytest.mark.integration
LEASE = lease_for(FAST.retry)


# ---------------------------------------------------------------- the normal path
async def test_an_agreeing_pair_is_finalized_and_fully_traceable(engine: AsyncEngine) -> None:
    await ready(engine)
    assert await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    (row,) = await rows(
        engine,
        "SELECT j.state, s.state AS submission, v.decision, v.reasons, v.sa, v.sb, v.d, "
        "v.final_score, v.method, p.package_hash, p.prompt_version, r.version, "
        "array_agg(e.model_requested || '/' || e.provider ORDER BY e.evaluator) AS models "
        "FROM verification_results v JOIN evaluation_jobs j ON j.id = v.job_id "
        "JOIN submissions s ON s.id = j.submission_id "
        "JOIN evaluation_packages p ON p.id = j.package_id JOIN rubrics r ON r.id = p.rubric_id "
        "JOIN evaluations e ON e.job_id = j.id GROUP BY j.id, s.id, v.id, p.id, r.id",
    )
    package = sample_package()
    assert row == {
        "state": "AUTO_FINALIZED",
        "submission": "AUTO_FINALIZED",
        "decision": "AUTO_FINALIZED",
        "reasons": [],
        "sa": Decimal(82),
        "sb": Decimal(85),
        "d": Decimal(3),
        "final_score": Decimal("83.5"),
        "method": "MEAN_OF_TWO",
        "package_hash": package_hash(package),
        "prompt_version": PROMPT_VERSION,
        "version": package.rubric.version,
        "models": ["model-a/provider-a", "model-b/provider-b"],
    }


async def test_every_criterion_and_reference_is_stored(engine: AsyncEngine) -> None:
    await ready(engine)
    await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    stored = await rows(
        engine,
        "SELECT e.evaluator, c.criterion_id, c.score, r.unit_id FROM evaluations e "
        "JOIN criterion_scores c ON c.evaluation_id = e.id "
        "JOIN evidence_references r ON r.criterion_score_id = c.id",
    )
    expected = {("A", k, Decimal(v)) for k, v in A82.items()}
    expected |= {("B", k, Decimal(v)) for k, v in B85.items()}
    assert {(r["evaluator"], r["criterion_id"], r["score"]) for r in stored} == expected


async def test_the_audit_chain_tells_the_whole_story(engine: AsyncEngine) -> None:
    await ready(engine)
    await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    story = await events(engine)
    assert [e["action"] for e in story] == [
        "evaluation.started",
        "job.claimed",
        "job.sent",
        "job.evaluated",
    ]
    details = story[-1]["details"]
    assert details["path"] == ["A_DONE", "B_DONE", "VERIFIED", "AUTO_FINALIZED"]
    assert details["package_hash"] == package_hash(sample_package())
    assert details["final_score"] == "83.5"
    assert details["submission_state"] == "AUTO_FINALIZED"
    async with engine.connect() as connection:
        assert (await verify_stored_chain(connection)).ok


async def test_auto_finalization_is_off_by_default(engine: AsyncEngine) -> None:
    await ready(engine)
    worker = config(raw_output(A82), raw_output(B85))
    default = WorkerConfig(
        evaluators=worker.evaluators,
        providers=worker.providers,
        storage=worker.storage,
        github=worker.github,
    )
    await process_next(engine, default, clock=at(NOW))
    assert await outcome(engine) == (
        "SENT_FOR_REVIEW",
        "PENDING_HUMAN_REVIEW",
        ["AUTO_FINALIZATION_DISABLED"],
    )


async def test_a_difference_of_5_01_is_sent_for_review(engine: AsyncEngine) -> None:
    await ready(engine)
    await process_next(engine, config(raw_output(A80), raw_output(B85_01)), clock=at(NOW))
    assert await outcome(engine) == (
        "SENT_FOR_REVIEW",
        "PENDING_HUMAN_REVIEW",
        ["D_ABOVE_THRESHOLD"],
    )


# ---------------------------------------------------------------- outputs are kept as they came
async def test_an_invalid_output_is_kept_exactly_with_the_gate_it_failed(
    engine: AsyncEngine,
) -> None:
    await ready(engine)
    wrong_total = raw_output(A82, reported_total="90")
    await process_next(engine, config(wrong_total, raw_output(B85)), clock=at(NOW))
    (row,) = await rows(
        engine,
        "SELECT e.id, e.raw_output, e.validation_status, e.gates, e.server_total, "
        "(SELECT count(*) FROM criterion_scores c WHERE c.evaluation_id = e.id) AS scores "
        "FROM evaluations e WHERE evaluator = 'A'",
    )
    assert row["raw_output"] == wrong_total
    assert row["validation_status"] == "INVALID"
    assert [(g["gate"], g["reasons"]) for g in row["gates"] if g["status"] == "FAILED"] == [
        (7, ["TOTAL_MISMATCH"])
    ]
    assert (row["server_total"], row["scores"]) == (None, 0)
    assert (await outcome(engine))[2] == ["EVALUATOR_A_INVALID"]


async def test_output_no_text_column_can_hold_is_still_kept_exactly(engine: AsyncEngine) -> None:
    await ready(engine)
    hostile = f"not json {chr(0)} {chr(0xD800)} é"
    await process_next(engine, config(hostile, raw_output(B85)), clock=at(NOW))
    (row,) = await rows(
        engine, "SELECT raw_output, attempts FROM evaluations WHERE evaluator = 'A'"
    )
    assert row["raw_output"] == hostile
    assert [a["raw_text"] for a in row["attempts"]] == [hostile] * 3


async def test_a_hostile_reported_model_name_cannot_block_the_result(engine: AsyncEngine) -> None:
    await ready(engine)
    name = f"model{chr(0)}{chr(0xD800)}" + "x" * 5000
    worker = config(
        "",
        "",
        evaluators=(
            Evaluator("model-a", raw_output(A82), reported_model=name),
            Evaluator("model-b", raw_output(B85)),
        ),
    )
    await process_next(engine, worker, clock=at(NOW))
    (row,) = await rows(
        engine, "SELECT model_reported, attempts FROM evaluations WHERE evaluator = 'A'"
    )
    assert row["model_reported"] == ("model??" + "x" * 5000)[:200]
    assert row["attempts"][0]["reported_model"] == name
    assert (await outcome(engine))[0] == "AUTO_FINALIZED"


async def test_a_reported_total_within_the_tolerance_can_be_stored(engine: AsyncEngine) -> None:
    # Gate 7 accepts a reported total up to 0.01 away, so 100.01 is VALID for a perfect score.
    await ready(engine)
    full = {c.criterion_id: c.max_marks for c in sample_package().rubric.criteria}
    worker = config(raw_output(full, reported_total="100.01"), raw_output(full))
    await process_next(engine, worker, clock=at(NOW))
    assert (await outcome(engine))[0] == "AUTO_FINALIZED"


async def test_a_valid_output_may_cite_no_evidence_if_it_says_why(engine: AsyncEngine) -> None:
    await ready(engine)
    data = output_dict(A82)
    for criterion in data["criteria"]:
        criterion["evidence_refs"] = []
        criterion["insufficient_evidence"] = True
        criterion["insufficient_evidence_reason"] = "The submission does not show this."
    await process_next(engine, config(to_json(data), raw_output(B85)), clock=at(NOW))
    (row,) = await rows(
        engine,
        "SELECT e.validation_status, count(c.id) AS scores, count(r.id) AS refs FROM evaluations e "
        "JOIN criterion_scores c ON c.evaluation_id = e.id "
        "LEFT JOIN evidence_references r ON r.criterion_score_id = c.id "
        "WHERE e.evaluator = 'A' GROUP BY e.id",
    )
    assert row == {"validation_status": "VALID", "scores": len(A82), "refs": 0}


# ---------------------------------------------------------------- TC-08: never twice
async def test_tc08_starting_an_evaluation_twice_makes_one_job(engine: AsyncEngine) -> None:
    seed = await ready(engine)
    _, created_again = await start(engine, seed)
    worker = config(raw_output(A82), raw_output(B85))
    assert not created_again
    assert await process_next(engine, worker, clock=at(NOW))
    assert not await process_next(engine, worker, clock=at(NOW + timedelta(days=1)))
    assert calls(worker) == [1, 1]


async def test_tc08_a_retry_after_a_timeout_is_still_one_evaluation(engine: AsyncEngine) -> None:
    await ready(engine)
    worker = config(raw_output(A82), FailureKind.TIMEOUT, raw_output(B85))
    await process_next(engine, worker, clock=at(NOW))
    stored = await rows(engine, "SELECT evaluator, attempts FROM evaluations ORDER BY evaluator")
    assert [(r["evaluator"], [a["outcome"] for a in r["attempts"]]) for r in stored] == [
        ("A", ["OK"]),
        ("B", ["TIMEOUT", "OK"]),
    ]


async def test_tc16_an_evaluator_that_always_times_out_means_review(engine: AsyncEngine) -> None:
    await ready(engine)
    await process_next(engine, config(raw_output(A82), FailureKind.TIMEOUT), clock=at(NOW))
    assert await outcome(engine) == (
        "SENT_FOR_REVIEW",
        "PENDING_HUMAN_REVIEW",
        ["EVALUATOR_B_FAILED:TIMEOUT"],
    )


# ---------------------------------------------------------------- starting an evaluation
async def _start_but_commit_after_an_error(engine: AsyncEngine, seed: Seed) -> None:
    """A caller that turns the error into a reply and still commits its transaction."""
    async with engine.begin() as connection:
        with pytest.raises(
            ValueError,
            match=r"not been submitted|Approve a rubric|not in its evaluation stage|spot check",
        ):
            await start_evaluation(
                connection,
                submission_id=seed.submission,
                actor_id="u",
                actor_role="ORGANIZER",
                now=NOW,
            )


@pytest.mark.parametrize(
    "before",
    [
        "UPDATE submissions SET state = 'UNDER_EVALUATION'",
        "UPDATE rubrics SET state = 'SUPERSEDED'",
        "UPDATE hackathons SET state = 'COMPLETED'",
        # A job that finished after the draw could never be checked (DEC-71).
        "UPDATE hackathons SET spot_check_drawn_at = now()",
    ],
)
async def test_a_refused_start_never_leaves_a_job_behind(engine: AsyncEngine, before: str) -> None:
    async with engine.begin() as connection:
        seed = await seed_ready(connection, sample_package())
    await change(engine, before)
    await _start_but_commit_after_an_error(engine, seed)
    assert await rows(engine, "SELECT id FROM evaluation_jobs") == []


async def test_a_submission_that_does_not_exist_cannot_be_started(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        seed = await seed_ready(connection, sample_package())
    with pytest.raises(LookupError):
        await start(engine, replace(seed, submission=uuid.uuid4()))


async def test_two_starts_at_once_make_one_job(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        seed = await seed_ready(connection, sample_package())
    (job, first), (same_job, second) = await asyncio.gather(
        start(engine, seed), start(engine, seed)
    )
    assert job == same_job
    assert {first, second} == {True, False}
    assert len(await events(engine, "evaluation.started")) == 1


async def test_the_database_allows_one_job_per_submission(engine: AsyncEngine) -> None:
    await ready(engine)
    with pytest.raises(IntegrityError, match="uq_evaluation_jobs_submission_id"):
        await change(
            engine,
            "INSERT INTO evaluation_jobs (submission_id, rubric_id, idempotency_key) "
            "SELECT submission_id, rubric_id, 'another key' FROM evaluation_jobs",
        )


async def test_a_package_of_another_submission_is_refused(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        first = await seed_ready(connection, sample_package())
        second = await seed_ready(connection, sample_package(), like=first)
    await start(engine, first)
    with pytest.raises(IntegrityError, match="fk_evaluation_jobs_package"):
        await use_package(engine, replace(first, package=second.package))


async def test_the_job_is_kept_while_its_result_is_saved(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the lease ran out during a slow save, another worker would evaluate again (BR-09)."""
    await ready(engine)
    moment = [NOW]

    async def clock(_: AsyncConnection) -> datetime:
        return moment[0]

    async def take_long() -> None:
        moment[0] = NOW + LEASE - timedelta(seconds=1)

    leases: list[datetime] = []

    async def flaky(*args: Any, **kwargs: Any) -> Any:
        if not leases:
            (job,) = await rows(engine, "SELECT locked_until FROM evaluation_jobs")
            leases.append(job["locked_until"])
            raise ConnectionError
        return await append_audit(*args, **kwargs)

    monkeypatch.setattr(app.db.results, "append_audit", flaky)
    a = Evaluator("model-a", raw_output(A82), before=take_long)
    worker = config("", "", evaluators=(a, Evaluator("model-b", raw_output(B85))))
    await process_next(engine, worker, clock=clock)
    assert leases[0] >= moment[0] + timedelta(minutes=2)
    assert (await outcome(engine))[0] == "AUTO_FINALIZED"


# ---------------------------------------------------------------- TC-25: audit or nothing
async def test_tc25_if_the_audit_write_fails_no_result_is_stored(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ready(engine)

    attempts: list[int] = []

    async def broken(*_: object, **__: object) -> None:
        attempts.append(1)
        msg = "audit storage failed"
        raise RuntimeError(msg)

    monkeypatch.setattr(app.db.results, "append_audit", broken)
    with pytest.raises(RuntimeError, match="audit storage failed"):
        await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    (row,) = await rows(
        engine,
        "SELECT (SELECT count(*) FROM evaluations) AS evaluations, "
        "(SELECT count(*) FROM verification_results) AS results, "
        "(SELECT state FROM evaluation_jobs) AS job, (SELECT state FROM submissions) AS submission",
    )
    assert row == {
        "evaluations": 0,
        "results": 0,
        "job": "PENDING",
        "submission": "UNDER_EVALUATION",
    }
    assert len(attempts) == 4  # the result three times, then the job without its result


async def test_a_brief_database_problem_does_not_call_the_evaluators_again(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ready(engine)
    problems = [ConnectionError("connection lost"), ConnectionError("connection lost")]

    async def flaky(*args: Any, **kwargs: Any) -> Any:
        if problems:
            raise problems.pop()
        return await append_audit(*args, **kwargs)

    monkeypatch.setattr(app.db.results, "append_audit", flaky)
    worker = config(raw_output(A82), raw_output(B85))
    await process_next(engine, worker, clock=at(NOW))
    assert (await outcome(engine))[0] == "AUTO_FINALIZED"
    assert calls(worker) == [1, 1]


@pytest.mark.parametrize(
    ("moved_to", "ends_as"),
    [
        (["UNSUPPORTED"], "PENDING_HUMAN_REVIEW"),
        (["PENDING_HUMAN_REVIEW", "FINALIZED"], "FINALIZED"),
    ],
)
async def test_a_result_that_can_never_be_stored_goes_to_review_and_is_not_rerun(
    engine: AsyncEngine, moved_to: list[str], ends_as: str
) -> None:
    """Re-running it could turn a pair more than 5 marks apart into a closer one (BR-09)."""
    await ready(engine)

    async def move() -> None:
        for state in moved_to:
            await change(engine, "UPDATE submissions SET state = :s", s=state)

    a = Evaluator("model-a", raw_output(A82), before=move)
    worker = config("", "", evaluators=(a, Evaluator("model-b", raw_output(B85))))
    assert await process_next(engine, worker, clock=at(NOW))
    assert not await process_next(engine, worker, clock=at(NOW + timedelta(days=1)))
    assert await outcome(engine) == ("SENT_FOR_REVIEW", ends_as, ["VERIFICATION_MISSING"])
    assert len(a.calls) == 1
    (event,) = await events(engine, "job.evaluated")
    assert event["details"]["note"] == "the result could not be stored: IllegalTransitionError"


# ---------------------------------------------------------------- NFR-04: crashes and leases
async def test_a_crashed_workers_job_is_recovered(engine: AsyncEngine) -> None:
    await ready(engine)
    async with engine.begin() as connection:  # this worker stops right after claiming
        assert await claim_next_job(connection, worker_id="crashed", now=NOW, lease=LEASE)
    worker = config(raw_output(A82), raw_output(B85))
    assert not await process_next(engine, worker, clock=at(NOW + LEASE))
    assert await process_next(engine, worker, clock=at(NOW + LEASE + timedelta(seconds=1)))
    (job,) = await rows(engine, "SELECT state, recoveries, locked_by FROM evaluation_jobs")
    assert job == {"state": "AUTO_FINALIZED", "recoveries": 1, "locked_by": None}


async def test_a_job_whose_worker_keeps_stopping_goes_to_review_unsent(
    engine: AsyncEngine,
) -> None:
    await ready(engine)
    await change(
        engine,
        "UPDATE evaluation_jobs SET recoveries = :r, locked_by = 'x', locked_until = :t",
        r=MAX_RECOVERIES,
        t=NOW - timedelta(seconds=1),
    )
    worker = config(raw_output(A82), raw_output(B85))
    await process_next(engine, worker, clock=at(NOW))
    state, _, reasons = await outcome(engine)
    assert state == "SENT_FOR_REVIEW"
    assert "EVALUATOR_A_FAILED:RECOVERY_EXHAUSTED" in reasons
    (row,) = await rows(engine, "SELECT note FROM verification_results")
    assert row["note"] == "the worker stopped too often while it had this job"
    assert calls(worker) == [0, 0]


@pytest.mark.parametrize("new_worker_finishes", [True, False])
async def test_a_worker_that_lost_its_lease_stores_nothing(
    engine: AsyncEngine, caplog: pytest.LogCaptureFixture, new_worker_finishes: bool
) -> None:
    await ready(engine)
    later = NOW + LEASE + timedelta(seconds=1)
    winner = config(raw_output(A82), raw_output(B85))

    async def take_over() -> None:
        if new_worker_finishes:
            await process_next(engine, winner, clock=at(later))
            return
        async with engine.begin() as connection:
            assert await claim_next_job(connection, worker_id="new", now=later, lease=LEASE)

    slow = config(
        "",
        "",
        evaluators=(
            Evaluator("model-a", raw_output(A80), before=take_over),
            Evaluator("model-b", raw_output(B85_01)),
        ),
    )
    with caplog.at_level(logging.WARNING, logger="dual_lens"):
        assert await process_next(engine, slow, clock=at(NOW))
    assert "taken over" in caplog.text
    (job,) = await rows(engine, "SELECT state, locked_by FROM evaluation_jobs")
    stored = await rows(engine, "SELECT sa, sb FROM verification_results")
    if new_worker_finishes:
        assert job == {"state": "AUTO_FINALIZED", "locked_by": None}
        assert stored == [{"sa": Decimal(82), "sb": Decimal(85)}]
    else:
        assert job == {"state": "PENDING", "locked_by": "new"}
        assert stored == []


async def test_leases_use_the_databases_clock(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        first = await database_time(connection)
        second = await database_time(connection)
    assert first.tzinfo is not None
    assert first < second  # the real time, not the start of the transaction


async def test_a_job_that_cannot_be_prepared_does_not_block_the_queue(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await ready(engine)
    await ready(engine, like=first)
    lengths: list[int | Exception] = [1000, ZeroDivisionError("secret student text")]

    def flaky(_: object) -> int:
        length = lengths.pop()
        if isinstance(length, Exception):
            raise length
        return length

    monkeypatch.setattr("worker.runner.prompt_length", flaky)
    worker = config(raw_output(A82), raw_output(B85))
    assert await process_next(engine, worker, clock=at(NOW))
    assert await process_next(engine, worker, clock=at(NOW))
    finished = await rows(engine, "SELECT state FROM evaluation_jobs ORDER BY created_at")
    assert [r["state"] for r in finished] == ["SENT_FOR_REVIEW", "AUTO_FINALIZED"]
    notes = [e["details"]["note"] for e in await events(engine, "job.evaluated")]
    assert notes == ["the job could not be prepared: ZeroDivisionError", ""]


async def test_a_claim_survives_an_error_so_other_jobs_go_first(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    first = await ready(engine)
    await ready(engine, like=first)

    async def broken(*_: object) -> None:
        raise ConnectionError

    worker = config(raw_output(A82), raw_output(B85))
    with monkeypatch.context() as patch:
        patch.setattr("worker.runner.load_context", broken)
        with pytest.raises(ConnectionError):
            await process_next(engine, worker, clock=at(NOW))
    (claimed,) = await rows(engine, "SELECT id FROM evaluation_jobs WHERE locked_by IS NOT NULL")
    assert f"job {claimed['id']}" in caplog.text
    assert await process_next(engine, worker, clock=at(NOW))
    finished = await rows(engine, "SELECT id FROM evaluation_jobs WHERE state <> 'PENDING'")
    assert claimed not in finished
    assert len(finished) == 1


def test_the_lease_outlasts_the_slowest_possible_evaluation() -> None:
    # 3 attempts of 120 s plus backoffs of 1.5 s and 2.5 s, plus a minute to save the result.
    assert lease_for(RetryPolicy()) == timedelta(seconds=3 * 120 + 1.5 + 2.5 + 60)


async def test_a_claim_lasts_until_the_slowest_possible_package_is_ready(
    engine: AsyncEngine,
) -> None:
    async with engine.begin() as connection:
        seed = await seed_ready(connection, sample_package())
    await start(engine, seed)

    claimed: list[datetime] = []

    async def look(*_: object, **__: object) -> None:
        (job,) = await rows(engine, "SELECT locked_until FROM evaluation_jobs")
        claimed.append(job["locked_until"])
        reason = "SEEN"
        raise NotReadyError(reason)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("worker.runner.load_sources", look)
        await process_next(engine, config("", ""), clock=at(NOW))
    # GitHub, five files of 30 s in storage and 60 s in the reader, building, and a margin.
    assert claimed == [NOW + timedelta(seconds=90 + 5 * (30 + 60) + 180 + 60)]


# ---------------------------------------------------------------- jobs that are never sent
@pytest.mark.parametrize(
    ("cap", "prices", "sent"),
    [
        ("100", PRICES, True),
        ("0.000001", PRICES, False),
        ("100", {}, False),  # unknown price: the cost cannot be estimated, so fail closed
        (None, {}, True),
    ],
)
async def test_the_budget_cap_is_checked_before_anything_is_sent(
    engine: AsyncEngine, cap: str | None, prices: dict[str, ModelPrice], sent: bool
) -> None:
    await ready(engine)
    await change(engine, "UPDATE hackathons SET budget_cap = CAST(:cap AS numeric)", cap=cap)
    worker = config(raw_output(A82), raw_output(B85), prices=prices)
    await process_next(engine, worker, clock=at(NOW))
    state, _, reasons = await outcome(engine)
    assert calls(worker) == ([1, 1] if sent else [0, 0])
    assert (state, reasons) == (
        ("AUTO_FINALIZED", []) if sent else ("SENT_FOR_REVIEW", ["BUDGET_CAP"])
    )


async def test_a_second_job_waits_while_the_first_checks_the_budget(engine: AsyncEngine) -> None:
    first = await ready(engine)
    await ready(engine, like=first)

    async def claim_and_load(connection: AsyncConnection, worker: str) -> None:
        job = await claim_next_job(connection, worker_id=worker, now=NOW, lease=LEASE)
        assert job is not None
        await load_context(connection, job)

    async def second_worker() -> None:
        async with engine.begin() as connection:
            await claim_and_load(connection, "second")

    async with engine.begin() as connection:
        await claim_and_load(connection, "first")
        waiting = asyncio.create_task(second_worker())
        done, _ = await asyncio.wait({waiting}, timeout=0.5)
        assert not done
    await waiting


async def test_a_running_job_has_already_reserved_its_share_of_the_budget(
    engine: AsyncEngine,
) -> None:
    first = await ready(engine)
    await ready(engine, like=first)
    estimate = estimate_job_cost(
        prompt_chars=prompt_length(sample_package()),
        prices=PRICES,
        models=("model-a", "model-b"),
        max_attempts=3,
    )
    assert estimate is not None
    await change(engine, "UPDATE hackathons SET budget_cap = :c", c=estimate * Decimal("1.5"))
    second = config(raw_output(A82), raw_output(B85), prices=PRICES)

    async def meanwhile() -> None:
        await process_next(engine, second, clock=at(NOW))

    a = Evaluator("model-a", raw_output(A82), before=meanwhile)
    running = config("", "", evaluators=(a, Evaluator("model-b", raw_output(B85))), prices=PRICES)
    await process_next(engine, running, clock=at(NOW))
    assert calls(second) == [0, 0]
    stored = await rows(engine, "SELECT reasons FROM verification_results ORDER BY reasons::text")
    assert [r["reasons"] for r in stored] == [["BUDGET_CAP"], []]


async def test_the_estimate_is_replaced_by_the_actual_cost(engine: AsyncEngine) -> None:
    await ready(engine)
    worker = config(
        "",
        "",
        evaluators=(
            Evaluator("model-a", raw_output(A82), tokens=(1000, 100)),
            Evaluator("model-b", raw_output(B85), tokens=(2000, 50)),
        ),
        prices=PRICES,
    )
    await process_next(engine, worker, clock=at(NOW))
    (job,) = await rows(engine, "SELECT cost FROM evaluation_jobs")
    # A: (1000 * 3 + 100 * 15) / 1e6 = 0.0045. B: (2000 * 1 + 50 * 4) / 1e6 = 0.0022.
    assert job["cost"] == Decimal("0.0067")


async def test_an_unsupported_submission_is_never_sent(engine: AsyncEngine) -> None:
    await ready(engine)
    await change(engine, "UPDATE submissions SET state = 'UNSUPPORTED'")
    worker = config(raw_output(A82), raw_output(B85))
    await process_next(engine, worker, clock=at(NOW))
    assert await outcome(engine) == ("SENT_FOR_REVIEW", "PENDING_HUMAN_REVIEW", ["UNSUPPORTED"])
    assert calls(worker) == [0, 0]


async def test_a_package_frozen_for_another_prompt_version_is_not_sent(
    engine: AsyncEngine,
) -> None:
    await ready(engine, prompt_version="dual-lens-eval-0.9")
    worker = config(raw_output(A82), raw_output(B85))
    await process_next(engine, worker, clock=at(NOW))
    assert (await outcome(engine))[2] == ["VERIFICATION_MISSING"]
    assert calls(worker) == [0, 0]


async def _assert_not_sent(engine: AsyncEngine, note: str) -> None:
    worker = config(raw_output(A82), raw_output(B85))
    await process_next(engine, worker, clock=at(NOW))
    assert (await outcome(engine))[2] == ["VERIFICATION_MISSING"]
    assert calls(worker) == [0, 0]
    (event,) = await events(engine, "job.evaluated")
    assert event["details"]["note"] == note
    assert await events(engine, "job.sent") == []


async def test_a_stored_package_that_is_not_a_package_is_not_sent(engine: AsyncEngine) -> None:
    await ready(engine)
    await change(engine, "ALTER TABLE evaluation_packages DISABLE TRIGGER USER")
    await change(
        engine,
        "UPDATE evaluation_packages SET package_json = '{}', "
        "package_hash = 'sha256:' || encode(sha256(convert_to('{}', 'UTF8')), 'hex')",
    )
    await _assert_not_sent(engine, "the stored package cannot be read")


async def test_a_stored_package_with_another_hash_is_not_sent(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ready(engine)
    monkeypatch.setattr("worker.runner.package_hash", lambda _: "sha256:other")
    await _assert_not_sent(engine, "the stored package does not match its hash")


async def test_a_package_with_another_rubric_than_the_approved_one_is_not_sent(
    engine: AsyncEngine,
) -> None:
    await ready(engine)
    await change(engine, "ALTER TABLE rubrics DISABLE TRIGGER USER")
    await change(engine, "UPDATE rubrics SET fingerprint = 'another'")
    await _assert_not_sent(engine, "the stored package does not use the approved rubric")


async def test_a_package_whose_text_was_deleted_is_not_sent(engine: AsyncEngine) -> None:
    await ready(engine)
    await change(engine, "ALTER TABLE evaluation_packages DISABLE TRIGGER USER")
    await change(engine, "UPDATE evaluation_packages SET package_json = NULL")
    await _assert_not_sent(engine, "the job has no package")


async def test_an_unexpected_error_while_evaluating_means_review(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ready(engine)

    async def broken(*_: object, **__: object) -> None:
        msg = "secret student text"
        raise ZeroDivisionError(msg)

    monkeypatch.setattr("worker.runner.evaluate", broken)
    await process_next(engine, config(raw_output(A82), raw_output(B85)), clock=at(NOW))
    assert (await outcome(engine))[2] == ["VERIFICATION_MISSING"]
    (event,) = await events(engine, "job.evaluated")
    assert event["details"]["note"] == "the evaluation failed: ZeroDivisionError"


# ---------------------------------------------------------------- NFR-02: the worker loop
@dataclass
class Busy:
    """Counts how many calls run at the same time. The first one waits for a second one."""

    model: str
    raw: str
    running: int = 0
    most: int = 0
    together: asyncio.Event = field(default_factory=asyncio.Event)

    async def call(self, messages: list[Message]) -> CallResult:
        self.running += 1
        self.most = max(self.most, self.running)
        if self.running > 1:
            self.together.set()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.together.wait(), timeout=10)
        await asyncio.sleep(0.05)  # time for one job too many to show up
        self.running -= 1
        return await FixtureEvaluator(self.model, [self.raw]).call(messages)


async def _run_until_done(engine: AsyncEngine, worker: WorkerConfig, jobs: int) -> None:
    stop = asyncio.Event()
    running = asyncio.create_task(run_worker(engine, worker, stop))
    async with asyncio.timeout(30):
        while len(await rows(engine, "SELECT id FROM verification_results")) < jobs:  # noqa: ASYNC110 - the database has no event to wait for
            await asyncio.sleep(0.05)
    stop.set()
    await running


async def test_concurrency_limit(engine: AsyncEngine) -> None:
    first = await ready(engine)
    for _ in range(5):
        await ready(engine, like=first)
    a, b = Busy("model-a", raw_output(A82)), Busy("model-b", raw_output(B85))
    worker = config("", "", evaluators=(a, b), concurrency=2)
    await _run_until_done(engine, worker, jobs=6)
    assert (a.most, b.most) == (2, 2)


async def test_one_failing_job_does_not_stop_the_worker_or_leak_text(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    await ready(engine)
    real = process_next
    failures = iter([ValueError("secret student text")])

    async def flaky(*args: Any, **kwargs: Any) -> bool:
        for failure in failures:
            raise failure
        return await real(*args, **kwargs)

    monkeypatch.setattr("worker.runner.process_next", flaky)
    worker = config(raw_output(A82), raw_output(B85), concurrency=1)
    with caplog.at_level(logging.INFO, logger="dual_lens"):
        await _run_until_done(engine, worker, jobs=1)
    assert "ValueError" in caplog.text
    assert "secret student text" not in caplog.text
