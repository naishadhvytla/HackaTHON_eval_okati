"""The frozen evaluation package format (FR-06, BR-02).

Both evaluators receive the same package, byte for byte. The package contains no personal
identifiers and no submission ID (SEC-13): jobs refer to a package by its hash. It is built
in Phase 4; Phase 2 defines its format, so that prompts, hashing and tests can rely on it.
"""

from pathlib import Path
from typing import Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.verification.models import Rubric

_MODEL_CONFIG = ConfigDict(strict=True, frozen=True, extra="forbid")
_UNIT_ID_PATTERN: Final = r"^[A-Za-z0-9_.:-]{1,64}$"
_SOURCE_FILE_PATTERN: Final = r"^[A-Za-z0-9_-]{1,16}$"
_SINGLE_LINE_PATTERN: Final = (
    "^[^" + "".join(chr(code) for code in (0x0A, 0x0B, 0x0C, 0x0D, 0x85, 0x2028, 0x2029)) + "]+$"
)

UnitKind = Literal["text", "hidden", "comment", "header", "footer", "notes", "readme", "file_tree"]


class EvidenceUnit(BaseModel):
    """One citable piece of evidence, traceable to a source file and location (FR-06(b))."""

    model_config = _MODEL_CONFIG

    unit_id: str = Field(pattern=_UNIT_ID_PATTERN)
    source_file: str = Field(pattern=_SOURCE_FILE_PATTERN)
    # One line only: a line break could forge a pseudo unit header inside the evidence block.
    location: str = Field(min_length=1, max_length=200, pattern=_SINGLE_LINE_PATTERN)
    kind: UnitKind
    text: str


class TruncationRecord(BaseModel):
    """What was cut to keep the package within its size limit, if anything."""

    model_config = _MODEL_CONFIG

    truncated: bool
    original_chars: int = Field(ge=0)
    kept_chars: int = Field(ge=0)
    dropped_unit_ids: tuple[str, ...] = Field(default=(), strict=False)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.kept_chars > self.original_chars:
            msg = "truncation record keeps more characters than the original had"
            raise ValueError(msg)
        cut = self.kept_chars < self.original_chars or bool(self.dropped_unit_ids)
        if self.truncated != cut:
            msg = "truncation flag does not match the characters kept and units dropped"
            raise ValueError(msg)
        return self


class FrozenPackage(BaseModel):
    """Everything an evaluator may see, in a fixed order. Hash it with ``package_hash``."""

    model_config = _MODEL_CONFIG

    package_version: Literal["1"] = "1"
    problem_statement: str = Field(min_length=1)
    rubric: Rubric
    prompt_version: str = Field(min_length=1)
    units: tuple[EvidenceUnit, ...] = Field(strict=False)
    truncation: TruncationRecord
    prescan_flags: tuple[str, ...] = Field(default=(), strict=False)

    @model_validator(mode="after")
    def _check_units(self) -> Self:
        ids = [u.unit_id for u in self.units]
        if len(set(ids)) != len(ids):
            msg = "duplicate evidence unit id"
            raise ValueError(msg)
        if set(self.truncation.dropped_unit_ids) & set(ids):
            msg = "a dropped evidence unit is still in the package"
            raise ValueError(msg)
        return self

    @property
    def evidence_ids(self) -> frozenset[str]:
        return frozenset(u.unit_id for u in self.units)


def load_package(path: Path) -> FrozenPackage:
    """Load a package saved as JSON (fixtures and recorded demo data)."""
    return FrozenPackage.model_validate_json(path.read_bytes())
