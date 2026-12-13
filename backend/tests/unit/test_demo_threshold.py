"""The decision-matrix demo reproduces SRS section 5.2 row for row."""

from decimal import Decimal

import pytest

from scripts.demo_threshold import format_exact, main, matrix_rows

EXPECTED = [
    ("1", "82.00", "85.00", "3.00", "AUTO_FINALIZED", "83.5"),
    ("2", "80.00", "85.00", "5.00", "AUTO_FINALIZED", "82.5"),
    ("3", "80.00", "85.01", "5.01", "MANUAL_REVIEW", "set by judge"),
    ("4", "78.00", "85.00", "7.00", "MANUAL_REVIEW", "set by judge"),
    ("5", "80.00", "FAILED", "not used", "MANUAL_REVIEW", "set by judge"),
    ("6", "INVALID", "81.00", "not used", "MANUAL_REVIEW", "set by judge"),
    ("7", "90.00", "91.00", "1.00", "MANUAL_REVIEW", "set by judge"),
    ("8", "84.00", "85.00", "1.00", "MANUAL_REVIEW", "set by judge"),
    ("9", "none", "none", "not used", "UNSUPPORTED", "no marks assigned"),
]


def test_matrix_rows_match_srs_section_5_2() -> None:
    rows = [(r.case, r.a, r.b, r.d, r.decision, r.final_score) for r in matrix_rows()]
    assert rows == EXPECTED


def test_conditions_name_the_reason() -> None:
    conditions = [r.condition for r in matrix_rows()]
    assert conditions[2] == "D_ABOVE_THRESHOLD"
    assert conditions[4] == "EVALUATOR_B_FAILED:TIMEOUT"
    assert conditions[5] == "EVALUATOR_A_INVALID"
    assert conditions[6] == "INJECTION_PRESCAN"
    assert conditions[7] == "CRITERION_GAP:C2"
    assert conditions[8] == "UNSUPPORTED"


def test_main_prints_the_table(capsys: pytest.CaptureFixture[str]) -> None:
    main()
    out = capsys.readouterr().out
    assert "Decision" in out
    assert "AUTO_FINALIZATION_ENABLED" in out
    assert len([line for line in out.splitlines() if line[:1].isdigit()]) == 9


@pytest.mark.parametrize(
    ("value", "shown"),
    [("3", "3.00"), ("85.01", "85.01"), ("5.004", "5.004"), ("82.5", "82.50")],
)
def test_scores_are_shown_exactly_never_rounded_for_display(value: str, shown: str) -> None:
    # A D of 5.004 must not print as 5.00 next to a MANUAL_REVIEW decision.
    assert format_exact(Decimal(value)) == shown
