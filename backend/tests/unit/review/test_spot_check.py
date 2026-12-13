"""Random spot-check sample of auto-finalized results (FR-13, TC-28)."""

import random
from decimal import Decimal

import pytest

from app.review.spot_check import select_for_spot_check

JOBS = [f"job-{n:02d}" for n in range(1, 21)]


@pytest.mark.parametrize(
    ("count", "share", "expected"),
    [
        (20, "0.10", 2),
        (21, "0.10", 3),
        (10, "0.10", 1),
        (5, "0.10", 1),
        (0, "0.10", 0),
        (20, "0", 0),
        (20, "1", 20),
    ],
)
def test_tc28_sample_size_is_the_share_rounded_up(count: int, share: str, expected: int) -> None:
    jobs = [f"j{n}" for n in range(count)]
    sample = select_for_spot_check(jobs, Decimal(share), random.Random(7))  # noqa: S311
    assert len(sample.selected) == expected
    assert sample.population == count
    assert sample.share == Decimal(share)


def test_tc28_sample_is_random_and_recorded() -> None:
    first = select_for_spot_check(JOBS, Decimal("0.25"), random.Random(1))  # noqa: S311
    second = select_for_spot_check(JOBS, Decimal("0.25"), random.Random(2))  # noqa: S311
    assert set(first.selected) <= set(JOBS)
    assert len(set(first.selected)) == len(first.selected)
    assert first.selected != second.selected
    assert list(first.selected) == sorted(first.selected)


def test_default_randomness_is_the_operating_system_source() -> None:
    sample = select_for_spot_check(JOBS, Decimal("0.10"))
    assert sample.method == "secrets.SystemRandom"
    assert len(sample.selected) == 2


def test_an_injected_source_is_named_in_the_record() -> None:
    sample = select_for_spot_check(JOBS, Decimal("0.10"), random.Random(3))  # noqa: S311
    assert sample.method == "Random"


@pytest.mark.parametrize("bad", ["-0.1", "1.1", "NaN"])
def test_share_must_be_between_0_and_1(bad: str) -> None:
    with pytest.raises(ValueError, match="share"):
        select_for_spot_check(JOBS, Decimal(bad))


def test_duplicate_job_ids_are_refused() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        select_for_spot_check(["j1", "j1"], Decimal("0.5"))
