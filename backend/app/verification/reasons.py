"""Stable reason codes for gates, decisions and routing (FR-09, FR-11).

Codes are part of the audit record and the judge screen. Never rename one: add a new code.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Final


class ReasonCode(StrEnum):
    """Stable reason codes. Each value equals its name."""

    # Gate 1: schema
    SCHEMA_INVALID = "SCHEMA_INVALID"
    # Gate 2: rubric version
    RUBRIC_VERSION_MISMATCH = "RUBRIC_VERSION_MISMATCH"
    # Gate 3: criteria set
    MISSING_CRITERIA = "MISSING_CRITERIA"
    DUPLICATE_CRITERION = "DUPLICATE_CRITERION"
    UNKNOWN_CRITERIA = "UNKNOWN_CRITERIA"
    # Gate 4: score range
    SCORE_NOT_FINITE = "SCORE_NOT_FINITE"
    SCORE_OUT_OF_RANGE = "SCORE_OUT_OF_RANGE"
    # Gate 5: evidence
    EVIDENCE_COUNT = "EVIDENCE_COUNT"
    EVIDENCE_UNRESOLVED = "EVIDENCE_UNRESOLVED"
    INSUFFICIENT_EVIDENCE_NO_REASON = "INSUFFICIENT_EVIDENCE_NO_REASON"
    # Gate 6: justification
    NO_JUSTIFICATION = "NO_JUSTIFICATION"
    # Gate 7: total
    TOTAL_MISMATCH = "TOTAL_MISMATCH"
    # Decision reasons, FR-11
    EVALUATOR_A_MISSING = "EVALUATOR_A_MISSING"
    EVALUATOR_B_MISSING = "EVALUATOR_B_MISSING"
    EVALUATOR_A_FAILED = "EVALUATOR_A_FAILED"
    EVALUATOR_B_FAILED = "EVALUATOR_B_FAILED"
    EVALUATOR_A_INVALID = "EVALUATOR_A_INVALID"
    EVALUATOR_B_INVALID = "EVALUATOR_B_INVALID"
    DATA_INCONSISTENT = "DATA_INCONSISTENT"
    INJECTION_PRESCAN = "INJECTION_PRESCAN"
    INJECTION_FLAG_A = "INJECTION_FLAG_A"
    INJECTION_FLAG_B = "INJECTION_FLAG_B"
    CRITERION_GAP = "CRITERION_GAP"
    D_ABOVE_THRESHOLD = "D_ABOVE_THRESHOLD"
    ARITHMETIC_NOT_EXACT = "ARITHMETIC_NOT_EXACT"
    # Routing
    UNSUPPORTED = "UNSUPPORTED"
    BUDGET_CAP = "BUDGET_CAP"
    EVIDENCE_INCOMPLETE = "EVIDENCE_INCOMPLETE"
    VERIFICATION_MISSING = "VERIFICATION_MISSING"
    AUTO_FINALIZATION_DISABLED = "AUTO_FINALIZATION_DISABLED"
    # Extensions beyond the SRS core, switched off at first (DEC-125)
    QUOTE_NOT_FOUND = "QUOTE_NOT_FOUND"
    WEAK_EVIDENCE = "WEAK_EVIDENCE"
    NEAR_CUT_OFF = "NEAR_CUT_OFF"
    EXTENSION_FAILED = "EXTENSION_FAILED"


INJECTION_REASONS: Final = frozenset(
    {ReasonCode.INJECTION_PRESCAN, ReasonCode.INJECTION_FLAG_A, ReasonCode.INJECTION_FLAG_B}
)


@dataclass(frozen=True, slots=True)
class Reason:
    """A reason code with an optional subject, rendered as ``CODE`` or ``CODE:subject``."""

    code: ReasonCode
    subject: str | None = None

    def __str__(self) -> str:
        return self.code.value if self.subject is None else f"{self.code.value}:{self.subject}"


class GateStatus(StrEnum):
    """A gate outcome. NOT_EVALUATED occurs only for gates 2 to 7 after a schema failure."""

    PASSED = "PASSED"
    FAILED = "FAILED"
    NOT_EVALUATED = "NOT_EVALUATED"
