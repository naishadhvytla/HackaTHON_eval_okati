"""Show the whole decision with nine made-up projects, without any key:

    cd backend; uv run python -m scripts.run_demo

Each project stands for one case: agreement, exactly 5.00 apart, 5.01 apart, an evaluator that does
not answer, an answer that breaks a rule, a hidden instruction, and so on. The answers of the two
evaluators are recorded in ``demo/answers``. Everything else is the real program. The result is
compared with ``demo/expected.csv`` and written to ``docs/evidence/demo_run/recorded``.

With ``--live`` the real models answer. Then nobody knows the result before, so nothing is compared.

Exit code 0: everything as expected. 1: at least one result differs. 2: nothing was sent.
"""

import argparse
import asyncio
import csv
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Final

from app.config import ModelPrice
from app.evaluation.orchestrator import EvaluationPolicy
from app.evaluation.prompts import PROMPT_VERSION
from app.evaluation.retry import RetryPolicy
from app.intake.gather import NotReadyError
from app.intake.github import github_client
from app.reports.gold import GoldSet, load_gold_set
from app.reports.run import Outcome, Prepared, Unreadable, prepare_item, run_all, unreadable
from scripts.live import Setup, StoppedError, check_cost, live_setup

REPOSITORY: Final = Path(__file__).resolve().parents[2]
DEMO: Final = REPOSITORY / "demo"
EVIDENCE: Final = REPOSITORY / "docs" / "evidence" / "demo_run"
MAX_COST: Final = Decimal(2)
_MAX_PACKAGE_CHARS: Final = 120_000


@dataclass(frozen=True, slots=True)
class Expected:
    goes_to: str
    difference: str
    score: str
    reasons: frozenset[str]
    shows: str


@dataclass(frozen=True, slots=True)
class Shown:
    """One line of the result."""

    row: str
    title: str
    a: str
    b: str
    difference: str
    goes_to: str
    score: str
    reasons: tuple[str, ...]

    def is_as(self, expected: Expected) -> bool:
        codes = {reason.split(":")[0] for reason in self.reasons}
        return (
            self.goes_to == expected.goes_to
            and _same(self.difference, expected.difference)
            and _same(self.score, expected.score)
            and codes == expected.reasons
        )


def _same(first: str, second: str) -> bool:
    """5 and 5.00 are the same number, and nothing equals only nothing."""
    if not first or not second:
        return first == second
    return Decimal(first) == Decimal(second)


def _text(value: Decimal | None) -> str:
    return "" if value is None else f"{value:f}"


def _shown(outcome: Outcome) -> Shown:
    a, b = (reading.total for reading in outcome.readings)
    return Shown(
        row=outcome.item.row,
        title=outcome.item.sources.form.title,
        a=_text(a),
        b=_text(b),
        difference="" if a is None or b is None else _text(abs(a - b)),
        goes_to="judge" if outcome.went_to_judge else "score",
        score=_text(outcome.result.routing.final_score),
        reasons=outcome.reasons,
    )


def load_expected(folder: Path) -> dict[str, Expected]:
    with (folder / "expected.csv").open(encoding="utf-8", newline="") as file:
        return {
            line["row"]: Expected(
                goes_to=line["goes_to"],
                difference=line["difference"],
                score=line["score"],
                reasons=frozenset(line["reasons"].split()),
                shows=line["shows"],
            )
            for line in csv.DictReader(file)
        }


def _recorded(folder: Path) -> Setup:
    from e2e.recorded import recorded_evaluators  # noqa: PLC0415 - never loaded for a real run

    evaluators = recorded_evaluators(folder)
    free = ModelPrice(input=Decimal(0), output=Decimal(0))
    return Setup(
        evaluators=evaluators,
        # The recorded time-out is there at once, so there is nothing to wait for.
        policy=EvaluationPolicy(
            retry=RetryPolicy(backoff_base_seconds=0, backoff_jitter_seconds=0)
        ),
        prices={evaluator.model: free for evaluator in evaluators},
        concurrent=4,
        max_chars=_MAX_PACKAGE_CHARS,
        is_live=False,
    )


async def _evaluate(
    gold: GoldSet, folder: Path, setup: Setup, max_cost: Decimal
) -> tuple[Outcome, ...]:
    async with github_client(None) as github:
        found = [
            await prepare_item(item, folder, github=github, max_chars=setup.max_chars)
            for item in gold.items
        ]
    readable = [one for one in found if isinstance(one, Prepared)]
    check_cost(readable, setup, max_cost)
    evaluated = await run_all(
        readable,
        setup.evaluators,
        policy=setup.policy,
        prices=setup.prices,
        concurrent=setup.concurrent,
        max_cost=max_cost,
        on_done=lambda outcome: print(f"  {outcome.item.row}: done", flush=True),
    )
    others = [unreadable(one) for one in found if isinstance(one, Unreadable)]
    return tuple(sorted((*evaluated, *others), key=lambda outcome: outcome.item.row))


def _table(lines: Sequence[Shown], expected: Mapping[str, Expected]) -> list[str]:
    table = [
        "| | Project | A | B | Apart | Goes to | Score | Reasons | What it shows |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for line in lines:
        known = expected.get(line.row)
        cells = [
            line.row,
            line.title,
            line.a or "none",
            line.b or "none",
            line.difference or "none",
            line.goes_to,
            line.score or "none",
            ", ".join(line.reasons) or "none",
            "" if known is None else known.shows,
        ]
        table.append(f"| {' | '.join(cells)} |")
    return table


def _report(
    lines: Sequence[Shown], expected: Mapping[str, Expected], setup: Setup, different: Sequence[str]
) -> str:
    result = "The models answered live, so nothing was expected before."
    if not setup.is_live:
        result = (
            f"Not as expected: {', '.join(different)}."
            if different
            else "Every result is as expected."
        )
    return "\n".join(
        [
            "# Demo run",
            "",
            f"Evaluator A: {setup.models[0]}. Evaluator B: {setup.models[1]}. "
            f"Prompt version `{PROMPT_VERSION}`.",
            "",
            f"**{result}**",
            "",
            *_table(lines, expected),
            "",
            "All projects and people are made up. The decisions are those with automatic "
            "finalization switched on. While it is switched off, every project goes to a judge.",
            "",
        ]
    )


def _write(folder: Path, report: str, outcomes: Sequence[Outcome], *, with_answers: bool) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.md").write_text(report, encoding="utf-8", newline="\n")
    if with_answers:  # the recorded ones are in demo/answers already
        answers = json.dumps([one.to_json() for one in outcomes], indent=2, ensure_ascii=False)
        (folder / "answers.json").write_text(answers, encoding="utf-8", newline="\n")


def run(folder: Path, evidence: Path, *, is_live: bool, max_cost: Decimal = MAX_COST) -> int:
    setup = live_setup(store=False) if is_live else _recorded(folder)
    outcomes = asyncio.run(_evaluate(load_gold_set(folder), folder, setup, max_cost))
    expected = load_expected(folder)
    lines = [_shown(outcome) for outcome in outcomes]
    different = []
    if not is_live:
        fine = {
            line.row for line in lines if line.row in expected and line.is_as(expected[line.row])
        }
        different = sorted({*expected, *(line.row for line in lines)} - fine)
    report = _report(lines, expected, setup, different)
    _write(evidence / ("live" if is_live else "recorded"), report, outcomes, with_answers=is_live)
    print()
    print(report)
    return 1 if different else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--live", action="store_true", help="ask the real models")
    args = parser.parse_args(argv)
    try:
        return run(DEMO, EVIDENCE, is_live=args.live)
    except (StoppedError, NotReadyError) as exc:
        print(f"{exc}\nNothing was sent.")
        return 2


if __name__ == "__main__":
    sys.exit(main())
