"""Random spot checks of auto-finalized results (FR-13, TC-28).

A configurable share of the auto-finalized jobs, rounded up, is chosen at random for a judge to
check. The randomness comes from the operating system (``secrets.SystemRandom``), unless a test
injects a seeded source. The record names the source and the share, so the selection can be
audited.
"""

import math
import random
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class SpotCheckOutcome(StrEnum):
    AGREES = "AGREES"
    DISAGREES = "DISAGREES"


@dataclass(frozen=True, slots=True)
class SpotCheckSample:
    selected: tuple[str, ...]
    share: Decimal
    population: int
    method: str


def select_for_spot_check(
    job_ids: Sequence[str], share: Decimal, rng: random.Random | None = None
) -> SpotCheckSample:
    if not (share.is_finite() and Decimal(0) <= share <= Decimal(1)):
        msg = f"spot-check share must be between 0 and 1, got {share}"
        raise ValueError(msg)
    if len(set(job_ids)) != len(job_ids):
        msg = "duplicate job ids in the spot-check population"
        raise ValueError(msg)
    source = rng if rng is not None else secrets.SystemRandom()
    size = math.ceil(len(job_ids) * share)
    selected = tuple(sorted(source.sample(list(job_ids), size)))
    method = "secrets.SystemRandom" if rng is None else type(rng).__name__
    return SpotCheckSample(selected=selected, share=share, population=len(job_ids), method=method)
