"""Rubric model rules (FR-03, BD-03, DEC-48)."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.verification.models import Criterion, Rubric
from tests.support.builders import RUBRIC_VERSION, sample_rubric


def _rubric(*marks: str, names: tuple[str, ...] | None = None) -> Rubric:
    labels = names or tuple(f"Criterion {i}" for i in range(len(marks)))
    return Rubric(
        rubric_id="R",
        version="R@1",
        criteria=tuple(
            Criterion(criterion_id=f"C{i}", name=label, max_marks=Decimal(m))
            for i, (m, label) in enumerate(zip(marks, labels, strict=True), start=1)
        ),
    )


def test_sample_rubric_is_valid_and_totals_100() -> None:
    rubric = sample_rubric()
    assert rubric.version == RUBRIC_VERSION
    assert [c.criterion_id for c in rubric.criteria] == ["C1", "C2", "C3", "C4", "C5", "C6"]
    assert sum(c.max_marks for c in rubric.criteria) == Decimal(100)
    assert rubric.criteria_by_id["C3"].max_marks == Decimal(25)


@pytest.mark.parametrize("marks", [("50", "49"), ("50", "51"), ("50", "49.99"), ("100.01",)])
def test_tc06_rubric_total_must_be_exactly_100(marks: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError, match="total"):
        _rubric(*marks)


def test_rubric_accepts_fractional_marks_totalling_100() -> None:
    rubric = _rubric("12.5", "87.5")
    assert [c.max_marks for c in rubric.criteria] == [Decimal("12.5"), Decimal("87.5")]


@pytest.mark.parametrize("bad", ["0", "-5"])
def test_rubric_rejects_non_positive_max_marks(bad: str) -> None:
    with pytest.raises(ValidationError):
        _rubric(bad, "100")


@pytest.mark.parametrize("bad", ["NaN", "Infinity"])
def test_rubric_rejects_non_finite_max_marks(bad: str) -> None:
    with pytest.raises(ValidationError):
        _rubric(bad, "100")


def test_rubric_rejects_duplicate_criterion_ids() -> None:
    criterion = Criterion(criterion_id="C1", name="One", max_marks=Decimal(50))
    twin = Criterion(criterion_id="C1", name="Two", max_marks=Decimal(50))
    with pytest.raises(ValidationError, match="duplicate criterion id"):
        Rubric(rubric_id="R", version="R@1", criteria=(criterion, twin))


def test_rubric_rejects_duplicate_names_ignoring_case_and_spaces() -> None:
    with pytest.raises(ValidationError, match="duplicate criterion name"):
        _rubric("50", "50", names=("Impact", " impact "))


def test_rubric_requires_at_least_one_criterion() -> None:
    with pytest.raises(ValidationError):
        Rubric(rubric_id="R", version="R@1", criteria=())


@pytest.mark.parametrize("bad_id", ["", "C 1", "C1:x", "x" * 33])
def test_criterion_id_must_be_a_short_token(bad_id: str) -> None:
    with pytest.raises(ValidationError):
        Criterion(criterion_id=bad_id, name="Name", max_marks=Decimal(100))


def test_rubric_total_is_exact_not_rounded() -> None:
    # 50 + (50 + 1E-450) is just above 100. The default 28-digit context would round the sum
    # to exactly 100 and accept the rubric. The exact context must refuse it (DEC-48).
    tiny_over = "50." + "0" * 449 + "1"
    with pytest.raises(ValidationError, match="exactly"):
        _rubric("50", tiny_over)


def test_models_are_immutable() -> None:
    rubric = sample_rubric()
    with pytest.raises(ValidationError):
        rubric.version = "other"
