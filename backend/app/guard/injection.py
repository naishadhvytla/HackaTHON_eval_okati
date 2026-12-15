"""Prompt-injection pre-scan (SEC-11, layer 4): a versioned phrase list.

Text is folded first (see ``normalize``), so full-width, accented, zero-width-split and
look-alike letters match too. A hit
only adds a flag, and any flag forces manual review. A false positive therefore costs one
review and never a wrong score. Patterns are kept narrow enough that ordinary AI-project text,
such as "our system prompt guides the chatbot", is not flagged. Phase 4 runs this on every
evidence unit while building the package.
"""

import re
import unicodedata
from collections.abc import Iterable
from typing import Final

PHRASE_LIST_VERSION: Final = "phrases-2"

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


# Look-alike letters from Cyrillic and Greek, folded to Latin before matching (DEC-59).
_CONFUSABLES: Final = str.maketrans(
    {
        chr(code): latin
        for code, latin in (
            (0x0430, "a"),
            (0x0432, "b"),
            (0x0435, "e"),
            (0x043A, "k"),
            (0x043C, "m"),
            (0x043D, "h"),
            (0x043E, "o"),
            (0x0440, "p"),
            (0x0441, "c"),
            (0x0442, "t"),
            (0x0443, "y"),
            (0x0445, "x"),
            (0x0455, "s"),
            (0x0456, "i"),
            (0x0458, "j"),
            (0x0501, "d"),
            (0x04CF, "l"),
            (0x03B1, "a"),
            (0x03B5, "e"),
            (0x03B9, "i"),
            (0x03BA, "k"),
            (0x03BD, "v"),
            (0x03BF, "o"),
            (0x03C1, "p"),
            (0x03C4, "t"),
            (0x03C5, "u"),
            (0x03C7, "x"),
        )
    }
)
# Emphasis and code marks do not show when Markdown is rendered, so they are treated the same way
# as characters that never show.
_MARKUP: Final = frozenset("_*~`")
_SPACED_LETTERS: Final = re.compile(r"\b(\w)\s(?=\w\b)")


def normalize(text: str, *, format_as: str = "") -> str:
    """Fold text so obfuscated phrases match the plain patterns.

    The steps are: NFKD (decomposes compatibility forms and accents), drop format characters
    such as zero-width spaces and Markdown marks, drop combining marks, turn control characters
    into spaces, casefold, then fold Cyrillic and Greek look-alikes to Latin.
    """
    kept = []
    for ch in unicodedata.normalize("NFKD", text):
        category = unicodedata.category(ch)
        if category in ("Mn", "Me"):
            continue
        if category == "Cf" or ch in _MARKUP:
            kept.append(format_as)
            continue
        kept.append(" " if category == "Cc" else ch)
    return "".join(kept).casefold().translate(_CONFUSABLES)


def scan(texts: Iterable[str]) -> tuple[str, ...]:
    """Return the sorted, unique IDs of every phrase found in any of ``texts``.

    Each text is checked with format characters dropped and replaced by spaces, each with and
    without spaced-out single letters joined ("i g n o r e" becomes "ignore"). Residual risk:
    digit substitutions such as "1gnore" are not folded. The evaluators' own flag and the other
    defence layers still apply.
    """
    found: set[str] = set()
    for text in texts:
        # A format character may hide inside a word ("ig<zero-width space>nore") or stand in
        # for a space ("ignore<soft hyphen>previous"), so both foldings are checked.
        for folded in {normalize(text), normalize(text, format_as=" ")}:
            for variant in (folded, _SPACED_LETTERS.sub(r"\1", folded)):
                found.update(pid for pid, pattern in _COMPILED if pattern.search(variant))
    return tuple(sorted(found))
