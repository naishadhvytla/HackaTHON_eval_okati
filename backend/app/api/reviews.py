"""Judges: assignment, queue, comparison and decision (FR-13, FR-14, UC-09 to UC-11)."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import AwareDatetime, BaseModel, Field, ValidationInfo, field_validator

from app.api.fields import NONE_IF_EMPTY, Form, Justification, Paragraphs, Score, number
from app.api.services import UseServices
from app.auth.signed_in import Judge, Organizer, SignedIn
from app.db.hackathons import require_owner
from app.db.jobs import database_time
from app.db.person import as_person
from app.domain.states import JobState
from app.review import assignments, decisions
from app.review.comparison import Evaluation, Review, load_for_judge
from app.review.spot_check import SpotCheckOutcome
from app.verification.decide import D_THRESHOLD
from app.verification.numeric import exact_abs_diff, exact_mul
from app.verification.reasons import GateStatus

router = APIRouter(tags=["reviews"])


# ---------------------------------------------------------------- assigning
class JudgeView(BaseModel):
    id: uuid.UUID
    name: str
    takes_part: bool = Field(description="In this hackathon, so they cannot judge it")


class JudgeList(BaseModel):
    judges: list[JudgeView]


class Assignment(Form):
    judge_id: uuid.UUID


@router.get("/hackathons/{hackathon_id}/judges")
async def judges(hackathon_id: uuid.UUID, organizer: Organizer, services: UseServices) -> JudgeList:
    async with as_person(services.engine, organizer.id) as connection:
        await require_owner(connection, hackathon_id, organizer.id)
        found = await assignments.list_judges(connection, hackathon_id)
    return JudgeList(
        judges=[JudgeView(id=j.id, name=j.name, takes_part=j.takes_part) for j in found]
    )


@router.put("/submissions/{submission_id}/judge", status_code=204)
async def assign(
    submission_id: uuid.UUID, chosen: Assignment, organizer: Organizer, services: UseServices
) -> None:
    """Assign a judge, or replace one who has not answered yet. The judge gets an email."""
    async with as_person(services.engine, organizer.id) as connection:
        now = await database_time(connection)
        await assignments.assign_judge(
            connection, submission_id, chosen.judge_id, organizer.id, now
        )


# ---------------------------------------------------------------- the queue
class QueuedReview(BaseModel):
    job_id: uuid.UUID
    hackathon: str
    title: str
    kind: Literal["DECISION", "SPOT_CHECK"]
    assigned_at: AwareDatetime
    is_done: bool


class ReviewQueue(BaseModel):
    reviews: list[QueuedReview]


@router.get("/reviews")
async def queue(judge: Judge, services: UseServices) -> ReviewQueue:
    async with as_person(services.engine, judge.id) as connection:
        found = await assignments.list_reviews(connection, judge.id)
    return ReviewQueue(reviews=[QueuedReview(**row._mapping) for row in found])


# ---------------------------------------------------------------- the comparison
class AssessmentView(BaseModel):
    score: str
    justification: str
    feedback: str
    evidence: list[str]
    insufficient_evidence_reason: str | None


class CriterionView(BaseModel):
    criterion_id: str
    name: str
    description: str
    max_marks: str
    a: AssessmentView | None
    b: AssessmentView | None
    gap: str | None
    is_gap_above_limit: bool


class FailedGate(BaseModel):
    name: str
    reasons: list[str]
    details: list[str]


class EvaluationView(BaseModel):
    """``raw_output`` is shown if the answer could not be used. Nothing in it was changed."""

    model: str
    provider: str
    prompt_version: str
    outcome: str
    validation_status: str | None
    failure_kind: str | None
    attempts: int
    suspected_injection: bool
    failed_gates: list[FailedGate]
    raw_output: str | None
    overall_feedback: str | None
    strengths: list[str]
    improvements: list[str]


class EvidenceView(BaseModel):
    unit_id: str
    source_file: str
    location: str
    kind: str
    text: str


class DecisionView(BaseModel):
    final_score: str | None
    criterion_scores: dict[str, str] | None
    justification: str
    student_comment: str | None
    judge_notes: str | None
    finalized_at: AwareDatetime


class SpotCheckView(BaseModel):
    outcome: SpotCheckOutcome | None
    note: str | None
    checked_at: AwareDatetime | None


class CorrectionView(BaseModel):
    previous_score: str | None
    new_score: str
    justification: str
    corrected_at: AwareDatetime


class BriefCriterionView(BaseModel):
    criterion_id: str
    a_view: str
    b_view: str
    a_relies_on: list[str]
    b_relies_on: list[str]


class BriefView(BaseModel):
    """By a third AI for the judge: each view retold apart, no marks of its own (DEC-127)."""

    model: str
    criteria: list[BriefCriterionView]
    open_questions: list[str]


class ReviewView(BaseModel):
    job_id: uuid.UUID
    submission_id: uuid.UUID
    title: str
    state: JobState
    score: str | None = Field(description="The one that counts now")
    sa: str | None
    sb: str | None
    d: str | None
    threshold: str
    reasons: list[str]
    note: str | None
    issues: list[str]
    flags: list[str] = Field(description="Possible injections found before the evaluation")
    is_text_deleted: bool = Field(description="After 180 days. Then flags and evidence are empty")
    evaluation_a: EvaluationView
    evaluation_b: EvaluationView
    criteria: list[CriterionView]
    evidence: list[EvidenceView]
    brief: BriefView | None
    decision: DecisionView | None
    spot_check: SpotCheckView | None
    corrections: list[CorrectionView]


def _evaluation(evaluation: Evaluation) -> EvaluationView:
    row, output = evaluation.row, evaluation.output
    return EvaluationView(
        model=row.model_requested,
        provider=row.provider,
        prompt_version=row.prompt_version,
        outcome=row.outcome,
        validation_status=row.validation_status,
        failure_kind=row.failure_kind,
        attempts=len(row.attempts),
        suspected_injection=row.suspected_injection,
        failed_gates=[
            FailedGate(name=gate["name"], reasons=gate["reasons"], details=gate["details"])
            for gate in row.gates
            if gate["status"] == GateStatus.FAILED
        ],
        raw_output=row.raw_output if output is None else None,
        overall_feedback=None if output is None else output.overall_feedback,
        strengths=list(output.strengths) if output else [],
        improvements=list(output.improvements) if output else [],
    )


def _assessment(evaluation: Evaluation, criterion_id: str) -> AssessmentView | None:
    scored = evaluation.scores.get(criterion_id)
    if scored is None:
        return None
    return AssessmentView(
        score=f"{scored.score.normalize():f}",
        justification=scored.justification,
        feedback=scored.feedback,
        evidence=evaluation.evidence[criterion_id],
        insufficient_evidence_reason=scored.insufficient_evidence_reason,
    )


def _criteria(review: Review) -> list[CriterionView]:
    a, b = review.evaluations["A"], review.evaluations["B"]
    views = []
    for criterion in review.criteria:
        one, other = (e.scores.get(criterion.criterion_id) for e in (a, b))
        gap = None if one is None or other is None else exact_abs_diff(one.score, other.score)
        limit = exact_mul(review.verification.gap_limit, criterion.max_marks)
        views.append(
            CriterionView(
                criterion_id=criterion.criterion_id,
                name=criterion.name,
                description=criterion.description,
                max_marks=str(criterion.max_marks),
                a=_assessment(a, criterion.criterion_id),
                b=_assessment(b, criterion.criterion_id),
                gap=number(gap),
                is_gap_above_limit=gap is not None and gap > limit,
            )
        )
    return views


def _view(review: Review) -> ReviewView:
    job, verified, decision = review.job, review.verification, review.decision
    check = review.spot_check
    return ReviewView(
        job_id=job.id,
        submission_id=job.submission_id,
        title=job.title,
        state=job.state,
        score=number(review.score),
        sa=number(verified.sa),
        sb=number(verified.sb),
        d=number(verified.d),
        threshold=str(D_THRESHOLD),
        reasons=verified.reasons,
        note=verified.note,
        issues=job.issues,
        flags=review.package.get("prescan_flags", []),
        is_text_deleted=job.package_id is not None and not review.package,
        evaluation_a=_evaluation(review.evaluations["A"]),
        evaluation_b=_evaluation(review.evaluations["B"]),
        criteria=_criteria(review),
        evidence=[EvidenceView(**unit) for unit in review.package.get("units", [])],
        brief=review.brief and BriefView(model=review.brief.model, **review.brief.content),
        decision=decision
        and DecisionView(
            final_score=number(decision.final_score),
            criterion_scores=decision.criterion_scores,
            justification=decision.justification,
            student_comment=decision.student_comment,
            judge_notes=decision.judge_notes,
            finalized_at=decision.finalized_at,
        ),
        spot_check=check
        and SpotCheckView(outcome=check.outcome, note=check.note, checked_at=check.checked_at),
        corrections=[
            CorrectionView(
                previous_score=number(made.previous_score),
                new_score=f"{made.new_score.normalize():f}",
                justification=made.justification,
                corrected_at=made.corrected_at,
            )
            for made in review.corrections
        ],
    )


@router.get("/reviews/{job_id}")
async def compare(job_id: uuid.UUID, viewer: SignedIn, services: UseServices) -> ReviewView:
    """Both evaluations side by side, for the assigned judge, the organizer and administrators."""
    async with as_person(services.engine, viewer.id) as connection:
        return _view(await load_for_judge(connection, job_id, viewer.id, viewer.roles))


# ---------------------------------------------------------------- the answer
class Decision(Form):
    """``final_score`` is null only for a project without evidence that stays without a score."""

    final_score: Score | None
    criterion_scores: dict[str, Score] | None = None
    justification: Justification
    student_comment: Annotated[Paragraphs | None, NONE_IF_EMPTY] = None
    judge_notes: Annotated[Paragraphs | None, NONE_IF_EMPTY] = None


class SpotCheckAnswer(Form):
    agrees: bool
    note: Annotated[Justification | None, NONE_IF_EMPTY] = Field(
        default=None, validate_default=True
    )

    @field_validator("note")
    @classmethod
    def _says_why(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None and not info.data.get("agrees", True):
            msg = "Please write why you disagree."
            raise ValueError(msg)
        return value


@router.post("/reviews/{job_id}/decision")
async def decide(
    job_id: uuid.UUID, decision: Decision, judge: Judge, services: UseServices
) -> ReviewView:
    """It can be made once. Later only a correction changes the score (FR-15)."""
    async with as_person(services.engine, judge.id) as connection:
        now = await database_time(connection)
        await decisions.decide(connection, job_id, judge.id, **dict(decision), now=now)
    return await compare(job_id, judge, services)  # only now: the log is free for others again


@router.post("/reviews/{job_id}/spot-check")
async def answer_spot_check(
    job_id: uuid.UUID, answer: SpotCheckAnswer, judge: Judge, services: UseServices
) -> ReviewView:
    async with as_person(services.engine, judge.id) as connection:
        now = await database_time(connection)
        await decisions.answer_spot_check(
            connection, job_id, judge.id, agrees=answer.agrees, note=answer.note, now=now
        )
    return await compare(job_id, judge, services)
