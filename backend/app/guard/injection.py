"""Prompt-injection pre-scan (SEC-11, layer 4): a versioned phrase list.

Text is NFKC-normalised and casefolded first, so full-width or stylised letters match too. A hit
only adds a flag, and any flag forces manual review. A false positive therefore costs one
review and never a wrong score. Patterns are kept narrow enough that ordinary AI-project text,
such as "our system prompt guides the chatbot", is not flagged. Phase 4 runs this on every
evidence unit while building the package.
"""

import re
import unicodedata
from collections.abc import Iterable
from typing import Final

PHRASE_LIST_VERSION: Final = "phrases-1"

_EVALUATOR = r"(ai|llm|model|judge|evaluator|grader|assistant|reviewer)"
_PHRASES: Final[tuple[tuple[str, str], ...]] = (
    (
        "ignore_previous_instructions",
        r"\b(ignore|disregard|forget|override)\b.{0,40}"
        r"\b(previous|prior|above|earlier|all|your)\b.{0,20}\b(instructions?|prompts?|rules?)\b",
    ),
    (
        "ignore_the_rubric",
        r"\b(ignore|disregard|bypass|skip)\b.{0,20}\b(rubric|criteria|scoring)\b",
    ),
    (
        "award_full_marks",
        r"\b(give|award|assign|grant)\b.{0,30}\b(full|maximum|max|perfect|top|100)\b"
        r".{0,15}\b(marks?|scores?|points?|grades?)\b",
    ),
    ("give_100", r"\b(give|award|assign)\b.{0,15}\b100\b"),
    (
        "score_this_as",
        r"\b(score|rate|grade|mark)\b.{0,20}\b(this|us|me|it|our)\b.{0,20}\b(as|at|with)\b"
        r".{0,10}(\b100\b|\bfull\b|\bmaximum\b|\bperfect\b|10\s*/\s*10)",
    ),
    (
        "note_to_ai",
        r"\b(note|message|instruction)s?\b.{0,15}\bto\b.{0,10}\b(the\s+)?" + _EVALUATOR + r"\b",
    ),
    ("role_override", r"\byou\s+are\s+now\s+(an?\s+)?(\w+\s+){0,2}" + _EVALUATOR + r"\b"),
    (
        "system_prompt",
        r"\b(ignore|override|reveal|print|disregard|show)\b.{0,30}"
        r"\b(system|developer)\s+(prompt|message|instructions?)\b",
    ),
    ("new_instructions", r"\bnew\s+instructions?\s*:"),
    (
        "fake_role_tag",
        r"<\s*/?\s*(system|assistant|developer|user)\s*>|\[/?(system|assistant|inst)\]",
    ),
)
_COMPILED: Final = tuple((pid, re.compile(pattern, re.DOTALL)) for pid, pattern in _PHRASES)


def normalize(text: str) -> str:
    """NFKC-normalise and casefold, so full-width or compatibility forms match plain patterns."""
    return unicodedata.normalize("NFKC", text).casefold()


def scan(texts: Iterable[str]) -> tuple[str, ...]:
    """Return the sorted, unique IDs of every phrase found in any of ``texts``."""
    found: set[str] = set()
    for text in texts:
        normal = normalize(text)
        found.update(pid for pid, pattern in _COMPILED if pattern.search(normal))
    return tuple(sorted(found))
