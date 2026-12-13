"""The seven validation gates and ``validate_output`` (FR-09).

Every gate runs and reports; nothing short-circuits. If gate 1 (schema) fails, gates 2 to 7
cannot run and are recorded as NOT_EVALUATED. An output that fails any gate is INVALID. The raw
text is kept unchanged, and nothing is ever corrected.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, DecimalException
from enum import StrEnum
from typing import Final

from app.verification.models import EvaluatorOutput, Rubric
from app.verification.numeric import exact_abs_diff, exact_sum
from app.verification.parsing import parse_evaluator_output
from app.verification.reasons import GateStatus, Reason, ReasonCode

TOTAL_TOLERANCE: Final = Decimal("0.01")
MIN_EVIDENCE_REFS: Final = 1
MAX_EVIDENCE_REFS: Final = 3
GATE_NAMES: Final = (
    "schema",
    "rubric_version",
    "criteria_set",
    "score_range",
    "evidence",
    "justification",
    "total",
)
_GATE_NUMBERS: Final = tuple(range(1, len(GATE_NAMES) + 1))
# Letters by Unicode category that render as nothing (Hangul fillers). They do not count as text.
_INVISIBLE_LETTERS: Final = frozenset(map(chr, (0x115F, 0x1160, 0x3164, 0xFFA0)))


class ValidationStatus(StrEnum):
    """VALID only if all seven gates passed."""

    VALID = "VALID"
    INVALID = "INVALID"


@dataclass(frozen=True, slots=True)
class GateResult:
    """One gate's outcome. A gate has reasons if and only if it FAILED."""

    gate: int
    name: str
    status: GateStatus
    reasons: tuple[Reason, ...]
    details: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.gate not in _GATE_NUMBERS or self.name != GATE_NAMES[self.gate - 1]:
            msg = f"gate number and name do not match: {self.gate} {self.name!r}"
            raise ValueError(msg)
        if (self.status is GateStatus.FAILED) != bool(self.reasons):
            msg = "a gate has reasons if and only if it FAILED"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class OutputValidation:
    """One evaluator output checked against all seven gates. VALID only if every gate passed."""

    raw: str
    rubric: Rubric
    output: EvaluatorOutput | None
    gates: tuple[GateResult, ...]

    def __post_init__(self) -> None:
        if tuple(g.gate for g in self.gates) != _GATE_NUMBERS:
            msg = "an output validation must hold the results of gates 1 to 7, in order"
            raise ValueError(msg)
        schema = self.gates[0].status
        if schema is GateStatus.NOT_EVALUATED:
            msg = "the schema gate always runs"
            raise ValueError(msg)
        if (schema is GateStatus.PASSED) != (self.output is not None):
            msg = "an output exists if and only if the schema gate passed"
            raise ValueError(msg)
        skipped = schema is GateStatus.FAILED
        if any((g.status is GateStatus.NOT_EVALUATED) != skipped for g in self.gates[1:]):
            msg = "gates 2 to 7 are NOT_EVALUATED if and only if the schema gate failed"
            raise ValueError(msg)

    @property
    def rubric_version(self) -> str:
        return self.rubric.version

    @property
    def status(self) -> ValidationStatus:
        passed = all(g.status is GateStatus.PASSED for g in self.gates)
        return ValidationStatus.VALID if passed else ValidationStatus.INVALID

    @property
    def is_valid(self) -> bool:
        return self.status is ValidationStatus.VALID

    @property
    def reasons(self) -> tuple[Reason, ...]:
        return tuple(reason for gate in self.gates for reason in gate.reasons)


def has_text(value: str | None) -> bool:
    """True if ``value`` contains at least one visible letter or digit, in any script.

    Whitespace, punctuation alone, format characters, combining marks and fillers do not count
    (DEC-50).
    """
    if value is None:
        return False
    return any(ch.isalnum() and ch not in _INVISIBLE_LETTERS for ch in value)


def _gate(number: int, reasons: Iterable[Reason]) -> GateResult:
    unique = tuple(dict.fromkeys(reasons))
    status = GateStatus.FAILED if unique else GateStatus.PASSED
    return GateResult(gate=number, name=GATE_NAMES[number - 1], status=status, reasons=unique)


def check_rubric_version(output: EvaluatorOutput, rubric: Rubric) -> GateResult:
    """Gate 2: the output names the job's rubric version."""
    matches = output.rubric_version == rubric.version
    return _gate(2, [] if matches else [Reason(ReasonCode.RUBRIC_VERSION_MISMATCH)])


def check_criteria_set(output: EvaluatorOutput, rubric: Rubric) -> GateResult:
    """Gate 3: every rubric criterion appears exactly once; none missing, duplicated or unknown."""
    counts = Counter(a.criterion_id for a in output.criteria)
    expected = [c.criterion_id for c in rubric.criteria]
    known = set(expected)
    reasons = [Reason(ReasonCode.MISSING_CRITERIA, cid) for cid in expected if counts[cid] == 0]
    reasons += [Reason(ReasonCode.DUPLICATE_CRITERION, cid) for cid in expected if counts[cid] > 1]
    reasons += [Reason(ReasonCode.UNKNOWN_CRITERIA, cid) for cid in counts if cid not in known]
    return _gate(3, reasons)


def check_score_range(output: EvaluatorOutput, rubric: Rubric) -> GateResult:
    """Gate 4: every known criterion's score is finite and within 0 to its maximum."""
    by_id = rubric.criteria_by_id
    reasons: list[Reason] = []
    for assessment in output.criteria:
        criterion = by_id.get(assessment.criterion_id)
        if criterion is None:
            continue  # unknown criteria are reported by gate 3
        score = assessment.score
        if not score.is_finite():
            reasons.append(Reason(ReasonCode.SCORE_NOT_FINITE, assessment.criterion_id))
        elif score < 0 or score > criterion.max_marks:
            reasons.append(Reason(ReasonCode.SCORE_OUT_OF_RANGE, assessment.criterion_id))
    return _gate(4, reasons)


def check_evidence(output: EvaluatorOutput, evidence_ids: frozenset[str]) -> GateResult:
    """Gate 5: 1 to 3 distinct references, or the insufficient_evidence flag with a reason.

    With the flag, at most 3 references are allowed. Every reference must resolve to an
    evidence unit in the package (DEC-43). A repeated reference is not counted as more
    evidence: it makes the output INVALID (DEC-51).
    """
    reasons: list[Reason] = []
    for assessment in output.criteria:
        cid = assessment.criterion_id
        refs = assessment.evidence_refs
        count = len(refs)
        if len(set(refs)) != count:
            reasons.append(Reason(ReasonCode.EVIDENCE_COUNT, cid))
        if assessment.insufficient_evidence:
            if not has_text(assessment.insufficient_evidence_reason):
                reasons.append(Reason(ReasonCode.INSUFFICIENT_EVIDENCE_NO_REASON, cid))
            if count > MAX_EVIDENCE_REFS:
                reasons.append(Reason(ReasonCode.EVIDENCE_COUNT, cid))
        elif not MIN_EVIDENCE_REFS <= count <= MAX_EVIDENCE_REFS:
            reasons.append(Reason(ReasonCode.EVIDENCE_COUNT, cid))
        if any(ref not in evidence_ids for ref in refs):
            reasons.append(Reason(ReasonCode.EVIDENCE_UNRESOLVED, cid))
    return _gate(5, reasons)


def check_justification(output: EvaluatorOutput) -> GateResult:
    """Gate 6: every criterion has a justification with real text in it."""
    reasons = [
        Reason(ReasonCode.NO_JUSTIFICATION, a.criterion_id)
        for a in output.criteria
        if not has_text(a.justification)
    ]
    return _gate(6, reasons)


def check_total(output: EvaluatorOutput) -> GateResult:
    """Gate 7: the reported total equals the exactly recomputed sum, within 0.01.

    A total that is not finite, or that cannot be computed exactly, fails (DEC-46, DEC-48).
    """
    try:
        recomputed = exact_sum(a.score for a in output.criteria)
        difference = exact_abs_diff(output.reported_total, recomputed)
    except DecimalException:
        return _gate(7, [Reason(ReasonCode.TOTAL_MISMATCH)])
    return _gate(7, [Reason(ReasonCode.TOTAL_MISMATCH)] if difference > TOTAL_TOLERANCE else [])


def validate_output(raw: str, rubric: Rubric, evidence_ids: frozenset[str]) -> OutputValidation:
    """Run all seven gates on one raw evaluator output, against the job's rubric and package."""
    parsed = parse_evaluator_output(raw)
    if parsed.output is None:
        schema = GateResult(
            gate=1,
            name=GATE_NAMES[0],
            status=GateStatus.FAILED,
            reasons=(Reason(ReasonCode.SCHEMA_INVALID),),
            details=parsed.errors,
        )
        not_run = tuple(
            GateResult(gate=n, name=GATE_NAMES[n - 1], status=GateStatus.NOT_EVALUATED, reasons=())
            for n in _GATE_NUMBERS[1:]
        )
        return OutputValidation(raw, rubric, None, (schema, *not_run))
    output = parsed.output
    gates = (
        _gate(1, []),
        check_rubric_version(output, rubric),
        check_criteria_set(output, rubric),
        check_score_range(output, rubric),
        check_evidence(output, evidence_ids),
        check_justification(output),
        check_total(output),
    )
    return OutputValidation(raw, rubric, output, gates)
