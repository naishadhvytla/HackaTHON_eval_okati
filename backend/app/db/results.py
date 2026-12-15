"""Storing a finished job: results, states and audit event in one transaction (FR-18, TC-25).

``record_result`` runs inside the caller's transaction. If any part of it fails, including the
audit append, nothing is stored: the job stays PENDING and is recovered when its lease expires.

It stores a result only for the worker that still holds the lease. A worker that was too slow and
lost its job gets ``LeaseLostError``, so a job never has two results.

A job can always be sent for review, whatever has happened to its submission meanwhile.
Otherwise a job whose submission had moved on could never finish.

Raw outputs are stored exactly as received, valid or not (FR-09). Parsed scores are stored only
for a VALID output, because an INVALID output's numbers cannot be trusted (DEC-44).
"""

import uuid
from collections.abc import Iterable
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audit.store import append_audit
from app.db.jobs import ClaimedJob, JobContext, jobs
from app.db.models import (
    criterion_scores,
    evaluation_jobs,
    evaluations,
    evidence_references,
    submissions,
    verification_results,
)
from app.domain.states import SUBMISSION, JobState, SubmissionState
from app.evaluation.prompts import SCHEMA_VERSION
from app.evaluation.results import EvaluatorName, JobResult, run_summary
from app.evaluation.retry import EvaluatorRun
from app.evaluation.routing import Route
from app.verification.decide import Decision
from app.verification.gates import GateResult, OutputValidation
from app.verification.models import CriterionAssessment
from app.verification.outcomes import Completed
from app.verification.scoring import server_total

MAX_MODEL_NAME_CHARS: Final = 200


class LeaseLostError(RuntimeError):
    """Another worker took the job over, so this worker's result must not be stored."""


async def record_result(  # noqa: PLR0913 - one argument per fact about the finished job
    connection: AsyncConnection,
    job: ClaimedJob,
    context: JobContext,
    result: JobResult,
    *,
    evaluators: tuple[EvaluatorName, EvaluatorName],
    cost_change: Decimal | None,
    gap_limit: Decimal,
    now: datetime,
) -> None:
    await _finish_job(connection, job, result.path[-1], cost_change, now)
    runs = (result.run_a, result.run_b)
    for slot, run, name in zip(("A", "B"), runs, evaluators, strict=True):
        await _insert_evaluation(connection, job, context, slot=slot, run=run, name=name)
    await _insert_decision(connection, job, result, gap_limit)
    submission_state = await _move_submission(connection, job, result.submission_state, now)
    # Last, because its lock makes every other audited transaction wait.
    await append_audit(
        connection,
        occurred_at=now,
        actor_id=None,
        actor_role="system",
        action="job.evaluated",
        entity_type="evaluation_job",
        entity_id=str(job.id),
        details=result.audit_details()
        | {
            "submission_id": str(job.submission_id),
            "submission_state": submission_state.value,
            "package_hash": context.package_hash,
            "prompt_version": context.prompt_version,
            "rubric_version": context.rubric_version,
            "models": [asdict(name) for name in evaluators],
        },
    )


async def _finish_job(
    connection: AsyncConnection,
    job: ClaimedJob,
    state: JobState,
    cost_change: Decimal | None,
    now: datetime,
) -> None:
    finished = await connection.execute(
        update(evaluation_jobs)
        .where(jobs.id == job.id)
        .where(jobs.state == JobState.PENDING.value)
        .where(jobs.locked_by == job.worker_id)
        .values(
            state=state.value,
            cost=None if cost_change is None else jobs.cost + cost_change,
            locked_by=None,
            locked_until=None,
            updated_at=now,
        )
    )
    if finished.rowcount != 1:
        msg = f"job {job.id} was taken over by another worker"
        raise LeaseLostError(msg)


def _gate(gate: GateResult) -> dict[str, object]:
    return {
        "gate": gate.gate,
        "name": gate.name,
        "status": gate.status.value,
        "reasons": [str(reason) for reason in gate.reasons],
        "details": list(gate.details),
    }


def _validated(validation: OutputValidation) -> dict[str, Any]:
    """The columns that exist once an evaluator has answered."""
    output = validation.output
    values: dict[str, Any] = {
        "raw_output": validation.raw,
        "gates": [_gate(gate) for gate in validation.gates],
        "suspected_injection": output is not None and output.suspected_injection,
    }
    if output is not None and validation.is_valid:
        values["reported_total"] = output.reported_total
        values["server_total"] = server_total(output)
    return values


def _model_name(reported: str | None) -> str | None:
    """A gateway chooses this text, so make it storable. The exact text stays in ``attempts``."""
    if reported is None:
        return None
    storable = reported.replace("\x00", "?").encode("utf-8", "replace").decode("utf-8")
    return storable[:MAX_MODEL_NAME_CHARS]


async def _insert_evaluation(  # noqa: PLR0913 - one argument per related row
    connection: AsyncConnection,
    job: ClaimedJob,
    context: JobContext,
    *,
    slot: str,
    run: EvaluatorRun,
    name: EvaluatorName,
) -> None:
    evaluation_id = uuid.uuid4()
    summary = run_summary(run)
    validation = run.outcome.validation if isinstance(run.outcome, Completed) else None
    await connection.execute(
        insert(evaluations).values(
            id=evaluation_id,
            job_id=job.id,
            evaluator=slot,
            model_requested=name.model,
            model_reported=_model_name(run.attempts[-1].reported_model) if run.attempts else None,
            provider=name.provider,
            prompt_version=context.prompt_version,
            schema_version=SCHEMA_VERSION,
            outcome=summary["outcome"],
            validation_status=summary["status"],
            failure_kind=summary["failure"],
            attempts=[asdict(attempt) for attempt in run.attempts],
            **({} if validation is None else _validated(validation)),
        )
    )
    if validation is not None and validation.is_valid and validation.output is not None:
        await _insert_scores(connection, evaluation_id, validation.output.criteria)


async def _insert_scores(
    connection: AsyncConnection, evaluation_id: uuid.UUID, criteria: Iterable[CriterionAssessment]
) -> None:
    identified = [(uuid.uuid4(), criterion) for criterion in criteria]
    await connection.execute(
        insert(criterion_scores),
        [
            {
                "id": score_id,
                "evaluation_id": evaluation_id,
                **criterion.model_dump(exclude={"evidence_refs"}),
            }
            for score_id, criterion in identified
        ],
    )
    references = [
        {"criterion_score_id": score_id, "unit_id": unit_id}
        for score_id, criterion in identified
        for unit_id in criterion.evidence_refs
    ]
    if references:
        await connection.execute(insert(evidence_references), references)


async def _insert_decision(
    connection: AsyncConnection, job: ClaimedJob, result: JobResult, gap_limit: Decimal
) -> None:
    """Store the routed decision: verification plus the budget, support and on/off switches."""
    auto = result.routing.route is Route.AUTO_FINALIZE
    comparison = result.verification.comparison if result.verification else None
    await connection.execute(
        insert(verification_results).values(
            job_id=job.id,
            decision=(Decision.AUTO_FINALIZED if auto else Decision.MANUAL_REVIEW).value,
            reasons=list(result.reasons),
            sa=comparison.sa if comparison else None,
            sb=comparison.sb if comparison else None,
            d=comparison.d if comparison else None,
            gap_limit=gap_limit,
            final_score=result.routing.final_score,
            method=result.routing.method,
        )
    )


async def _move_submission(
    connection: AsyncConnection, job: ClaimedJob, target: SubmissionState, now: datetime
) -> SubmissionState:
    """Move the submission and return its state. Only an automatic result insists on moving."""
    found = await connection.execute(
        select(submissions.c.state)
        .where(submissions.c.id == job.submission_id)
        .with_for_update(key_share=True)
    )
    current = SubmissionState(found.scalar_one())
    if target is SubmissionState.PENDING_HUMAN_REVIEW and not SUBMISSION.can(current, target):
        return current
    SUBMISSION.require(current, target)
    await connection.execute(
        update(submissions)
        .where(submissions.c.id == job.submission_id)
        .values(state=target.value, updated_at=now)
    )
    return target
