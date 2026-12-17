"""Measure the two evaluators against scores of experienced people (SRS section 12, TC-29).

    cd backend; uv run python -m scripts.gold_benchmark ..\\gold\\data\\<name>

Try it first with one submission (``--limit 1``), or without any AI (``--scripted``). It says what
the run can cost at most, and sends nothing if that is above ``--max-cost``.

Everything is kept in ``<folder>/runs/<time>``: the report, the numbers, and every answer as it
came. Real submissions are in there, so it must stay out of git, like all of ``gold/data``.

With ``--store`` the numbers also go into the database. An administrator then finds the run on the
page with the settings, and can accept it.

Exit code 0: the run is complete, whether or not the targets are met. 2: nothing was sent.
3: the run is complete, but it could not be stored.
"""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Final

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import ModelPrice
from app.db.benchmarks import record_run
from app.db.engine import describe_error
from app.db.jobs import database_time
from app.evaluation.orchestrator import EvaluationPolicy
from app.evaluation.prompts import PROMPT_VERSION
from app.intake.gather import NotReadyError
from app.intake.github import github_client
from app.reports.benchmark import Measured
from app.reports.gold import GoldSet, GoldSetError, load_gold_set
from app.reports.report import write_report
from app.reports.run import Outcome, measure_run, packages_fingerprint, prepare, run_all
from scripts.live import Setup, StoppedError, check_cost, live_setup

DEFAULT_MAX_COST: Final = Decimal(10)
_MAX_PACKAGE_CHARS: Final = 120_000


def scripted_setup() -> Setup:
    from e2e.evaluators import ScriptedEvaluator  # noqa: PLC0415 - never loaded for a real run

    evaluators = (
        ScriptedEvaluator("scripted-a", is_second=False),
        ScriptedEvaluator("scripted-b", is_second=True),
    )
    free = ModelPrice(input=Decimal(0), output=Decimal(0))
    return Setup(
        evaluators=evaluators,
        policy=EvaluationPolicy(),
        prices={evaluator.model: free for evaluator in evaluators},
        concurrent=4,
        max_chars=_MAX_PACKAGE_CHARS,
        is_live=False,
    )


def _keep(folder: Path, name: str, content: object) -> None:
    text = json.dumps(content, indent=2, ensure_ascii=False)
    (folder / name).write_text(text, encoding="utf-8", newline="\n")


async def _evaluate(
    gold: GoldSet, folder: Path, setup: Setup, max_cost: Decimal, started: datetime
) -> tuple[Path, tuple[Outcome, ...]]:
    async with github_client(None) as github:
        prepared = await prepare(gold, folder, github=github, max_chars=setup.max_chars)
    check_cost(prepared, setup, max_cost)
    results = folder / "runs" / started.strftime("%Y%m%dT%H%M%SZ")
    (results / "answers").mkdir(parents=True)

    def done(outcome: Outcome) -> None:
        _keep(results / "answers", f"{outcome.item.row}.json", outcome.to_json())
        print(f"  {outcome.item.row}: done", flush=True)

    outcomes = await run_all(
        prepared,
        setup.evaluators,
        policy=setup.policy,
        prices=setup.prices,
        concurrent=setup.concurrent,
        max_cost=max_cost,
        on_done=done,
    )
    return results, outcomes


def _finish(  # noqa: PLR0913 - what identifies the run
    results: Path,
    outcomes: tuple[Outcome, ...],
    *,
    gold: GoldSet,
    setup: Setup,
    title: str,
    started: datetime,
) -> Measured:
    asked = {outcome.item.row for outcome in outcomes}
    not_asked = [item.row for item in gold.items if item.row not in asked]
    measured = measure_run(outcomes, is_live=setup.is_live, not_asked=not_asked)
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
            "packages": packages_fingerprint(outcomes),
            "started_at": started.isoformat(),
            "measured": measured.to_json(),
        },
    )
    print()
    print(report)
    print(f"Everything is in {results}")
    return measured


async def _store(
    engine: AsyncEngine, measured: Measured, gold: GoldSet, models: tuple[str, str]
) -> None:
    try:
        async with engine.begin() as connection:
            await record_run(
                connection,
                measured,
                models=models,
                prompt_version=PROMPT_VERSION,
                gold_set=gold.fingerprint,
                now=await database_time(connection),
            )
    finally:
        await engine.dispose()


async def _check_database(engine: AsyncEngine) -> None:
    """Before anything costs money."""
    try:
        async with engine.connect() as connection:
            await database_time(connection)
    except (OSError, SQLAlchemyError) as exc:
        msg = f"The database cannot be reached: {describe_error(exc)}"
        raise StoppedError(msg) from None
    finally:
        await engine.dispose()


def _run(args: argparse.Namespace) -> int:
    if args.store and (args.scripted or args.limit is not None):
        msg = "Only a complete run with the real models can be stored."
        raise StoppedError(msg)
    setup = scripted_setup() if args.scripted else live_setup(store=args.store)
    gold = load_gold_set(args.folder)
    title = args.folder.name
    if args.limit is not None:
        gold = replace(gold, items=gold.items[: args.limit])
        title += f" (only the first {args.limit})"
    if setup.database is not None:
        asyncio.run(_check_database(setup.database))
    started = datetime.now(UTC)
    results, outcomes = asyncio.run(_evaluate(gold, args.folder, setup, args.max_cost, started))
    measured = _finish(results, outcomes, gold=gold, setup=setup, title=title, started=started)
    if setup.database is not None:
        try:
            asyncio.run(_store(setup.database, measured, gold, setup.models))
        except (OSError, SQLAlchemyError) as exc:
            print(f"The run could not be stored: {describe_error(exc)}")
            return 3
        print("The run is stored. An administrator can decide about it in the settings.")
    return 0


def dollars(value: str) -> Decimal:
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
    parser.add_argument("--store", action="store_true", help="put the run into the database")
    parser.add_argument("--max-cost", type=dollars, default=DEFAULT_MAX_COST, help="US dollars")
    args = parser.parse_args(argv)
    try:
        return _run(args)
    except (StoppedError, GoldSetError) as exc:
        print(f"{exc}\nNothing was sent.")
        return 2
    except NotReadyError as exc:
        print(
            f"Something cannot be read at the moment ({exc}). Try again later.\nNothing was sent."
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
