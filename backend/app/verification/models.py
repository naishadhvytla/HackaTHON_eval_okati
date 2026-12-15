"""Rubric and evaluator-output models (FR-03, FR-08).

All models are strict, frozen and forbid extra fields. Collections are declared
``strict=False`` only so that JSON lists are accepted as tuples. Their items stay strict: a
score must be a ``Decimal`` instance, never a float, bool or string (DEC-33).
"""

from decimal import Decimal, DecimalException
from typing import Annotated, Final, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.verification.numeric import exact_sum

RUBRIC_TOTAL: Final = Decimal(100)

_MODEL_CONFIG = ConfigDict(strict=True, frozen=True, extra="forbid")
_CRITERION_ID_PATTERN: Final = r"^[A-Za-z0-9_-]{1,32}$"


class Band(BaseModel):
    """A band description (anchor) used to place a score."""

    model_config = _MODEL_CONFIG

    label: str = Field(min_length=1)
    description: str = Field(min_length=1)


class Criterion(BaseModel):
    """One rubric criterion: an ID, a name, its maximum marks and band descriptions."""

    model_config = _MODEL_CONFIG

    criterion_id: str = Field(pattern=_CRITERION_ID_PATTERN)
    name: str = Field(min_length=1)
    description: str = ""
    max_marks: Decimal = Field(gt=0)
    bands: tuple[Band, ...] = Field(default=(), strict=False)


class Rubric(BaseModel):
    """An approved rubric version. Its criteria total exactly 100 marks (BR-01, BD-03)."""

    model_config = _MODEL_CONFIG

    rubric_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    criteria: tuple[Criterion, ...] = Field(min_length=1, strict=False)

    @model_validator(mode="after")
    def _check_criteria(self) -> Self:
        ids = [c.criterion_id for c in self.criteria]
        if len(set(ids)) != len(ids):
            msg = "duplicate criterion id"
            raise ValueError(msg)
        names = [c.name.strip().casefold() for c in self.criteria]
        if len(set(names)) != len(names):
            msg = "duplicate criterion name"
            raise ValueError(msg)
        try:
            total = exact_sum(c.max_marks for c in self.criteria)
        except DecimalException as exc:
            msg = "criterion maximum marks cannot be summed exactly"
            raise ValueError(msg) from exc
        if total != RUBRIC_TOTAL:
            msg = f"criterion maximum marks total {total}, not exactly 100"
            raise ValueError(msg)
        return self

    @property
    def criteria_by_id(self) -> dict[str, Criterion]:
        return {c.criterion_id: c for c in self.criteria}


def _storable(value: str) -> str:
    """Refuse NUL and half a surrogate pair: legal in JSON, but no UTF-8 database can hold them.

    Such an output fails gate 1, rather than failing later, when the result is saved (DEC-64).
    """
    if "\x00" in value:
        msg = "text contains NUL"
        raise ValueError(msg)
    value.encode("utf-8")  # raises UnicodeEncodeError, which is a ValueError
    return value


type ModelText = Annotated[str, AfterValidator(_storable)]


class CriterionAssessment(BaseModel):
    """One evaluator's assessment of one criterion (FR-08)."""

    model_config = _MODEL_CONFIG

    # A short token: unknown IDs become reason subjects on the audit record (UNKNOWN_CRITERIA:<id>).
    criterion_id: str = Field(pattern=_CRITERION_ID_PATTERN)
    # NaN and Infinity are let through on purpose, so that gate 4 can report them (DEC-46).
    score: Decimal = Field(allow_inf_nan=True)
    evidence_refs: tuple[ModelText, ...] = Field(strict=False)
    insufficient_evidence: bool
    insufficient_evidence_reason: ModelText | None
    justification: ModelText
    feedback: ModelText


class EvaluatorOutput(BaseModel):
    """The full JSON an evaluator returns (FR-08). Every key is required; some allow null."""

    model_config = _MODEL_CONFIG

    rubric_version: ModelText
    criteria: tuple[CriterionAssessment, ...] = Field(strict=False)
    overall_feedback: ModelText
    strengths: tuple[ModelText, ...] = Field(strict=False)
    improvements: tuple[ModelText, ...] = Field(strict=False)
    reported_total: Decimal = Field(allow_inf_nan=True)
    suspected_injection: bool
    injection_reason: ModelText | None
