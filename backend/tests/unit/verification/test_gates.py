"""The seven validation gates (FR-09, TC-09 to TC-12, DEC-43, DEC-46, DEC-48)."""

from decimal import Decimal
from typing import Any

import pytest

from app.verification.gates import (
    GATE_NAMES,
    GateResult,
    OutputValidation,
    ValidationStatus,
    validate_output,
)
from app.verification.models import EvaluatorOutput
from app.verification.reasons import GateStatus, Reason, ReasonCode
from tests.support.builders import (
    A82,
    EVIDENCE_IDS,
    RUBRIC_VERSION,
    criterion_entry,
    output_dict,
    raw_output,
    sample_rubric,
    to_json,
)

RUBRIC = sample_rubric()


def _validate(data: dict[str, Any]) -> OutputValidation:
    return validate_output(to_json(data), RUBRIC, EVIDENCE_IDS)


def _codes(validation: OutputValidation) -> list[str]:
    return [str(reason) for reason in validation.reasons]


def _with_entry(index: int, **entry: Any) -> dict[str, Any]:
    data = output_dict(A82)
    criterion_id = data["criteria"][index]["criterion_id"]
    score = entry.pop("score", data["criteria"][index]["score"])
    data["criteria"][index] = criterion_entry(criterion_id, score, **entry)
    return data


def test_valid_output_passes_all_seven_gates() -> None:
    validation = validate_output(raw_output(A82), RUBRIC, EVIDENCE_IDS)
    assert validation.status is ValidationStatus.VALID
    assert validation.is_valid
    assert [g.gate for g in validation.gates] == [1, 2, 3, 4, 5, 6, 7]
    assert all(g.status is GateStatus.PASSED for g in validation.gates)
    assert validation.reasons == ()
    assert validation.rubric_version == RUBRIC_VERSION


def test_tc09_malformed_json_is_invalid_and_later_gates_not_evaluated() -> None:
    validation = validate_output('{"rubric_version": ', RUBRIC, EVIDENCE_IDS)
    assert validation.status is ValidationStatus.INVALID
    assert validation.output is None
    assert _codes(validation) == ["SCHEMA_INVALID"]
    assert validation.gates[0].details[0].startswith("invalid_json:")
    assert all(g.status is GateStatus.NOT_EVALUATED for g in validation.gates[1:])


def test_tc09_missing_criterion() -> None:
    scores = {k: v for k, v in A82.items() if k != "C6"}
    assert _codes(_validate(output_dict(scores))) == ["MISSING_CRITERIA:C6"]


def test_tc09_duplicate_criterion() -> None:
    data = output_dict(A82)
    data["criteria"].append(criterion_entry("C2", "0"))
    assert _codes(_validate(data)) == ["DUPLICATE_CRITERION:C2"]


def test_unknown_criterion() -> None:
    data = output_dict(A82)
    data["criteria"].append(criterion_entry("C9", "0"))
    assert _codes(_validate(data)) == ["UNKNOWN_CRITERIA:C9"]


@pytest.mark.parametrize("score", ["11", "-1", "10.001"])
def test_tc09_score_outside_zero_to_maximum(score: str) -> None:
    data = output_dict({**A82, "C5": score})
    assert _codes(_validate(data)) == ["SCORE_OUT_OF_RANGE:C5"]


def test_scores_at_zero_and_exact_maximum_are_in_range() -> None:
    assert _validate(output_dict({**A82, "C5": "0", "C6": "10"})).is_valid


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_score_fails_gates_4_and_7(token: str) -> None:
    data = output_dict(A82)
    data["criteria"][0]["score"] = Decimal(token)
    assert _codes(_validate(data)) == ["SCORE_NOT_FINITE:C1", "TOTAL_MISMATCH"]


def test_non_finite_reported_total_fails_gate_7() -> None:
    assert _codes(_validate(output_dict(A82, reported_total="NaN"))) == ["TOTAL_MISMATCH"]


def test_tc09_total_not_equal_to_sum() -> None:
    assert _codes(_validate(output_dict(A82, reported_total="83"))) == ["TOTAL_MISMATCH"]


@pytest.mark.parametrize(
    ("reported", "valid"), [("82.01", True), ("81.99", True), ("82.011", False)]
)
def test_total_tolerance_is_0_01(reported: str, valid: bool) -> None:
    assert _validate(output_dict(A82, reported_total=reported)).is_valid is valid


def test_total_that_cannot_be_summed_exactly_fails_closed() -> None:
    # In range and finite, but summing needs over 400 digits: refuse rather than round (DEC-48).
    data = output_dict({**A82, "C1": "1E-500"}, reported_total="70")
    assert _codes(_validate(data)) == ["TOTAL_MISMATCH"]


def test_long_but_exactly_comparable_total_is_judged_exactly() -> None:
    # 82.000...0001 (501 places) minus 82 is exactly 1E-501: within tolerance, no rounding.
    assert _validate(output_dict(A82, reported_total="82." + "0" * 500 + "1")).is_valid


def test_reported_total_that_cannot_be_compared_exactly_fails_closed() -> None:
    # The difference 0.00111...1 has 450 significant digits: refuse rather than round (DEC-48).
    assert _codes(_validate(output_dict(A82, reported_total="82.00" + "1" * 450))) == [
        "TOTAL_MISMATCH"
    ]


def test_tc10_rubric_version_mismatch() -> None:
    data = output_dict(A82, rubric_version="CAA-HACK-GEN@0.9")
    assert _codes(_validate(data)) == ["RUBRIC_VERSION_MISMATCH"]


def test_tc11_evidence_reference_not_in_package() -> None:
    assert _codes(_validate(_with_entry(0, refs=["F9:p1:s1"]))) == ["EVIDENCE_UNRESOLVED:C1"]


def test_every_reference_must_resolve_not_just_one() -> None:
    data = _with_entry(0, refs=["F1:p1:s1", "F9:invented"])
    assert _codes(_validate(data)) == ["EVIDENCE_UNRESOLVED:C1"]


@pytest.mark.parametrize("count", [0, 4])
def test_evidence_count_must_be_1_to_3(count: int) -> None:
    refs = ["F1:p1:s1", "F1:p2:s1", "F1:p3:s1", "F2:s1"][:count]
    assert _codes(_validate(_with_entry(0, refs=refs))) == ["EVIDENCE_COUNT:C1"]


def test_three_resolving_references_are_accepted() -> None:
    assert _validate(_with_entry(0, refs=["F1:p1:s1", "F1:p2:s1", "F2:s1"])).is_valid


def test_tc12_insufficient_evidence_with_reason_is_accepted() -> None:
    data = _with_entry(
        2, refs=[], insufficient_evidence=True, insufficient_evidence_reason="No demo was supplied."
    )
    validation = _validate(data)
    assert validation.is_valid
    assert validation.output is not None
    assert validation.output.criteria[2].insufficient_evidence


@pytest.mark.parametrize("reason", [None, "", "   ", "\u200b\u200d", ".", chr(0x3164)])
def test_insufficient_evidence_needs_a_real_reason(reason: str | None) -> None:
    data = _with_entry(2, refs=[], insufficient_evidence=True, insufficient_evidence_reason=reason)
    assert _codes(_validate(data)) == ["INSUFFICIENT_EVIDENCE_NO_REASON:C3"]


def test_insufficient_evidence_still_caps_references_at_3() -> None:
    data = _with_entry(
        2,
        refs=["F1:p1:s1", "F1:p2:s1", "F1:p3:s1", "F2:s1"],
        insufficient_evidence=True,
        insufficient_evidence_reason="Only partial evidence.",
    )
    assert _codes(_validate(data)) == ["EVIDENCE_COUNT:C3"]


def test_insufficient_evidence_references_must_still_resolve() -> None:
    data = _with_entry(
        2,
        refs=["F7:x"],
        insufficient_evidence=True,
        insufficient_evidence_reason="Only partial evidence.",
    )
    assert _codes(_validate(data)) == ["EVIDENCE_UNRESOLVED:C3"]


@pytest.mark.parametrize(
    "justification",
    [
        "",
        "   \n\t",
        "\u200b\u200d\ufeff",
        ".",
        "-- !?",
        chr(0x3164),
        chr(0x115F) + chr(0x1160) + chr(0xFFA0),
        chr(0x2800),
        chr(0x0301),
    ],
)
def test_blank_justification_fails_gate_6(justification: str) -> None:
    data = _with_entry(1, justification=justification)
    assert _codes(_validate(data)) == ["NO_JUSTIFICATION:C2"]


@pytest.mark.parametrize("justification", ["42", "Хорошо", "良い", "OK"])
def test_justification_in_any_script_counts_as_text(justification: str) -> None:
    assert _validate(_with_entry(1, justification=justification)).is_valid


def test_duplicate_evidence_references_are_invalid() -> None:
    data = _with_entry(0, refs=["F1:p1:s1", "F1:p1:s1"])
    assert _codes(_validate(data)) == ["EVIDENCE_COUNT:C1"]


def test_gates_do_not_short_circuit() -> None:
    scores = {k: v for k, v in {**A82, "C5": "11"}.items() if k != "C6"}
    data = output_dict(scores, rubric_version="other", reported_total="1")
    data["criteria"][0] = criterion_entry("C1", "12", refs=["nope"])
    data["criteria"][1] = criterion_entry("C2", "16", justification=" ")
    assert _codes(_validate(data)) == [
        "RUBRIC_VERSION_MISMATCH",
        "MISSING_CRITERIA:C6",
        "SCORE_OUT_OF_RANGE:C5",
        "EVIDENCE_UNRESOLVED:C1",
        "NO_JUSTIFICATION:C2",
        "TOTAL_MISMATCH",
    ]


def test_repeated_problem_is_reported_once_per_criterion() -> None:
    data = output_dict({**A82, "C2": "21"})
    data["criteria"].append(criterion_entry("C2", "21"))
    assert _codes(_validate(data)) == [
        "DUPLICATE_CRITERION:C2",
        "SCORE_OUT_OF_RANGE:C2",
        "TOTAL_MISMATCH",
    ]


def test_output_is_never_mutated() -> None:
    raw = raw_output({**A82, "C5": "11"})
    validation = validate_output(raw, RUBRIC, EVIDENCE_IDS)
    assert validation.raw == raw
    assert validation.output is not None
    assert validation.output.criteria[4].score == Decimal(11)


def _gate_result(number: int, status: GateStatus) -> GateResult:
    reasons = (Reason(ReasonCode.SCHEMA_INVALID),) if status is GateStatus.FAILED else ()
    return GateResult(gate=number, name=GATE_NAMES[number - 1], status=status, reasons=reasons)


def _gates(first: GateStatus, rest: GateStatus) -> tuple[GateResult, ...]:
    return (_gate_result(1, first), *(_gate_result(n, rest) for n in range(2, 8)))


def _parsed_output() -> EvaluatorOutput:
    output = validate_output(raw_output(A82), RUBRIC, EVIDENCE_IDS).output
    assert output is not None
    return output


def test_output_validation_requires_exactly_gates_1_to_7() -> None:
    with pytest.raises(ValueError, match="gates 1 to 7"):
        OutputValidation(raw="{}", rubric=RUBRIC, output=None, gates=())


def test_output_validation_records_the_rubric_it_used() -> None:
    validation = validate_output(raw_output(A82), RUBRIC, EVIDENCE_IDS)
    assert validation.rubric == RUBRIC
    assert validation.rubric_version == RUBRIC_VERSION


@pytest.mark.parametrize(
    ("first", "rest", "with_output", "message"),
    [
        (GateStatus.PASSED, GateStatus.PASSED, False, "schema gate passed"),
        (GateStatus.FAILED, GateStatus.NOT_EVALUATED, True, "schema gate passed"),
        (GateStatus.PASSED, GateStatus.NOT_EVALUATED, True, "NOT_EVALUATED"),
        (GateStatus.FAILED, GateStatus.PASSED, False, "NOT_EVALUATED"),
        (GateStatus.NOT_EVALUATED, GateStatus.PASSED, True, "always runs"),
    ],
)
def test_output_validation_rejects_inconsistent_gate_states(
    first: GateStatus, rest: GateStatus, with_output: bool, message: str
) -> None:
    output = _parsed_output() if with_output else None
    with pytest.raises(ValueError, match=message):
        OutputValidation(raw="{}", rubric=RUBRIC, output=output, gates=_gates(first, rest))


@pytest.mark.parametrize(
    ("gate", "name", "status", "reasons", "message"),
    [
        (1, "total", GateStatus.PASSED, (), "number and name"),
        (8, "schema", GateStatus.PASSED, (), "number and name"),
        (2, "rubric_version", GateStatus.PASSED, (Reason(ReasonCode.TOTAL_MISMATCH),), "FAILED"),
        (2, "rubric_version", GateStatus.FAILED, (), "FAILED"),
        (
            2,
            "rubric_version",
            GateStatus.NOT_EVALUATED,
            (Reason(ReasonCode.TOTAL_MISMATCH),),
            "FAILED",
        ),
    ],
)
def test_gate_result_rejects_inconsistent_states(
    gate: int, name: str, status: GateStatus, reasons: tuple[Reason, ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        GateResult(gate=gate, name=name, status=status, reasons=reasons)
