"""Print the SRS section 5.2 decision matrix as the verification engine computes it.

Run from backend/:  uv run python -m scripts.demo_threshold

It uses the test builders' sample rubric and recorded score sets, so it needs no key and no
network.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from app.evaluation.routing import route
from app.verification.decide import decide
from app.verification.outcomes import Completed, EvaluatorOutcome, Failed, FailureKind, Missing
from app.verification.scoring import server_total
from tests.support.builders import (
    A78,
    A80,
    A81_EDGE,
    A82,
    A84_GAP,
    A90,
    B85,
    B85_01,
    B85_GAP,
    B91,
    completed,
    sample_rubric,
)

RUBRIC = sample_rubric()
HEADERS = ("Case", "A", "B", "D", "Condition", "Decision", "Final score")


@dataclass(frozen=True, slots=True)
class Row:
    case: str
    a: str
    b: str
    d: str
    condition: str
    decision: str
    final_score: str


def format_exact(value: Decimal) -> str:
    """Show at least two decimal places, never rounded: 3 shows as 3.00, 5.004 as 5.004."""
    exponent = value.as_tuple().exponent
    places = max(2, -exponent) if isinstance(exponent, int) else 2
    return f"{value:.{places}f}"


def _side(outcome: EvaluatorOutcome) -> str:
    """One evaluator's column: its server-recomputed total, or why there is none."""
    if isinstance(outcome, Failed):
        return "FAILED"
    if isinstance(outcome, Missing):
        return "none"
    output = outcome.validation.output
    if output is None or not outcome.validation.is_valid:
        return "INVALID"
    return format_exact(server_total(output))


def _row(
    case: str, a: EvaluatorOutcome, b: EvaluatorOutcome, prescan_flags: tuple[str, ...] = ()
) -> Row:
    result = decide(a, b, RUBRIC, prescan_flags=prescan_flags)
    return Row(
        case=case,
        a=_side(a),
        b=_side(b),
        d="not used" if result.comparison is None else format_exact(result.comparison.d),
        condition=", ".join(str(r) for r in result.reasons) or "valid, no flags",
        decision=result.decision.value,
        final_score="set by judge" if result.final_score is None else str(result.final_score),
    )


def _omits_c6(scores: Mapping[str, str]) -> Completed:
    return completed({k: v for k, v in scores.items() if k != "C6"})


def matrix_rows() -> list[Row]:
    unsupported = route(
        None, submission_supported=False, budget_blocked=False, auto_finalization_enabled=True
    )
    return [
        _row("1", completed(A82), completed(B85)),
        _row("2", completed(A80), completed(B85)),
        _row("3", completed(A80), completed(B85_01)),
        _row("4", completed(A78), completed(B85)),
        _row("5", completed(A80), Failed(FailureKind.TIMEOUT)),
        _row("6", _omits_c6(A82), completed(A81_EDGE)),
        _row("7", completed(A90), completed(B91), prescan_flags=("note_to_ai_judge",)),
        _row("8", completed(A84_GAP), completed(B85_GAP)),
        Row(
            case="9",
            a="none",
            b="none",
            d="not used",
            condition=", ".join(str(r) for r in unsupported.reasons),
            decision=str(unsupported.reasons[0]),
            final_score="no marks assigned",
        ),
    ]


def render(rows: list[Row]) -> str:
    table = [HEADERS] + [
        (r.case, r.a, r.b, r.d, r.condition, r.decision, r.final_score) for r in rows
    ]
    widths = [max(len(line[i]) for line in table) for i in range(len(HEADERS))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(line, widths, strict=True)) for line in table]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(line.rstrip() for line in lines)


def main() -> None:
    print("SRS 5.2 decision matrix, as computed by the verification engine")
    print()
    print(render(matrix_rows()))
    print()
    print(
        "In a live event, AUTO_FINALIZATION_ENABLED stays false until a gold-set benchmark run\n"
        "is accepted (DEC-07). Rows 1 and 2 would then go to a judge with the reason\n"
        "AUTO_FINALIZATION_DISABLED."
    )


if __name__ == "__main__":
    main()
