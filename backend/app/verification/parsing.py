"""Gate 1: strict parsing of raw evaluator text into an ``EvaluatorOutput`` (FR-09).

The raw text is never changed.

- Numbers are read straight from the text into ``Decimal``. Pydantic's JSON mode is avoided
  because it routes decimals through float.
- An answer far longer than any real one is refused unread (DEC-64).
- Duplicate keys are rejected rather than letting the last one win, which would be a silent
  correction (DEC-45).
- Error text holds only locations and error types. Input values are never echoed, and a JSON key
  the model chose is shown only if it is a short plain token, so model text cannot reach the
  audit record through an error message.
"""

import json
import re
from dataclasses import dataclass
from decimal import Decimal, DecimalException
from typing import Any, Final

from pydantic import ValidationError

from app.verification.models import EvaluatorOutput

# A complete answer is about 20,000 characters. The limit bounds what one answer can store.
MAX_OUTPUT_CHARS: Final = 100_000
_SAFE_KEY: Final = re.compile(r"[A-Za-z0-9_]{1,40}")
_UNSAFE_KEY: Final = "<key>"


@dataclass(frozen=True, slots=True)
class ParseResult:
    """Either a parsed output (no errors) or no output with at least one error."""

    output: EvaluatorOutput | None
    errors: tuple[str, ...]

    def __post_init__(self) -> None:
        if (self.output is None) == (not self.errors):
            msg = "a parse result holds exactly one of an output or errors"
            raise ValueError(msg)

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


def _safe_part(part: int | str) -> str:
    if isinstance(part, int):
        return str(part)
    return part if _SAFE_KEY.fullmatch(part) else _UNSAFE_KEY


def _location(loc: tuple[int | str, ...]) -> str:
    return ".".join(_safe_part(part) for part in loc) if loc else "<root>"


def _load(raw: str) -> tuple[object, str | None]:
    """Return the JSON value, or an error. Numbers become ``Decimal`` straight from the text."""
    if len(raw) > MAX_OUTPUT_CHARS:
        return None, "output_too_large"
    try:
        data = json.loads(
            raw,
            parse_float=Decimal,
            parse_int=Decimal,
            parse_constant=Decimal,
            object_pairs_hook=_object_without_duplicates,
        )
    except _DuplicateKeyError as exc:
        return None, f"duplicate_key:{_safe_part(exc.key)}"
    except json.JSONDecodeError as exc:
        return None, f"invalid_json:line {exc.lineno} column {exc.colno}"
    except RecursionError:
        return None, "invalid_json:too_deeply_nested"
    except DecimalException:
        # Decimal() refuses some numbers outright, such as exponents beyond its limits.
        return None, "invalid_json:number_out_of_range"
    return data, None


def parse_evaluator_output(raw: str) -> ParseResult:
    """Parse and validate raw text. It never raises for any input string."""
    data, error = _load(raw)
    if error is not None:
        return ParseResult(None, (error,))
    try:
        output = EvaluatorOutput.model_validate(data)
    except ValidationError as exc:
        errors = tuple(
            f"{_location(err['loc'])}:{err['type']}"
            for err in exc.errors(include_url=False, include_input=False, include_context=False)
        )
        return ParseResult(None, errors)
    return ParseResult(output, ())
