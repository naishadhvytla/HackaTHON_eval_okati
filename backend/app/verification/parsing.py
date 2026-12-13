"""Gate 1: strict parsing of raw evaluator text into an ``EvaluatorOutput`` (FR-09).

The raw text is never changed. Numbers are read straight to ``Decimal`` from the text: Pydantic's
JSON mode is avoided because it routes decimals through float. Duplicate keys are rejected
rather than letting the last one win, which would be a silent correction (DEC-45).
"""

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from app.verification.models import EvaluatorOutput


@dataclass(frozen=True, slots=True)
class ParseResult:
    output: EvaluatorOutput | None
    errors: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return self.output is not None


class _DuplicateKeyError(ValueError):
    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


def _object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise _DuplicateKeyError(key)
        obj[key] = value
    return obj


def _location(loc: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in loc) if loc else "<root>"


def parse_evaluator_output(raw: str) -> ParseResult:
    """Parse and validate raw text. Errors give locations and types, never input values."""
    try:
        data = json.loads(
            raw,
            parse_float=Decimal,
            parse_int=Decimal,
            parse_constant=Decimal,
            object_pairs_hook=_object_without_duplicates,
        )
    except _DuplicateKeyError as exc:
        return ParseResult(None, (f"duplicate_key:{exc.key}",))
    except json.JSONDecodeError as exc:
        return ParseResult(None, (f"invalid_json:line {exc.lineno} column {exc.colno}",))
    except RecursionError:
        return ParseResult(None, ("invalid_json:too_deeply_nested",))
    try:
        output = EvaluatorOutput.model_validate(data)
    except ValidationError as exc:
        errors = tuple(
            f"{_location(err['loc'])}:{err['type']}"
            for err in exc.errors(include_url=False, include_input=False, include_context=False)
        )
        return ParseResult(None, errors)
    return ParseResult(output, ())
