"""Lifecycle state machines: job, submission, rubric and hackathon (SRS 7.3, DEC-28, DEC-29)."""

import itertools
from enum import StrEnum

import pytest

from app.domain.states import (
    HACKATHON,
    JOB,
    RUBRIC,
    SUBMISSION,
    HackathonState,
    IllegalTransitionError,
    JobState,
    RubricState,
    StateMachine,
    SubmissionState,
    job_state_after_both,
)

JOB_EDGES = {
    (JobState.PENDING, JobState.A_DONE),
    (JobState.PENDING, JobState.A_FAILED),
    (JobState.A_DONE, JobState.B_DONE),
    (JobState.A_DONE, JobState.B_FAILED),
    (JobState.A_FAILED, JobState.B_DONE),
    (JobState.A_FAILED, JobState.B_FAILED),
    (JobState.B_DONE, JobState.VERIFIED),
    (JobState.B_DONE, JobState.SENT_FOR_REVIEW),
    (JobState.B_FAILED, JobState.SENT_FOR_REVIEW),
    (JobState.VERIFIED, JobState.AUTO_FINALIZED),
    (JobState.VERIFIED, JobState.SENT_FOR_REVIEW),
    (JobState.SENT_FOR_REVIEW, JobState.FINALIZED),
}
SUBMISSION_EDGES = {
    (SubmissionState.DRAFT, SubmissionState.SUBMITTED),
    (SubmissionState.SUBMITTED, SubmissionState.UNDER_EVALUATION),
    (SubmissionState.UNDER_EVALUATION, SubmissionState.AUTO_FINALIZED),
    (SubmissionState.UNDER_EVALUATION, SubmissionState.PENDING_HUMAN_REVIEW),
    (SubmissionState.UNDER_EVALUATION, SubmissionState.UNSUPPORTED),
    (SubmissionState.UNSUPPORTED, SubmissionState.PENDING_HUMAN_REVIEW),
    (SubmissionState.PENDING_HUMAN_REVIEW, SubmissionState.FINALIZED),
    (SubmissionState.AUTO_FINALIZED, SubmissionState.RELEASED),
    (SubmissionState.FINALIZED, SubmissionState.RELEASED),
}
RUBRIC_EDGES = {
    (RubricState.DRAFT, RubricState.APPROVED),
    (RubricState.APPROVED, RubricState.SUPERSEDED),
}
HACKATHON_EDGES = {
    (HackathonState.DRAFT, HackathonState.PUBLISHED),
    (HackathonState.PUBLISHED, HackathonState.SUBMISSIONS_CLOSED),
    (HackathonState.SUBMISSIONS_CLOSED, HackathonState.EVALUATION),
    (HackathonState.EVALUATION, HackathonState.COMPLETED),
}


def _check(
    machine: StateMachine[StrEnum], states: type[StrEnum], edges: set[tuple[StrEnum, StrEnum]]
) -> None:
    for current, target in itertools.product(states, repeat=2):
        allowed = (current, target) in edges
        assert machine.can(current, target) is allowed
        if allowed:
            machine.require(current, target)
        else:
            with pytest.raises(IllegalTransitionError, match=machine.name):
                machine.require(current, target)


def test_job_transitions_are_exactly_the_srs_edges() -> None:
    _check(JOB, JobState, JOB_EDGES)  # type: ignore[arg-type]


def test_submission_transitions_are_exactly_the_srs_edges() -> None:
    _check(SUBMISSION, SubmissionState, SUBMISSION_EDGES)  # type: ignore[arg-type]


def test_rubric_transitions_are_exactly_the_srs_edges() -> None:
    _check(RUBRIC, RubricState, RUBRIC_EDGES)  # type: ignore[arg-type]


def test_hackathon_transitions_are_exactly_the_srs_edges() -> None:
    _check(HACKATHON, HackathonState, HACKATHON_EDGES)  # type: ignore[arg-type]


def test_terminal_states() -> None:
    assert JOB.terminal_states == {JobState.AUTO_FINALIZED, JobState.FINALIZED}
    assert SUBMISSION.terminal_states == {SubmissionState.RELEASED}
    assert RUBRIC.terminal_states == {RubricState.SUPERSEDED}
    assert HACKATHON.terminal_states == {HackathonState.COMPLETED}


def test_auto_finalized_job_can_never_be_reopened() -> None:
    for target in JobState:
        assert not JOB.can(JobState.AUTO_FINALIZED, target)


@pytest.mark.parametrize(
    ("a_ok", "b_ok", "expected"),
    [
        (True, True, JobState.VERIFIED),
        (True, False, JobState.SENT_FOR_REVIEW),
        (False, True, JobState.SENT_FOR_REVIEW),
        (False, False, JobState.SENT_FOR_REVIEW),
    ],
)
def test_verification_starts_only_when_both_are_done_and_valid(
    a_ok: bool, b_ok: bool, expected: JobState
) -> None:
    assert job_state_after_both(a_done_and_valid=a_ok, b_done_and_valid=b_ok) is expected


def test_a_machine_rejects_states_from_another_enum() -> None:
    with pytest.raises(ValueError, match="another"):
        StateMachine("bad", JobState, {JobState.PENDING: frozenset({RubricState.DRAFT})})  # type: ignore[misc]
