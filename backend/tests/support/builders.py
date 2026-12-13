"""Test builders: the sample rubric, score sets and exact-decimal raw evaluator JSON.

Raw outputs are built as JSON *text* with decimals written digit for digit. Tests therefore go
through the same parse path as real model output, and no float ever appears.
"""

import json
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from app.package.models import EvidenceUnit, FrozenPackage, TruncationRecord
from app.verification.gates import validate_output
from app.verification.models import Band, Criterion, Rubric
from app.verification.outcomes import Completed

RUBRIC_ID = "CAA-HACK-GEN"
RUBRIC_VERSION = "CAA-HACK-GEN@1.0"
EVIDENCE_IDS = frozenset({"F1:p1:s1", "F1:p2:s1", "F1:p3:s1", "F2:s1", "F2:s2"})
DEFAULT_REFS: tuple[str, ...] = ("F1:p1:s1",)

_CRITERIA = (
    ("C1", "Problem understanding", "15"),
    ("C2", "Solution design", "20"),
    ("C3", "Implementation", "25"),
    ("C4", "Innovation and use of AI", "20"),
    ("C5", "Impact", "10"),
    ("C6", "Documentation and presentation", "10"),
)

# Score sets from SRS section 5.2 and TC-13, TC-14, TC-19 and TC-20.
# Criterion gaps stay within 40% unless the name contains GAP.
A82 = {"C1": "12", "C2": "16", "C3": "21", "C4": "16", "C5": "8", "C6": "9"}
B85 = {"C1": "13", "C2": "17", "C3": "22", "C4": "17", "C5": "8", "C6": "8"}
A80 = {"C1": "12", "C2": "16", "C3": "20", "C4": "16", "C5": "8", "C6": "8"}
B84_99 = {**B85, "C6": "7.99"}
B85_01 = {**B85, "C6": "8.01"}
A78 = {"C1": "11", "C2": "16", "C3": "20", "C4": "15", "C5": "8", "C6": "8"}
A90 = {"C1": "14", "C2": "18", "C3": "22", "C4": "18", "C5": "9", "C6": "9"}
B91 = {"C1": "14", "C2": "18", "C3": "23", "C4": "18", "C5": "9", "C6": "9"}
# Row 8: D is 1.00, but C2 (worth 20 marks, limit 8.00) differs by 9.00.
A84_GAP = {"C1": "13", "C2": "10", "C3": "25", "C4": "18", "C5": "9", "C6": "9"}
B85_GAP = {"C1": "13", "C2": "19", "C3": "22", "C4": "17", "C5": "7", "C6": "7"}
# The 40% boundary on C2 (worth 20 marks, limit 8.00). D is 5.00 in both cases.
A81_EDGE = {"C1": "13", "C2": "10", "C3": "25", "C4": "17", "C5": "8", "C6": "8"}
B86_GAP_8 = {"C1": "13", "C2": "18", "C3": "22", "C4": "17", "C5": "8", "C6": "8"}
B86_GAP_9 = {"C1": "13", "C2": "19", "C3": "21", "C4": "17", "C5": "8", "C6": "8"}


def sample_rubric() -> Rubric:
    """The sample rubric from the guide's Appendix B, totalling exactly 100."""
    return Rubric(
        rubric_id=RUBRIC_ID,
        version=RUBRIC_VERSION,
        criteria=tuple(
            Criterion(
                criterion_id=cid,
                name=name,
                description=f"How well the team shows {name.lower()}.",
                max_marks=Decimal(marks),
                bands=(Band(label="Strong", description="Clear, specific evidence throughout."),),
            )
            for cid, name, marks in _CRITERIA
        ),
    )


def criterion_entry(
    criterion_id: str,
    score: str | Decimal,
    *,
    refs: Sequence[str] = DEFAULT_REFS,
    insufficient_evidence: bool = False,
    insufficient_evidence_reason: str | None = None,
    justification: str = "The evidence shows this clearly.",
    feedback: str = "Keep building on this.",
) -> dict[str, Any]:
    return {
        "criterion_id": criterion_id,
        "score": Decimal(score),
        "evidence_refs": list(refs),
        "insufficient_evidence": insufficient_evidence,
        "insufficient_evidence_reason": insufficient_evidence_reason,
        "justification": justification,
        "feedback": feedback,
    }


def output_dict(
    scores: Mapping[str, str | Decimal],
    *,
    rubric_version: str = RUBRIC_VERSION,
    reported_total: str | Decimal | None = None,
    suspected_injection: bool = False,
    injection_reason: str | None = None,
) -> dict[str, Any]:
    """Return an evaluator output as a dict. The reported total defaults to the exact sum."""
    total = (
        Decimal(reported_total)
        if reported_total is not None
        else sum((Decimal(s) for s in scores.values()), Decimal(0))
    )
    return {
        "rubric_version": rubric_version,
        "criteria": [criterion_entry(cid, score) for cid, score in scores.items()],
        "overall_feedback": "A solid submission with room to grow.",
        "strengths": ["Clear problem statement"],
        "improvements": ["Add tests"],
        "reported_total": total,
        "suspected_injection": suspected_injection,
        "injection_reason": injection_reason,
    }


def to_json(value: object) -> str:
    """Serialize to JSON text: Decimals digit for digit, NaN and Infinity as bare tokens."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal | int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, Mapping):
        items = ", ".join(f"{json.dumps(str(k))}: {to_json(v)}" for k, v in value.items())
        return "{" + items + "}"
    if isinstance(value, list | tuple):
        return "[" + ", ".join(to_json(v) for v in value) + "]"
    msg = f"cannot serialize {type(value).__name__}"
    raise TypeError(msg)


def raw_output(scores: Mapping[str, str | Decimal], **overrides: Any) -> str:
    return to_json(output_dict(scores, **overrides))


def completed(
    scores: Mapping[str, str | Decimal], rubric: Rubric | None = None, **overrides: Any
) -> Completed:
    """An evaluator outcome whose raw output has been validated against ``rubric``."""
    return Completed(
        validate_output(raw_output(scores, **overrides), rubric or sample_rubric(), EVIDENCE_IDS)
    )


PROBLEM_STATEMENT = (
    "Campus Queue Intelligence: reduce waiting time at campus service counters such as the "
    "canteen, library desk and fee office, using data the campus already has."
)
PROMPT_VERSION_FOR_TESTS = "dual-lens-eval-test"
_UNITS = (
    ("F1:p1:s1", "F1", "page 1, section 1", "Lunch queues at the canteen average 25 minutes."),
    ("F1:p2:s1", "F1", "page 2, section 1", "A forecasting service predicts queue length."),
    ("F1:p3:s1", "F1", "page 3, section 1", "The prototype is a FastAPI service with a dashboard."),
    ("F2:s1", "F2", "README, Overview", "Run with docker compose up; tests cover the predictor."),
    ("F2:s2", "F2", "README, Results", "In a two-week pilot, average wait fell to 14 minutes."),
)


def sample_units() -> tuple[EvidenceUnit, ...]:
    return tuple(
        EvidenceUnit(unit_id=uid, source_file=src, location=loc, kind="text", text=text)
        for uid, src, loc, text in _UNITS
    )


def sample_package(**overrides: Any) -> FrozenPackage:
    """A frozen package whose evidence-unit IDs equal EVIDENCE_IDS."""
    units = sample_units()
    fields: dict[str, Any] = {
        "problem_statement": PROBLEM_STATEMENT,
        "rubric": sample_rubric(),
        "prompt_version": PROMPT_VERSION_FOR_TESTS,
        "units": units,
        "truncation": TruncationRecord(
            truncated=False,
            original_chars=sum(len(u.text) for u in units),
            kept_chars=sum(len(u.text) for u in units),
        ),
    }
    fields.update(overrides)
    return FrozenPackage(**fields)
