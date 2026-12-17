"""How the evaluation of a hackathon went (FR-17, UC-08, BR-10).

Pure calculation from stored rows, so that every total can be checked against them.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from typing import Any, Final

from app.config import ModelPrice
from app.domain.states import SubmissionState
from app.evaluation.cost import call_cost
from app.reports.benchmark import round_half_up
from app.review.spot_check import SpotCheckOutcome
from app.verification.decide import D_THRESHOLD, Decision
from app.verification.gates import ValidationStatus

# The upper ends of the groups of D. One of them is the limit of the rule, so nothing straddles it.
D_GROUPS: Final = (Decimal(1), Decimal(2), Decimal(3), Decimal(4), D_THRESHOLD, Decimal(10))


@dataclass(frozen=True, slots=True)
class Project:
    """One submission with everything that has happened to it."""

    team: str
    title: str | None
    state: SubmissionState
    decision: Decision | None
    reasons: tuple[str, ...]
    sa: Decimal | None
    sb: Decimal | None
    d: Decimal | None
    score: Decimal | None
    """The one that counts now."""
    judge: str | None
    is_decided: bool
    is_spot_check: bool
    spot_check: SpotCheckOutcome | None
    corrections: int
    cost: Decimal | None
    """Of the evaluation as it was recorded. None if it is unknown."""


@dataclass(frozen=True, slots=True)
class Evaluation:
    """The work of one evaluator on one submission."""

    evaluator: str
    provider: str
    model: str
    outcome: str
    status: ValidationStatus | None
    failure: str | None
    attempts: Sequence[Mapping[str, Any]]


@dataclass(frozen=True, slots=True)
class Group:
    label: str
    count: int


@dataclass(frozen=True, slots=True)
class ModelNumbers:
    evaluator: str
    provider: str
    model: str
    evaluations: int
    valid: int
    invalid: int
    failed: int
    failures: Mapping[str, int]
    attempts: int
    prompt_tokens: int
    completion_tokens: int
    attempts_without_tokens: int
    """A timeout, for example. They may have cost something that nobody can say."""
    cost: Decimal | None
    """Of the known tokens at today's prices. None if the price is unknown."""


@dataclass(frozen=True, slots=True)
class HackathonReport:
    states: Mapping[SubmissionState, int]
    evaluated: int
    auto_finalized: int
    to_judge: int
    escalation_rate: Fraction | None
    reasons: Sequence[Group]
    d_groups: Sequence[Group]
    without_d: int
    models: Sequence[ModelNumbers]
    recorded_cost: Decimal | None
    reviews_assigned: int
    reviews_decided: int
    spot_checks: int
    spot_checks_answered: int
    spot_checks_disagreed: int
    corrected: int

    @property
    def escalation_percent(self) -> str | None:
        if self.escalation_rate is None:
            return None
        return str(round_half_up(self.escalation_rate * 100, 1))


def _d_groups(values: Iterable[Decimal]) -> list[Group]:
    """Each group includes its upper end, as D = 5.00 still agrees (BR-04)."""
    counts = [0] * (len(D_GROUPS) + 1)
    for value in values:
        counts[sum(value > end for end in D_GROUPS)] += 1
    ends = [f"{end.normalize():f}" for end in D_GROUPS]
    labels = [
        f"0 to {ends[0]}",
        *(f"over {low} to {high}" for low, high in pairwise(ends)),
        f"over {ends[-1]}",
    ]
    return [Group(label, count) for label, count in zip(labels, counts, strict=True)]


def _reasons(projects: Iterable[Project]) -> list[Group]:
    """How many projects had each reason. One that had it twice, for two criteria, counts once."""
    counts: Counter[str] = Counter()
    for project in projects:
        counts.update({reason.split(":")[0] for reason in project.reasons})
    return [Group(code, count) for code, count in sorted(counts.items(), key=_most_first)]


def _most_first(item: tuple[str, int]) -> tuple[int, str]:
    return -item[1], item[0]


def _model(
    key: tuple[str, str, str], items: Sequence[Evaluation], prices: Mapping[str, ModelPrice]
) -> ModelNumbers:
    evaluator, provider, model = key
    attempts = [attempt for item in items for attempt in item.attempts]
    counted = [
        (attempt["prompt_tokens"], attempt["completion_tokens"])
        for attempt in attempts
        if attempt["prompt_tokens"] is not None and attempt["completion_tokens"] is not None
    ]
    prompt, completion = (sum(pair[side] for pair in counted) for side in (0, 1))
    failures = Counter(item.failure for item in items if item.failure is not None)
    return ModelNumbers(
        evaluator=evaluator,
        provider=provider,
        model=model,
        evaluations=len(items),
        valid=sum(item.status is ValidationStatus.VALID for item in items),
        invalid=sum(item.status is ValidationStatus.INVALID for item in items),
        failed=sum(item.outcome == "FAILED" for item in items),
        failures=dict(sorted(failures.items())),
        attempts=len(attempts),
        prompt_tokens=prompt,
        completion_tokens=completion,
        attempts_without_tokens=len(attempts) - len(counted),
        cost=call_cost(prices, model, prompt, completion),
    )


def _models(
    evaluations: Iterable[Evaluation], prices: Mapping[str, ModelPrice]
) -> list[ModelNumbers]:
    """Evaluations that were never sent belong to no model."""
    groups: dict[tuple[str, str, str], list[Evaluation]] = {}
    for item in evaluations:
        if item.outcome != "MISSING":
            groups.setdefault((item.evaluator, item.provider, item.model), []).append(item)
    return [_model(key, groups[key], prices) for key in sorted(groups)]


def _total(costs: Sequence[Decimal | None]) -> Decimal | None:
    known = [cost for cost in costs if cost is not None]
    return sum(known, Decimal(0)) if len(known) == len(costs) else None


def summarize(
    projects: Sequence[Project],
    evaluations: Iterable[Evaluation],
    prices: Mapping[str, ModelPrice],
) -> HackathonReport:
    evaluated = [project for project in projects if project.decision is not None]
    to_judge = [one for one in evaluated if one.decision is Decision.MANUAL_REVIEW]
    distances = [project.d for project in evaluated if project.d is not None]
    checks = [project for project in projects if project.is_spot_check]
    counts = Counter(project.state for project in projects)
    return HackathonReport(
        states={state: counts[state] for state in SubmissionState if counts[state]},
        evaluated=len(evaluated),
        auto_finalized=len(evaluated) - len(to_judge),
        to_judge=len(to_judge),
        escalation_rate=Fraction(len(to_judge), len(evaluated)) if evaluated else None,
        reasons=_reasons(to_judge),
        d_groups=_d_groups(distances),
        without_d=len(evaluated) - len(distances),
        models=_models(evaluations, prices),
        recorded_cost=_total([project.cost for project in evaluated]),
        reviews_assigned=sum(project.judge is not None for project in to_judge),
        reviews_decided=sum(project.is_decided for project in to_judge),
        spot_checks=len(checks),
        spot_checks_answered=sum(project.spot_check is not None for project in checks),
        spot_checks_disagreed=sum(
            project.spot_check is SpotCheckOutcome.DISAGREES for project in checks
        ),
        corrected=sum(project.corrections > 0 for project in projects),
    )
