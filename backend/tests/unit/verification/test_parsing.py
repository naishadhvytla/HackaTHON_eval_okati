"""Gate 1: strict parsing of raw evaluator JSON (FR-08, FR-09, DEC-33, DEC-45, DEC-46)."""

from decimal import Decimal

import pytest

from app.verification.parsing import MAX_OUTPUT_CHARS, ParseResult, parse_evaluator_output
from tests.support.builders import A82, output_dict, raw_output, to_json


def test_valid_output_parses_with_exact_decimals() -> None:
    result = parse_evaluator_output(raw_output(A82))
    assert result.ok
    assert result.errors == ()
    assert result.output is not None
    assert [a.score for a in result.output.criteria] == [Decimal(s) for s in A82.values()]
    assert result.output.reported_total == Decimal(82)


def test_decimal_digits_are_kept_exactly() -> None:
    # Pydantic's own JSON mode would turn this into 0.3 (a silent correction).
    raw = raw_output({**A82, "C1": "0.30000000000000001"})
    result = parse_evaluator_output(raw)
    assert result.output is not None
    assert result.output.criteria[0].score == Decimal("0.30000000000000001")


def test_integer_scores_become_decimal() -> None:
    result = parse_evaluator_output(raw_output(A82))
    assert result.output is not None
    assert all(type(a.score) is Decimal for a in result.output.criteria)


def test_tc09_malformed_json_is_schema_invalid() -> None:
    result = parse_evaluator_output('{"rubric_version": "CAA-HACK-GEN@1.0", ')
    assert not result.ok
    assert result.output is None
    assert result.errors[0].startswith("invalid_json:")


def test_deeply_nested_json_is_schema_invalid_not_a_crash() -> None:
    result = parse_evaluator_output("[" * 100_000)
    assert not result.ok
    assert result.errors == ("invalid_json:too_deeply_nested",)


def test_duplicate_keys_are_rejected_not_last_wins() -> None:
    raw = raw_output(A82).replace('"score": 12,', '"score": 1, "score": 12,', 1)
    assert '"score": 1, "score": 12' in raw
    result = parse_evaluator_output(raw)
    assert not result.ok
    assert result.errors == ("duplicate_key:score",)


@pytest.mark.parametrize(
    ("bad_score", "expected"),
    [(True, "criteria.0.score:is_instance_of"), ("12", "criteria.0.score:is_instance_of")],
)
def test_boolean_or_string_score_is_rejected(bad_score: object, expected: str) -> None:
    data = output_dict(A82)
    data["criteria"][0]["score"] = bad_score
    result = parse_evaluator_output(to_json(data))
    assert not result.ok
    assert expected in result.errors


def test_extra_field_is_rejected() -> None:
    data = output_dict(A82)
    data["confidence"] = Decimal("0.9")
    result = parse_evaluator_output(to_json(data))
    assert result.errors == ("confidence:extra_forbidden",)


def test_missing_field_is_rejected() -> None:
    data = output_dict(A82)
    del data["reported_total"]
    result = parse_evaluator_output(to_json(data))
    assert result.errors == ("reported_total:missing",)


def test_top_level_array_is_rejected() -> None:
    result = parse_evaluator_output("[1, 2, 3]")
    assert result.errors == ("<root>:model_type",)


@pytest.mark.parametrize("number", ["1e99999999999999999999", "1e-99999999999999999999"])
def test_number_beyond_decimal_limits_is_schema_invalid_not_a_crash(number: str) -> None:
    # Decimal() itself refuses exponents this large; that must become INVALID, never an exception.
    raw = raw_output(A82).replace('"score": 12,', f'"score": {number},', 1)
    result = parse_evaluator_output(raw)
    assert not result.ok
    assert result.errors == ("invalid_json:number_out_of_range",)


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_nan_and_infinity_tokens_parse_so_gate_4_can_report_them(token: str) -> None:
    raw = raw_output(A82).replace('"score": 12,', f'"score": {token},', 1)
    result = parse_evaluator_output(raw)
    assert result.output is not None
    assert not result.output.criteria[0].score.is_finite()


@pytest.mark.parametrize("bad_id", ["C1; DROP TABLE", "", "x" * 33])
def test_assessment_criterion_id_must_be_a_short_token(bad_id: str) -> None:
    # Criterion IDs become reason subjects (UNKNOWN_CRITERIA:<id>) on the audit record.
    data = output_dict(A82)
    data["criteria"][0]["criterion_id"] = bad_id
    result = parse_evaluator_output(to_json(data))
    assert result.errors == ("criteria.0.criterion_id:string_pattern_mismatch",)


@pytest.mark.parametrize("bad_key", ["evil\nkey", "x" * 41, "spaced key", "ключ"])
def test_untrusted_json_keys_are_never_echoed(bad_key: str) -> None:
    # Keys are model text: newlines, huge or odd keys must not reach the audit record.
    data = output_dict(A82)
    data[bad_key] = Decimal(1)
    assert parse_evaluator_output(to_json(data)).errors == ("<key>:extra_forbidden",)
    duplicated = to_json(output_dict(A82)).replace("{", "{" + f"{to_json(bad_key)}: 1, " * 2, 1)
    assert parse_evaluator_output(duplicated).errors == ("duplicate_key:<key>",)


def test_parse_result_holds_either_an_output_or_errors() -> None:
    output = parse_evaluator_output(raw_output(A82)).output
    assert output is not None
    with pytest.raises(ValueError, match="exactly one"):
        ParseResult(None, ())
    with pytest.raises(ValueError, match="exactly one"):
        ParseResult(output, ("x:y",))


def test_errors_never_echo_the_input() -> None:
    data = output_dict(A82)
    data["criteria"][0]["score"] = "SECRET-LOOKING-VALUE-123"
    result = parse_evaluator_output(to_json(data))
    assert not result.ok
    assert all("SECRET" not in error for error in result.errors)


@pytest.mark.parametrize("escape", ["\\u0000", "\\ud800"])
@pytest.mark.parametrize("field", ["justification", "feedback", "overall_feedback"])
def test_text_that_cannot_be_stored_fails_the_schema_gate(field: str, escape: str) -> None:
    # NUL and half a surrogate pair are legal JSON escapes, but no UTF-8 database can hold them.
    raw = raw_output(A82)
    broken = raw.replace(f'"{field}": "', f'"{field}": "{escape}', 1)
    assert broken != raw
    result = parse_evaluator_output(broken)
    assert not result.ok
    assert [e.rsplit(":", 1)[1] for e in result.errors] == ["value_error"]


def test_a_complete_surrogate_pair_is_ordinary_text() -> None:
    raw = raw_output(A82).replace('"feedback": "', '"feedback": "\\ud83d\\ude00', 1)
    assert parse_evaluator_output(raw).ok


def test_an_oversized_output_fails_the_schema_gate_without_being_parsed() -> None:
    raw = raw_output(A82)
    padded = raw + " " * (MAX_OUTPUT_CHARS - len(raw))
    assert parse_evaluator_output(padded).ok
    assert parse_evaluator_output(padded + " ").errors == ("output_too_large",)
