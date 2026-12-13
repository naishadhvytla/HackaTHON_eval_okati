"""Reason codes render as CODE or CODE:subject for the audit record and the judge screen."""

from app.verification.reasons import Reason, ReasonCode


def test_reason_without_subject_renders_the_code() -> None:
    assert str(Reason(ReasonCode.TOTAL_MISMATCH)) == "TOTAL_MISMATCH"


def test_reason_with_subject_renders_code_colon_subject() -> None:
    assert str(Reason(ReasonCode.MISSING_CRITERIA, "C6")) == "MISSING_CRITERIA:C6"


def test_reason_codes_equal_their_names() -> None:
    assert all(code.value == code.name for code in ReasonCode)
