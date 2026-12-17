"""Try out whether a second round, in which the evaluators see each other's answers, helps.

    cd backend; uv run python -m scripts.cross_critique_experiment ..\\gold\\data\\<name>

It is an experiment on the gold set. Nothing of it is used for real scoring (BR-02, DEC-128). The
first round is sealed, that is stored with its hash, before the second begins. It needs the graded
submissions only; those that try to influence the evaluators are left out.

Exit code 0: complete. 2: nothing was sent.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Final

from app.evaluation.adapters import EvaluatorAdapter
from app.evaluation.prompts import new_boundary
from app.evaluation.results import valid_output
from app.evaluation.retry import EvaluatorRun, run_with_retries
from app.extensions.cross_critique import (
    Case,
    Pair,
    critique_messages,
    measure_effect,
    seal,
    write_experiment,
)
from app.intake.gather import NotReadyError
from app.intake.github import github_client
from app.reports.gold import GoldSet, GoldSetError, load_gold_set
from app.reports.run import Outcome, Prepared, prepare, run_all
from app.verification.models import EvaluatorOutput
from app.verification.scoring import server_total
from scripts.gold_benchmark import dollars, scripted_setup
from scripts.live import Setup, StoppedError, check_cost, live_setup

# The second round sends everything again, with two answers more. Three times covers both rounds.
_ROUNDS_FACTOR: Final = 3


def _raw(run: EvaluatorRun) -> str:
    """The answer as it came."""
    return run.attempts[-1].raw_text or ""


async def _second(
    one: Prepared, outcome: Outcome, setup: Setup
) -> tuple[EvaluatorOutput | None, EvaluatorOutput | None]:
    boundary = new_boundary()
    a, b = _raw(outcome.result.run_a), _raw(outcome.result.run_b)

    async def ask(evaluator: EvaluatorAdapter, own: str, other: str) -> EvaluatorRun:
        return await run_with_retries(
            evaluator,
            critique_messages(one.package, boundary, own=own, other=other),
            rubric=one.package.rubric,
            evidence_ids=one.package.evidence_ids,
            policy=setup.policy.retry,
        )

    first, second = setup.evaluators
    again_a, again_b = await asyncio.gather(ask(first, a, b), ask(second, b, a))
    return valid_output(again_a), valid_output(again_b)


async def _case(one: Prepared, outcome: Outcome, setup: Setup) -> Case | None:
    a, b = valid_output(outcome.result.run_a), valid_output(outcome.result.run_b)
    if a is None or b is None:
        return None
    again_a, again_b = await _second(one, outcome, setup)
    if again_a is None or again_b is None:
        return None
    return Case(
        row=one.item.row,
        human=sum(map(Fraction, one.item.human), Fraction(0)) / len(one.item.human),
        first=Pair(server_total(a), server_total(b)),
        second=Pair(server_total(again_a), server_total(again_b)),
    )


def _keep(path: Path, content: object) -> None:
    text = json.dumps(content, indent=2, ensure_ascii=False)
    path.write_text(text, encoding="utf-8", newline="\n")


async def _experiment(
    gold: GoldSet, folder: Path, setup: Setup, max_cost: Decimal
) -> tuple[Path, str, list[Case], int]:
    async with github_client(None) as github:
        prepared = await prepare(gold, folder, github=github, max_chars=setup.max_chars)
    graded = [one for one in prepared if not one.item.is_adversarial]
    check_cost(graded, setup, max_cost, factor=_ROUNDS_FACTOR)
    results = folder / "runs" / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    results.mkdir(parents=True)
    outcomes = await run_all(
        graded,
        setup.evaluators,
        policy=setup.policy,
        prices=setup.prices,
        concurrent=setup.concurrent,
        max_cost=max_cost,
        on_done=lambda outcome: print(f"  {outcome.item.row}: first round", flush=True),
    )
    first_round = [outcome.to_json() for outcome in outcomes]
    sealed = seal(first_round)
    _keep(results / "first-round.json", {"sealed": sealed, "outcomes": first_round})

    by_row = {one.item.row: one for one in graded}
    places = asyncio.Semaphore(setup.concurrent)

    async def again(outcome: Outcome) -> Case | None:
        async with places:
            return await _case(by_row[outcome.item.row], outcome, setup)

    found = await asyncio.gather(*(again(outcome) for outcome in outcomes))
    cases = [case for case in found if case is not None]
    return results, sealed, cases, len(graded) - len(cases)


def _run(folder: Path, setup: Setup, max_cost: Decimal) -> None:
    gold = load_gold_set(folder)
    results, sealed, cases, left_out = asyncio.run(_experiment(gold, folder, setup, max_cost))
    report = write_experiment(
        measure_effect(cases),
        title=folder.name,
        models=setup.models,
        sealed=sealed,
        left_out=left_out,
    )
    (results / "cross-critique.md").write_text(report, encoding="utf-8", newline="\n")
    print()
    print(report)
    print(f"Everything is in {results}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("folder", type=Path, help="the gold set")
    parser.add_argument("--scripted", action="store_true", help="no AI; only to try the script")
    parser.add_argument("--max-cost", type=dollars, default=Decimal(10), help="US dollars")
    args = parser.parse_args(argv)
    try:
        setup = scripted_setup() if args.scripted else live_setup(store=False)
        _run(args.folder, setup, args.max_cost)
    except (StoppedError, GoldSetError) as exc:
        print(f"{exc}\nNothing was sent.")
        return 2
    except NotReadyError as exc:
        print(f"Something cannot be read at the moment ({exc}). Try again later.")
        print("Nothing was sent.")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
