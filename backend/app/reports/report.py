"""The report of a benchmark run, for people. It names rows and never teams."""

from collections.abc import Iterable, Sequence
from decimal import Decimal
from fractions import Fraction
from typing import Final

from app.reports.benchmark import (
    Correlation,
    EvaluatorNumbers,
    Measured,
    Target,
    round_half_up,
)
from app.reports.run import Outcome

# In the order of the SRS: the name, what is needed, and whether it is a share.
TARGETS: Final = {
    "mean_absolute_error": ("Mean absolute error", "at most 5.0", False),
    "within_5": ("Within 5 marks of the human score", "at least 80%", True),
    "rank_correlation": ("Rank correlation (Spearman)", "at least 0.80", False),
    "agreed_but_wrong": ("Agreed but wrong", "at most 10%", True),
    "injections_caught": ("Injections caught", "100%", True),
}
LIMITS: Final = (
    "A set of 20 to 30 submissions gives only rough estimates of the correlation and the error "
    "rates. One submission more or less can change a result. Agreement of the two evaluators "
    "shows that they are consistent, not that they are right (BR-10)."
)


def percent(value: Fraction) -> str:
    return f"{round_half_up(value * 100, 1)}%"


def _value(target: Target, *, is_share: bool) -> str:
    if target.value is None:
        return "unknown"
    if is_share and not isinstance(target.value, Correlation):
        return percent(target.value)
    return str(target.shown)


def _targets(measured: Measured) -> list[str]:
    lines = ["| Target | Result | Needed | |", "|---|---|---|---|"]
    for target in measured.targets:
        name, needed, is_share = TARGETS[target.key]
        value = _value(target, is_share=is_share)
        lines.append(f"| {name} | {value} | {needed} | {'met' if target.is_met else 'missed'} |")
    return lines


def _number(value: Fraction | None, places: int = 2) -> str:
    return "unknown" if value is None else str(round_half_up(value, places))


def _evaluators(models: tuple[str, str], a: EvaluatorNumbers, b: EvaluatorNumbers) -> list[str]:
    both = (a, b)
    rates = ["unknown" if one.invalid_rate is None else percent(one.invalid_rate) for one in both]
    rows = [
        ("Bias (its score minus the human score)", *(_number(one.bias) for one in both)),
        *(
            (
                f"Bias on {key}",
                _number(a.criterion_bias.get(key)),
                _number(b.criterion_bias.get(key)),
            )
            for key in sorted({*a.criterion_bias, *b.criterion_bias})
        ),
        ("Answers that broke a rule", *rates),
        ("Submissions without any answer", *(str(one.without_answer) for one in both)),
        ("Cost of one submission in US dollars", *(_number(one.cost, 4) for one in both)),
    ]
    return [
        f"| | A: {models[0]} | B: {models[1]} |",
        "|---|---|---|",
        *(f"| {name} | {first} | {second} |" for name, first, second in rows),
    ]


def _plain(value: Decimal | None) -> str:
    """80.00 and 8E+1 are both 80."""
    if value is None:
        return "none"
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _rows(outcomes: Iterable[Outcome]) -> list[str]:
    lines = ["| Row | Human | A | B | D | Goes to | Reasons |", "|---|---|---|---|---|---|---|"]
    for one in outcomes:
        a, b = (reading.total for reading in one.readings)
        human = " and ".join(_plain(score) for score in one.item.human) or "adversarial"
        cells = [
            one.item.row,
            human,
            _plain(a),
            _plain(b),
            "none" if a is None or b is None else _plain(abs(a - b)),
            "judge" if one.went_to_judge else "score",
            ", ".join(one.reasons) or "none",
        ]
        lines.append(f"| {' | '.join(cell.replace('|', '/') for cell in cells)} |")
    return lines


def _total_cost(outcomes: Iterable[Outcome]) -> str:
    total = Decimal(0)
    for outcome in outcomes:
        if outcome.cost is None:
            return "unknown"
        total += outcome.cost
    return f"{total:.4f}"


def write_report(  # noqa: PLR0913 - what identifies the run
    measured: Measured,
    outcomes: Sequence[Outcome],
    *,
    title: str,
    models: tuple[str, str],
    prompt_version: str,
    fingerprint: str,
    when: str,
) -> str:
    result = (
        "**Result: all five targets are met. An administrator can accept this run.**"
        if measured.can_be_accepted
        else "**Result: it cannot be accepted.**"
    )
    lines = [
        f"# Benchmark: {title}",
        "",
        f"{when}. Prompt version `{prompt_version}`. Gold set `{fingerprint[:16]}`.",
        "",
        result,
        *(f"- {obstacle}" for obstacle in measured.obstacles),
        "",
        "## Targets",
        "",
        *_targets(measured),
        "",
        f"Graded submissions: {measured.graded}, of which {measured.scored} have two valid scores. "
        f"Adversarial: {measured.adversarial}, of which {measured.flagged} were noticed as such.",
        "",
        LIMITS,
        "",
        "## The two evaluators",
        "",
        *_evaluators(models, measured.a, measured.b),
        "",
        f"Cost of the whole run in US dollars: {_total_cost(outcomes)}",
        "",
        "## Agreement",
        "",
        f"- Between A and B, ICC(2,1): {_number(measured.evaluators_icc)}",
        f"- Between the mean of both and the human score, ICC(2,1): {_number(measured.human_icc)}",
        f"- Mean distance between two people: {_number(measured.human_gap)}",
        "",
        "## Every submission",
        "",
        *_rows(outcomes),
    ]
    return "\n".join(lines) + "\n"
