"""The numbers of a hackathon, from a prepared data set whose totals are counted by hand (FR-17)."""

import csv
import io
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest

from app.config import ModelPrice
from app.domain.states import SubmissionState
from app.reports.hackathon import Evaluation, Project, summarize
from app.reports.table import COLUMNS, write_table
from app.review.spot_check import SpotCheckOutcome
from app.verification.decide import Decision
from app.verification.gates import ValidationStatus

AUTO, JUDGE = Decision.AUTO_FINALIZED, Decision.MANUAL_REVIEW
PRICES = {"model-a": ModelPrice(input=Decimal(2), output=Decimal(10))}


def project(d: str | None, decision: Decision | None, *reasons: str, **more: Any) -> Project:
    base = Project(
        team="Alpha",
        title="Queue Helper",
        state=SubmissionState.AUTO_FINALIZED,
        decision=decision,
        reasons=reasons,
        sa=None if d is None else Decimal(80),
        sb=None if d is None else Decimal(80) + Decimal(d),
        d=None if d is None else Decimal(d),
        score=None,
        judge=None,
        is_decided=False,
        is_spot_check=False,
        spot_check=None,
        corrections=0,
        cost=Decimal("0.02"),
    )
    return replace(base, **more)


def evaluation(
    model: str, status: str | None, *tokens: tuple[int, int] | None, **more: Any
) -> Evaluation:
    base = Evaluation(
        evaluator=model[-1].upper(),
        provider="provider",
        model=model,
        outcome="COMPLETED",
        status=None if status is None else ValidationStatus(status),
        failure=None,
        attempts=[
            {
                "prompt_tokens": None if pair is None else pair[0],
                "completion_tokens": None if pair is None else pair[1],
            }
            for pair in tokens
        ],
    )
    return replace(base, **more)


DRAFT = project(None, None, state=SubmissionState.DRAFT, cost=None)
PROJECTS = [
    DRAFT,
    project("0", AUTO, score=Decimal(80)),
    project("5.00", AUTO, score=Decimal("82.5"), is_spot_check=True),
    project("1.5", AUTO, is_spot_check=True, spot_check=SpotCheckOutcome.DISAGREES, corrections=2),
    project("5.01", JUDGE, "D_ABOVE_THRESHOLD", judge="Jo", is_decided=True),
    project("10.5", JUDGE, "D_ABOVE_THRESHOLD", "CRITERION_GAP:C1", "CRITERION_GAP:C2", judge="Jo"),
    project(None, JUDGE, "EVALUATOR_B_FAILED:TIMEOUT", state=SubmissionState.PENDING_HUMAN_REVIEW),
]


def test_fr17_the_totals_match_the_stored_records() -> None:
    report = summarize(PROJECTS, [], {})
    assert report.states == {
        SubmissionState.DRAFT: 1,
        SubmissionState.AUTO_FINALIZED: 5,
        SubmissionState.PENDING_HUMAN_REVIEW: 1,
    }
    assert (report.evaluated, report.auto_finalized, report.to_judge) == (6, 3, 3)
    assert report.escalation_rate == Fraction(1, 2)
    assert report.escalation_percent == "50.0"
    assert (report.reviews_assigned, report.reviews_decided) == (2, 1)
    assert (report.spot_checks, report.spot_checks_answered) == (2, 1)
    assert (report.spot_checks_disagreed, report.corrected) == (1, 1)
    assert report.recorded_cost == Decimal("0.12")


# The limit of the rule is a border of the groups: 5.00 agrees and 5.01 does not.
def test_the_groups_of_d_never_mix_agreement_and_disagreement() -> None:
    report = summarize(PROJECTS, [], {})
    assert [(group.label, group.count) for group in report.d_groups] == [
        ("0 to 1", 1),
        ("over 1 to 2", 1),
        ("over 2 to 3", 0),
        ("over 3 to 4", 0),
        ("over 4 to 5", 1),
        ("over 5 to 10", 1),
        ("over 10", 1),
    ]
    assert report.without_d == 1
    assert sum(group.count for group in report.d_groups) + report.without_d == report.evaluated


def test_a_reason_counts_once_for_a_project() -> None:
    report = summarize(PROJECTS, [], {})
    assert [(group.label, group.count) for group in report.reasons] == [
        ("D_ABOVE_THRESHOLD", 2),
        ("CRITERION_GAP", 1),
        ("EVALUATOR_B_FAILED", 1),
    ]


def test_each_model_has_its_failures_tokens_and_cost() -> None:
    evaluations = [
        evaluation("model-a", "VALID", (1000, 100)),
        evaluation("model-a", "INVALID", (500, 50), (500, 50)),
        evaluation("model-a", None, None, None, None, outcome="FAILED", failure="TIMEOUT"),
        evaluation("model-b", "VALID", (10, 10)),
        evaluation("model-b", None, outcome="MISSING"),
    ]
    first, second = summarize([], evaluations, PRICES).models
    assert (first.model, first.evaluations, first.valid, first.invalid, first.failed) == (
        "model-a", 3, 1, 1, 1,
    )  # fmt: skip
    assert first.failures == {"TIMEOUT": 1}
    assert (first.attempts, first.attempts_without_tokens) == (6, 3)
    assert (first.prompt_tokens, first.completion_tokens) == (2000, 200)
    assert first.cost == Decimal("0.006")
    assert second.evaluations == 1
    assert second.cost is None  # no price is known


def test_before_anything_is_evaluated_nothing_is_claimed() -> None:
    report = summarize([DRAFT], [], {})
    assert (report.evaluated, report.escalation_rate, report.escalation_percent) == (0, None, None)
    assert report.recorded_cost == 0


def test_one_unknown_cost_makes_the_total_unknown() -> None:
    assert summarize([*PROJECTS, project("1", AUTO, cost=None)], [], {}).recorded_cost is None


# ---------------------------------------------------------------- the table
def _read(text: str) -> list[dict[str, str]]:
    assert text.startswith("\ufeff")
    return list(csv.DictReader(io.StringIO(text[1:], newline="")))


def test_the_table_has_one_line_for_each_submission() -> None:
    lines = _read(write_table(PROJECTS))
    assert len(lines) == len(PROJECTS)
    assert tuple(lines[0]) == COLUMNS
    assert lines[2]["difference"] == "5.00"
    assert lines[2]["score"] == "82.5"
    assert [line["scored_by"] for line in lines[:3]] == ["", "rule", "rule"]
    assert [line["spot_check"] for line in lines[1:4]] == ["", "open", "DISAGREES"]
    assert lines[5]["reasons_for_a_judge"] == "D_ABOVE_THRESHOLD CRITERION_GAP:C1 CRITERION_GAP:C2"


def test_the_table_says_who_gave_the_score() -> None:
    scored = {"score": Decimal(80)}
    by_judge, corrected = _read(
        write_table(
            [project("6", JUDGE, "x", **scored), project("1", AUTO, corrections=1, **scored)]
        )
    )
    assert (by_judge["scored_by"], corrected["scored_by"]) == ("judge", "correction")


@pytest.mark.parametrize("name", ["=1+1", "+1", "-1", "@SUM(A1)", "\t=1", " =1"])
def test_a_name_is_never_run_as_a_formula(name: str) -> None:
    [line] = _read(write_table([project(None, None, name, team=name, title=name, judge=name)]))
    for column in ("team", "project", "judge", "reasons_for_a_judge"):
        assert line[column] == f"'{name}"
