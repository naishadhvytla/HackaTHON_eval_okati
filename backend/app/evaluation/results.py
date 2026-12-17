"""What one job produced, and where it goes next (FR-11, FR-18, NFR-11, DEC-28).

A ``JobResult`` is built once, when a job ends, and then stored as it is. It is pure: it derives
the state path, the submission's next state and the audit record from the evaluator runs and the
routing decision. A job that was never evaluated (over budget, unsupported, unreadable, or out of
recoveries) is also a ``JobResult``. It has no score and always goes to manual review.
"""

from dataclasses import dataclass
from itertools import pairwise
from typing import Final

from app.domain.states import JOB, JobState, SubmissionState, job_state_after_both
from app.evaluation.orchestrator import JobEvaluation
from app.evaluation.retry import EvaluatorRun
from app.evaluation.routing import Route, RoutingDecision, route
from app.verification.decide import VerificationResult
from app.verification.models import EvaluatorOutput
from app.verification.outcomes import Completed, Failed, FailureKind, Missing
from app.verification.reasons import Reason, ReasonCode

_NOT_RUN: Final = EvaluatorRun(outcome=Missing(), attempts=())
_EXHAUSTED: Final = EvaluatorRun(outcome=Failed(FailureKind.RECOVERY_EXHAUSTED), attempts=())


def valid_output(run: EvaluatorRun) -> EvaluatorOutput | None:
    """The answer, if there is one that has passed all seven gates."""
    outcome = run.outcome
    if isinstance(outcome, Completed) and outcome.validation.is_valid:
        return outcome.validation.output
    return None


def _is_valid(run: EvaluatorRun) -> bool:
    return valid_output(run) is not None


# Stored names, written out so that renaming a class cannot change them.
_OUTCOMES: Final[dict[type, str]] = {
    Completed: "COMPLETED",
    Failed: "FAILED",
    Missing: "MISSING",
}


@dataclass(frozen=True, slots=True)
class EvaluatorName:
    model: str
    provider: str


def run_summary(run: EvaluatorRun) -> dict[str, object]:
    """Outcome names only. Model text never enters the audit log."""
    outcome = run.outcome
    return {
        "outcome": _OUTCOMES[type(outcome)],
        "status": outcome.validation.status.value if isinstance(outcome, Completed) else None,
        "failure": outcome.kind.value if isinstance(outcome, Failed) else None,
        "attempts": [attempt.outcome.value for attempt in run.attempts],
    }


@dataclass(frozen=True, slots=True)
class JobResult:
    run_a: EvaluatorRun
    run_b: EvaluatorRun
    verification: VerificationResult | None
    routing: RoutingDecision
    boundary: str | None = None
    note: str = ""
    extra_checks: tuple[str, ...] = ()
    """Which extensions have looked at it, also if they found nothing."""

    @property
    def path(self) -> tuple[JobState, ...]:
        """Every state the job passes through after PENDING, checked against the state machine."""
        done_a, done_b = (isinstance(r.outcome, Completed) for r in (self.run_a, self.run_b))
        states = [
            JobState.A_DONE if done_a else JobState.A_FAILED,
            JobState.B_DONE if done_b else JobState.B_FAILED,
        ]
        after = job_state_after_both(
            a_done_and_valid=_is_valid(self.run_a), b_done_and_valid=_is_valid(self.run_b)
        )
        if after is JobState.VERIFIED:
            states.append(after)
        auto = self.routing.route is Route.AUTO_FINALIZE
        states.append(JobState.AUTO_FINALIZED if auto else JobState.SENT_FOR_REVIEW)
        for current, target in pairwise((JobState.PENDING, *states)):
            JOB.require(current, target)
        return tuple(states)

    @property
    def submission_state(self) -> SubmissionState:
        if self.routing.route is Route.AUTO_FINALIZE:
            return SubmissionState.AUTO_FINALIZED
        return SubmissionState.PENDING_HUMAN_REVIEW

    @property
    def reasons(self) -> tuple[str, ...]:
        return tuple(str(reason) for reason in self.routing.reasons)

    def audit_details(self) -> dict[str, object]:
        comparison = self.verification.comparison if self.verification else None
        return {
            "path": [state.value for state in self.path],
            "route": self.routing.route.value,
            "reasons": list(self.reasons),
            "extra_checks": list(self.extra_checks),
            "sa": comparison.sa if comparison else None,
            "sb": comparison.sb if comparison else None,
            "d": comparison.d if comparison else None,
            "final_score": self.routing.final_score,
            "method": self.routing.method,
            "evaluators": {"A": run_summary(self.run_a), "B": run_summary(self.run_b)},
            "boundary": self.boundary,
            "note": self.note,
        }


def _incomplete(issues: tuple[str, ...]) -> tuple[Reason, ...]:
    """Two evaluators can agree because neither saw the missing part, so a judge decides."""
    return tuple(Reason(ReasonCode.EVIDENCE_INCOMPLETE, issue) for issue in issues)


def evaluated(
    evaluation: JobEvaluation,
    *,
    auto_finalization_enabled: bool,
    issues: tuple[str, ...],
    extra: tuple[Reason, ...] = (),
) -> JobResult:
    """``extra`` are reasons of the extensions. They can only be added."""
    return JobResult(
        run_a=evaluation.run_a,
        run_b=evaluation.run_b,
        verification=evaluation.verification,
        routing=route(
            evaluation.verification,
            submission_supported=True,
            budget_blocked=False,
            auto_finalization_enabled=auto_finalization_enabled,
            escalations=(*_incomplete(issues), *extra),
        ),
        boundary=evaluation.boundary,
    )


def _unscored(
    *,
    run: EvaluatorRun = _NOT_RUN,
    supported: bool = True,
    over_budget: bool = False,
    escalations: tuple[Reason, ...] = (),
    note: str = "",
) -> JobResult:
    return JobResult(
        run_a=run,
        run_b=run,
        verification=None,
        routing=route(
            None,
            submission_supported=supported,
            budget_blocked=over_budget,
            auto_finalization_enabled=False,
            escalations=escalations,
        ),
        note=note,
    )


def blocked_by_budget(note: str) -> JobResult:
    """The cap would be exceeded, or the cost is unknown. Nothing was sent (BD-14)."""
    return _unscored(over_budget=True, note=note)


def unsupported(issues: tuple[str, ...]) -> JobResult:
    """The submission has no readable evidence, so it never gets an AI score (BR-06)."""
    return _unscored(supported=False, escalations=_incomplete(issues))


def not_verified(note: str, issues: tuple[str, ...] = ()) -> JobResult:
    """The job could not be evaluated. The note tells the judge why."""
    return _unscored(note=note, escalations=_incomplete(issues))


def recovery_exhausted() -> JobResult:
    """The job's worker stopped too many times, so it is not tried again (NFR-04)."""
    subject = FailureKind.RECOVERY_EXHAUSTED.value
    return _unscored(
        run=_EXHAUSTED,
        escalations=(
            Reason(ReasonCode.EVALUATOR_A_FAILED, subject),
            Reason(ReasonCode.EVALUATOR_B_FAILED, subject),
        ),
        note="the worker stopped too often while it had this job",
    )
