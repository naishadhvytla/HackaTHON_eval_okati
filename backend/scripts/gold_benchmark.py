"""Measure the two evaluators against scores of experienced people (SRS section 12, TC-29).

    cd backend; uv run python -m scripts.gold_benchmark ..\\gold\\data\\<name>

Try it first with one submission (``--limit 1``), or without any AI (``--scripted``). It says what
the run can cost at most, and sends nothing if that is above ``--max-cost``.

Everything is kept in ``<folder>/runs/<time>``: the report, the numbers, and every answer as it
came. Real submissions are in there, so it must stay out of git, like all of ``gold/data``.

Exit code 0: the run is complete, whether or not the targets are met. 2: nothing was sent.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Final

from app.config import ConfigurationError, ModelPrice, load_settings
from app.evaluation.adapters import EvaluatorAdapter
from app.evaluation.gateway import build_live_evaluators, policy_from
from app.evaluation.orchestrator import EvaluationPolicy
from app.evaluation.prompts import PROMPT_VERSION
from app.intake.gather import NotReadyError
from app.intake.github import github_client
from app.reports.benchmark import Measured
from app.reports.gold import GoldSet, GoldSetError, load_gold_set
from app.reports.report import write_report
from app.reports.run import Outcome, Prepared, measure_run, prepare, run_all, worst_case

DEFAULT_MAX_COST: Final = Decimal(10)
_MAX_PACKAGE_CHARS: Final = 120_000


class _StoppedError(Exception):
    """Nothing was sent. The message says why."""


@dataclass(frozen=True, slots=True)
class _Setup:
    evaluators: tuple[EvaluatorAdapter, EvaluatorAdapter]
    policy: EvaluationPolicy
    prices: dict[str, ModelPrice]
    concurrent: int
    max_chars: int
    is_live: bool

    @property
    def models(self) -> tuple[str, str]:
        return self.evaluators[0].model, self.evaluators[1].model


def _scripted() -> _Setup:
    from e2e.evaluators import ScriptedEvaluator  # noqa: PLC0415 - never loaded for a real run

    evaluators = (
        ScriptedEvaluator("scripted-a", is_second=False),
        ScriptedEvaluator("scripted-b", is_second=True),
    )
    free = ModelPrice(input=Decimal(0), output=Decimal(0))
    return _Setup(
        evaluators=evaluators,
        policy=EvaluationPolicy(),
        prices={evaluator.model: free for evaluator in evaluators},
        concurrent=4,
        max_chars=_MAX_PACKAGE_CHARS,
        is_live=False,
    )


def _live() -> _Setup:
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        msg = f"Configuration error: {exc}. Check .env against .env.example."
        raise _StoppedError(msg) from None
    if settings.evaluator_mode != "live":
        msg = "Set EVALUATOR_MODE=live, LLM_BASE_URL and LLM_API_KEY in .env, or use --scripted."
        raise _StoppedError(msg)
    return _Setup(
        evaluators=build_live_evaluators(settings),
        policy=policy_from(settings),
        prices=settings.model_prices_json,
        concurrent=settings.max_concurrent_evaluations,
        max_chars=settings.max_package_chars,
        is_live=True,
    )


def _check_cost(prepared: Sequence[Prepared], setup: _Setup, limit: Decimal) -> None:
    cost = worst_case(
        prepared,
        prices=setup.prices,
        models=setup.models,
        max_attempts=setup.policy.retry.max_attempts,
    )
    if cost is None:
        msg = "The cost is unknown. Add the prices of both models to MODEL_PRICES_JSON."
        raise _StoppedError(msg)
    print(f"{len(prepared)} submissions. This can cost up to {cost:.2f} US dollars.", flush=True)
    if cost > limit:
        msg = f"That is above the limit of {limit} (--max-cost)."
        raise _StoppedError(msg)


def _keep(folder: Path, name: str, content: object) -> None:
    text = json.dumps(content, indent=2, ensure_ascii=False)
    (folder / name).write_text(text, encoding="utf-8", newline="\n")


async def _evaluate(
    gold: GoldSet, folder: Path, setup: _Setup, max_cost: Decimal, started: datetime
) -> tuple[Path, tuple[Outcome, ...]]:
    async with github_client(None) as github:
        prepared = await prepare(gold, folder, github=github, max_chars=setup.max_chars)
    _check_cost(prepared, setup, max_cost)
    results = folder / "runs" / started.strftime("%Y%m%dT%H%M%SZ")
    results.mkdir(parents=True)

    def done(outcome: Outcome) -> None:
        _keep(results, f"{outcome.item.row}.json", outcome.to_json())
        print(f"  {outcome.item.row}: done", flush=True)

    outcomes = await run_all(
        prepared,
        setup.evaluators,
        policy=setup.policy,
        prices=setup.prices,
        concurrent=setup.concurrent,
        on_done=done,
    )
    return results, outcomes


def _finish(  # noqa: PLR0913 - what identifies the run
    results: Path,
    outcomes: tuple[Outcome, ...],
    *,
    gold: GoldSet,
    setup: _Setup,
    title: str,
    started: datetime,
) -> Measured:
    measured = measure_run(outcomes, is_live=setup.is_live)
    report = write_report(
        measured,
        outcomes,
        title=title,
        models=setup.models,
        prompt_version=PROMPT_VERSION,
        fingerprint=gold.fingerprint,
        when=started.strftime("%d %b %Y, %H:%M UTC"),
    )
    (results / "report.md").write_text(report, encoding="utf-8", newline="\n")
    _keep(
        results,
        "metrics.json",
        {
            "is_live": setup.is_live,
            "models": setup.models,
            "prompt_version": PROMPT_VERSION,
            "gold_set": gold.fingerprint,
            "started_at": started.isoformat(),
            "measured": measured.to_json(),
        },
    )
    print()
    print(report)
    print(f"Everything is in {results}")
    return measured


def _run(args: argparse.Namespace) -> None:
    setup = _scripted() if args.scripted else _live()
    gold = load_gold_set(args.folder)
    title = args.folder.name
    if args.limit is not None:
        gold = replace(gold, items=gold.items[: args.limit])
        title += f" (only the first {args.limit})"
    started = datetime.now(UTC)
    results, outcomes = asyncio.run(_evaluate(gold, args.folder, setup, args.max_cost, started))
    _finish(results, outcomes, gold=gold, setup=setup, title=title, started=started)


def _dollars(value: str) -> Decimal:
    try:
        amount = Decimal(value)
    except InvalidOperation:
        amount = Decimal(-1)
    if not amount.is_finite() or amount < 0:
        msg = "an amount in US dollars, like 5 or 2.50"
        raise argparse.ArgumentTypeError(msg)
    return amount


def _count(value: str) -> int:
    if not value.isdecimal() or int(value) == 0:
        msg = "a number from 1 on"
        raise argparse.ArgumentTypeError(msg)
    return int(value)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("folder", type=Path, help="the gold set, for example ..\\gold\\data\\2026")
    parser.add_argument("--scripted", action="store_true", help="no AI; only to try the script")
    parser.add_argument("--limit", type=_count, help="only the first submissions")
    parser.add_argument("--max-cost", type=_dollars, default=DEFAULT_MAX_COST, help="US dollars")
    args = parser.parse_args(argv)
    try:
        _run(args)
    except (_StoppedError, GoldSetError) as exc:
        print(f"{exc}\nNothing was sent.")
        return 2
    except NotReadyError as exc:
        print(
            f"Something cannot be read at the moment ({exc}). Try again later.\nNothing was sent."
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
