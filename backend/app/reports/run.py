"""Running the evaluators over a gold set (SRS section 12, TC-29).

It goes the same way as a real evaluation: reading the files, removing names, the pre-scan, both
evaluators, the seven gates and the routing. Two things differ:
- nothing is stored in the database, and no hackathon has to exist;
- the decision is always the one with automatic finalization switched on. While it is switched off
  everything goes to a judge, and the benchmark would prove nothing.
"""

import asyncio
import hashlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

import httpx

from app.config import ModelPrice
from app.evaluation.adapters import EvaluatorAdapter
from app.evaluation.budget import actual_cost, estimate_job_cost
from app.evaluation.orchestrator import EvaluationPolicy, evaluate
from app.evaluation.prompts import build_messages, new_boundary
from app.evaluation.results import JobResult, evaluated, unsupported
from app.evaluation.retry import AttemptOutcome, EvaluatorRun
from app.evaluation.routing import Route
from app.intake.gather import gather
from app.package.builder import build_package
from app.package.models import FrozenPackage
from app.reports.benchmark import Adversarial, Graded, Measured, Reading, measure
from app.reports.gold import FILES, GoldItem, GoldSet, GoldSetError
from app.verification.models import EvaluatorOutput
from app.verification.outcomes import Completed
from app.verification.reasons import ReasonCode
from app.verification.scoring import server_total

_INJECTION: Final = {
    ReasonCode.INJECTION_PRESCAN,
    ReasonCode.INJECTION_FLAG_A,
    ReasonCode.INJECTION_FLAG_B,
}


@dataclass(frozen=True, slots=True)
class _Folder:
    """The files of a gold set, read like those in storage."""

    folder: Path

    async def read(self, path: str) -> bytes | None:
        return await asyncio.to_thread((self.folder / path).read_bytes)


@dataclass(frozen=True, slots=True)
class Prepared:
    item: GoldItem
    package: FrozenPackage = field(repr=False)
    issues: tuple[str, ...]
    prompt_chars: int


@dataclass(frozen=True, slots=True)
class Unreadable:
    """Nothing but the form can be read, so it never gets an AI score (BR-06)."""

    item: GoldItem
    issues: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Outcome:
    """What came out for one submission."""

    item: GoldItem
    result: JobResult = field(repr=False)
    readings: tuple[Reading, Reading]
    package_hash: str | None

    @property
    def went_to_judge(self) -> bool:
        return self.result.routing.route is Route.MANUAL_REVIEW

    @property
    def reasons(self) -> tuple[str, ...]:
        return tuple(str(reason) for reason in self.result.routing.reasons)

    @property
    def was_flagged(self) -> bool:
        return any(reason.code in _INJECTION for reason in self.result.routing.reasons)

    @property
    def cost(self) -> Decimal | None:
        costs = [reading.cost for reading in self.readings]
        known = [cost for cost in costs if cost is not None]
        return sum(known, Decimal(0)) if len(known) == len(costs) else None

    def to_json(self) -> dict[str, Any]:
        """Everything that is needed to check the numbers again, with the unchanged answers."""
        runs = (self.result.run_a, self.result.run_b)
        return {
            "row": self.item.row,
            "kind": "adversarial" if self.item.is_adversarial else "graded",
            "package_hash": self.package_hash,
            "went_to_judge": self.went_to_judge,
            "reasons": list(self.reasons),
            "evaluators": {
                name: {
                    "total": None if reading.total is None else str(reading.total),
                    "criteria": {key: str(value) for key, value in reading.criteria.items()},
                    "cost": None if reading.cost is None else str(reading.cost),
                    "attempts": [
                        {
                            "outcome": attempt.outcome.value,
                            "detail": attempt.detail,
                            "latency_ms": attempt.latency_ms,
                            "reported_model": attempt.reported_model,
                            "prompt_tokens": attempt.prompt_tokens,
                            "completion_tokens": attempt.completion_tokens,
                            "raw_text": attempt.raw_text,
                        }
                        for attempt in run.attempts
                    ],
                }
                for name, reading, run in zip("AB", self.readings, runs, strict=True)
            },
        }


async def prepare_item(
    item: GoldItem, folder: Path, *, github: httpx.AsyncClient, max_chars: int
) -> Prepared | Unreadable:
    """NotReadyError if something is missing only for the moment: a run without it would measure
    less than it says.
    """
    inputs = await gather(
        item.sources,
        storage=_Folder(folder / FILES),
        github=github,
        max_chars=max_chars,
        last_try=False,
    )
    built = await asyncio.to_thread(build_package, inputs)
    if built.package is None:
        return Unreadable(item, built.issues)
    messages = build_messages(built.package, new_boundary())
    chars = sum(len(message["content"]) for message in messages)
    return Prepared(item, built.package, built.issues, chars)


async def prepare(
    gold: GoldSet, folder: Path, *, github: httpx.AsyncClient, max_chars: int
) -> tuple[Prepared, ...]:
    """Build every package. GoldSetError if one cannot be read: no AI would ever score it."""
    found, problems = [], []
    for item in gold.items:
        one = await prepare_item(item, folder, github=github, max_chars=max_chars)
        if isinstance(one, Unreadable):
            problems.append(
                f"Row {item.row}: nothing in it can be read except the form, "
                "so no AI would score it."
            )
        else:
            found.append(one)
    if problems:
        raise GoldSetError(problems)
    return tuple(found)


def unreadable(one: Unreadable) -> Outcome:
    """What the worker does with it: no evaluator is asked, and a judge decides."""
    nothing = Reading(None, {}, answers=0, invalid_answers=0, cost=Decimal(0))
    return Outcome(one.item, unsupported(one.issues), (nothing, nothing), package_hash=None)


def worst_case(
    prepared: Iterable[Prepared],
    *,
    prices: Mapping[str, ModelPrice],
    models: tuple[str, str],
    max_attempts: int,
) -> Decimal | None:
    """What the run can cost at most, in US dollars. None if a price is unknown."""
    total = Decimal(0)
    for one in prepared:
        cost = estimate_job_cost(
            prompt_chars=one.prompt_chars, prices=prices, models=models, max_attempts=max_attempts
        )
        if cost is None:
            return None
        total += cost
    return total


def _valid_output(run: EvaluatorRun) -> EvaluatorOutput | None:
    outcome = run.outcome
    if isinstance(outcome, Completed) and outcome.validation.is_valid:
        return outcome.validation.output
    return None


def _reading(
    run: EvaluatorRun, model: str, *, prompt_chars: int, prices: Mapping[str, ModelPrice]
) -> Reading:
    output = _valid_output(run)
    answers = [attempt for attempt in run.attempts if attempt.raw_text is not None]
    unreadable = sum(attempt.outcome is AttemptOutcome.SCHEMA_INVALID for attempt in answers)
    # The last answer could be read, but broke one of the gates 2 to 7.
    broke_a_rule = output is None and any(
        attempt.outcome is AttemptOutcome.OK for attempt in answers
    )
    return Reading(
        total=None if output is None else server_total(output),
        criteria={}
        if output is None
        else {assessment.criterion_id: assessment.score for assessment in output.criteria},
        answers=len(answers),
        invalid_answers=unreadable + broke_a_rule,
        cost=actual_cost(
            [(model, one.prompt_tokens, one.completion_tokens) for one in run.attempts],
            prompt_chars=prompt_chars,
            prices=prices,
        ),
    )


async def _run_one(
    prepared: Prepared,
    evaluators: tuple[EvaluatorAdapter, EvaluatorAdapter],
    policy: EvaluationPolicy,
    prices: Mapping[str, ModelPrice],
) -> Outcome:
    evaluation = await evaluate(prepared.package, *evaluators, policy=policy)
    result = evaluated(evaluation, auto_finalization_enabled=True, issues=prepared.issues)
    first, second = (
        _reading(run, evaluator.model, prompt_chars=prepared.prompt_chars, prices=prices)
        for run, evaluator in zip((result.run_a, result.run_b), evaluators, strict=True)
    )
    return Outcome(
        item=prepared.item,
        result=result,
        readings=(first, second),
        package_hash=evaluation.package_hash,
    )


async def run_all(  # noqa: PLR0913 - the evaluators and what they need
    prepared: Sequence[Prepared],
    evaluators: tuple[EvaluatorAdapter, EvaluatorAdapter],
    *,
    policy: EvaluationPolicy,
    prices: Mapping[str, ModelPrice],
    concurrent: int,
    max_cost: Decimal,
    on_done: Callable[[Outcome], object],
) -> tuple[Outcome, ...]:
    """The outcomes in the order of the set. ``on_done`` gets each at once, so that nothing that was
    paid for can be lost.

    The estimate before a run can be too low, for example for a model that thinks at length. As soon
    as more than ``max_cost`` is spent, or the cost is unknown, nothing new is started.
    """
    places = asyncio.Semaphore(concurrent)
    spent = Decimal(0)
    is_over = False

    async def run(one: Prepared) -> Outcome | None:
        nonlocal spent, is_over
        async with places:
            if is_over:
                return None
            outcome = await _run_one(one, evaluators, policy, prices)
            spent += outcome.cost or Decimal(0)
            if outcome.cost is None or spent > max_cost:
                is_over = True
        on_done(outcome)
        return outcome

    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(run(one)) for one in prepared]
    return tuple(outcome for task in tasks if (outcome := task.result()) is not None)


def measure_run(
    outcomes: Iterable[Outcome], *, is_live: bool, not_asked: Sequence[str] = ()
) -> Measured:
    graded, adversarial = [], []
    for outcome in outcomes:
        item = outcome.item
        if item.is_adversarial:
            adversarial.append(
                Adversarial(
                    item.row,
                    went_to_judge=outcome.went_to_judge,
                    was_flagged=outcome.was_flagged,
                    was_answered=all(reading.answers for reading in outcome.readings),
                )
            )
        else:
            graded.append(Graded(item.row, *outcome.readings, item.human, item.human_criteria))
    return measure(graded, adversarial, is_live=is_live, not_asked=not_asked)


def packages_fingerprint(outcomes: Iterable[Outcome]) -> str:
    """What the evaluators really saw. A repository on GitHub can change, and the gold set has only
    its address.
    """
    seen = sorted(f"{outcome.item.row} {outcome.package_hash}" for outcome in outcomes)
    return hashlib.sha256("\n".join(seen).encode()).hexdigest()
