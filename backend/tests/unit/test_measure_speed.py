"""The arithmetic of the speed measurement (NFR-01)."""

import pytest

from app.evaluation.retry import RetryPolicy
from scripts.measure_speed import Timing, concurrency_for, percentile, report, worst_call_seconds


def test_the_95_percent_value_is_one_of_the_measured_ones() -> None:
    values = [float(n) for n in range(1, 101)]
    assert percentile(values, 0.95) == 95.0
    assert percentile([3.0, 1.0, 2.0], 0.95) == 3.0
    assert percentile([7.0], 0.5) == 7.0
    with pytest.raises(ValueError, match="no values"):
        percentile([], 0.95)


def test_the_worst_call_counts_every_attempt_and_pause() -> None:
    policy = RetryPolicy(
        max_attempts=3, timeout_seconds=120, backoff_base_seconds=1, backoff_jitter_seconds=0.5
    )
    assert worst_call_seconds(policy) == 3 * 120 + (1 + 0.5) + (2 + 0.5)


def test_enough_jobs_run_at_once_to_finish_in_time() -> None:
    assert concurrency_for(300, 30, 600) == 15
    assert concurrency_for(301, 30, 600) == 16
    assert concurrency_for(1, 30, 600) == 1


def test_the_report_names_every_page_and_says_whether_it_is_fast_enough() -> None:
    pages = [Timing("Judge", "Queue", [0.1, 0.2, 0.3], 0), Timing("Team", "Result", [4.0], 1)]
    text = report(300, 3, pages, [0.5, 0.6], 0.01)
    assert "| Judge | Queue | 200 ms | 300 ms | 300 ms | 0 |" in text
    assert "| Team | Result | 4,000 ms | 4,000 ms | 4,000 ms | 1 |" in text
    assert "OVER the 3 s target" in text
    assert "15 jobs at once" in text
