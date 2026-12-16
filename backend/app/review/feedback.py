"""What a team may read of an evaluator's feedback (FR-16, DEC-25).

The text is plain. Evidence IDs mean nothing to a team, so they are removed, together with
characters that do not show. Nothing is added: missing feedback stays missing.
"""

import re
from collections.abc import Sequence
from typing import Final

from app.guard.cleaning import clean

# Such as F1:p2:1 or README:s1:2. ``app.package.builder`` makes them.
_EVIDENCE_ID: Final = re.compile(r"\b(?:F\d+|FORM|README|TREE)(?::[\w-]+(?:\.[\w-]+)*)+")
_EMPTY_BRACKETS: Final = re.compile(r"[(\[]\s*(?:[,;]\s*)*[)\]]")
_SPACES: Final = re.compile(r"[ \t]{2,}")
_BEFORE_A_MARK: Final = re.compile(r"[ \t]+([,.;:!?)\]])")


def for_team(text: str) -> str | None:
    """The cleaned text, or None if nothing is left."""
    plain = _EVIDENCE_ID.sub("", clean(text).text)
    plain = _EMPTY_BRACKETS.sub("", plain)
    plain = _BEFORE_A_MARK.sub(r"\1", _SPACES.sub(" ", plain))
    return plain.strip() or None


def all_for_team(texts: Sequence[str]) -> list[str]:
    return [plain for text in texts if (plain := for_team(text)) is not None]
