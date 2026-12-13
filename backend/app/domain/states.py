"""Lifecycle state machines for jobs, submissions, rubrics and hackathons (SRS 7.3).

The transition tables follow SRS section 7.3, with DEC-28 (jobs) and DEC-29 (submissions).
An illegal transition raises ``IllegalTransitionError``. Terminal states have no exits: in
particular, an AUTO_FINALIZED job can never be reopened. Later changes to a score are
corrections, recorded as new rows (FR-15), not state changes.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum


class JobState(StrEnum):
    PENDING = "PENDING"
    A_DONE = "A_DONE"
    A_FAILED = "A_FAILED"
    B_DONE = "B_DONE"
    B_FAILED = "B_FAILED"
    VERIFIED = "VERIFIED"
    AUTO_FINALIZED = "AUTO_FINALIZED"
    SENT_FOR_REVIEW = "SENT_FOR_REVIEW"
    FINALIZED = "FINALIZED"


class SubmissionState(StrEnum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    UNDER_EVALUATION = "UNDER_EVALUATION"
    AUTO_FINALIZED = "AUTO_FINALIZED"
    PENDING_HUMAN_REVIEW = "PENDING_HUMAN_REVIEW"
    UNSUPPORTED = "UNSUPPORTED"
    FINALIZED = "FINALIZED"
    RELEASED = "RELEASED"


class RubricState(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    SUPERSEDED = "SUPERSEDED"


class HackathonState(StrEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    SUBMISSIONS_CLOSED = "SUBMISSIONS_CLOSED"
    EVALUATION = "EVALUATION"
    COMPLETED = "COMPLETED"


class IllegalTransitionError(ValueError):
    """A state change that the lifecycle does not allow."""


@dataclass(frozen=True)
class StateMachine[S: StrEnum]:
    name: str
    states: type[S]
    transitions: Mapping[S, frozenset[S]]
    terminal_states: frozenset[S] = field(init=False)

    def __post_init__(self) -> None:
        for source, targets in self.transitions.items():
            if not isinstance(source, self.states) or not all(
                isinstance(t, self.states) for t in targets
            ):
                msg = f"{self.name}: the transition table uses states from another enum"
                raise ValueError(msg)
        terminal = frozenset(s for s in self.states if not self.transitions.get(s))
        object.__setattr__(self, "terminal_states", terminal)

    def can(self, current: S, target: S) -> bool:
        return target in self.transitions.get(current, frozenset())

    def require(self, current: S, target: S) -> None:
        if not self.can(current, target):
            msg = f"{self.name}: cannot move from {current.value} to {target.value}"
            raise IllegalTransitionError(msg)


def _table[S: StrEnum](*edges: tuple[S, S]) -> dict[S, frozenset[S]]:
    table: dict[S, set[S]] = {}
    for source, target in edges:
        table.setdefault(source, set()).add(target)
    return {source: frozenset(targets) for source, targets in table.items()}


J, Su, R, H = JobState, SubmissionState, RubricState, HackathonState

# Results are written in order A then B, after both calls finish (DEC-28).
JOB = StateMachine(
    "job",
    JobState,
    _table(
        (J.PENDING, J.A_DONE),
        (J.PENDING, J.A_FAILED),
        (J.A_DONE, J.B_DONE),
        (J.A_DONE, J.B_FAILED),
        (J.A_FAILED, J.B_DONE),
        (J.A_FAILED, J.B_FAILED),
        (J.B_DONE, J.VERIFIED),
        (J.B_DONE, J.SENT_FOR_REVIEW),
        (J.B_FAILED, J.SENT_FOR_REVIEW),
        (J.VERIFIED, J.AUTO_FINALIZED),
        (J.VERIFIED, J.SENT_FOR_REVIEW),
        (J.SENT_FOR_REVIEW, J.FINALIZED),
    ),
)

SUBMISSION = StateMachine(
    "submission",
    SubmissionState,
    _table(
        (Su.DRAFT, Su.SUBMITTED),
        (Su.SUBMITTED, Su.UNDER_EVALUATION),
        (Su.UNDER_EVALUATION, Su.AUTO_FINALIZED),
        (Su.UNDER_EVALUATION, Su.PENDING_HUMAN_REVIEW),
        (Su.UNDER_EVALUATION, Su.UNSUPPORTED),
        (Su.UNSUPPORTED, Su.PENDING_HUMAN_REVIEW),
        (Su.PENDING_HUMAN_REVIEW, Su.FINALIZED),
        (Su.AUTO_FINALIZED, Su.RELEASED),
        (Su.FINALIZED, Su.RELEASED),
    ),
)

RUBRIC = StateMachine(
    "rubric",
    RubricState,
    _table((R.DRAFT, R.APPROVED), (R.APPROVED, R.SUPERSEDED)),
)

HACKATHON = StateMachine(
    "hackathon",
    HackathonState,
    _table(
        (H.DRAFT, H.PUBLISHED),
        (H.PUBLISHED, H.SUBMISSIONS_CLOSED),
        (H.SUBMISSIONS_CLOSED, H.EVALUATION),
        (H.EVALUATION, H.COMPLETED),
    ),
)


def job_state_after_both(*, a_done_and_valid: bool, b_done_and_valid: bool) -> JobState:
    """Verification starts only when both evaluators are DONE and VALID (SRS 7.3)."""
    if a_done_and_valid and b_done_and_valid:
        return JobState.VERIFIED
    return JobState.SENT_FOR_REVIEW
