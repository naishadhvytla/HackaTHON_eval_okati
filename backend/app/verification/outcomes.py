"""What one evaluator call produced: a completed (validated) output, a failure, or nothing.

Phase 2's retry loop maps transport errors to a ``FailureKind``. Phase 3's worker uses
RECOVERY_EXHAUSTED when lease recovery runs out.
"""

from dataclasses import dataclass
from enum import StrEnum

from app.verification.gates import OutputValidation


class FailureKind(StrEnum):
    """Why an evaluator call failed after every permitted attempt."""

    TIMEOUT = "TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    TRANSPORT = "TRANSPORT"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    CLIENT_ERROR = "CLIENT_ERROR"
    RECOVERY_EXHAUSTED = "RECOVERY_EXHAUSTED"


@dataclass(frozen=True, slots=True)
class Completed:
    """The evaluator returned text, and it was validated (it may still be INVALID)."""

    validation: OutputValidation


@dataclass(frozen=True, slots=True)
class Failed:
    """The evaluator call failed after every permitted attempt (FR-07)."""

    kind: FailureKind
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Missing:
    """No result was recorded for this evaluator."""


type EvaluatorOutcome = Completed | Failed | Missing
