"""Removing identifiers from evidence before it is sent to a provider (FR-06(c), SEC-13, DEC-17).

Two kinds are replaced by a label such as ``[PERSON]``:
- what we know about the team: names, team name, college and GitHub account;
- what can be recognised by its form: email addresses, web addresses and phone numbers.

Remaining risk, documented in DEC-17: a name nobody told us about, or a nickname, can stay.

Everything is replaced in one pass, so a label is never searched again. Only counts are kept. The
values themselves are never returned, stored or shown in a ``repr``.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Final

from app.guard.cleaning import clean

MIN_NAME_LETTERS: Final = 3


def _combining_marks() -> str:
    """Accents and the vowel signs of Indian scripts, as ranges for a character class.

    Python does not count them as letters, so without this half of a Hindi name would stay.
    """
    codes = {c for c in range(0x0300, 0xFFFF) if unicodedata.category(chr(c)) in ("Mn", "Mc")}
    starts = sorted(c for c in codes if c - 1 not in codes)
    ends = sorted(c for c in codes if c + 1 not in codes)
    return "".join(f"{chr(a)}-{chr(b)}" for a, b in zip(starts, ends, strict=True))


_MARKS: Final = _combining_marks()
_WORD: Final = re.compile(rf"(?:[^\W_]|[{_MARKS}])+")
# Not preceded by a letter or digit, and not followed by a letter: ``asha_rao99`` still matches.
_START: Final = rf"(?<![^\W_])(?<![{_MARKS}])"
_END: Final = rf"(?![^\W\d_]|[{_MARKS}])"
_GAP: Final = r"[\W_]{0,3}"

# First names and surnames that are also ordinary words are matched only with a capital letter.
_WORD_NAMES: Final = """
abbey amber angel april art august autumn baker bill bishop brook brown carol chance chase
christian clay cliff cook crystal daisy dawn dean drew earl east faith fisher forest frank gene
glen grace grant gray green hall harmony hill hope hunter iris ivy jack jade jay jewel joy june
king lane lily long major mark marsh mason max may melody miles mill miller north page parker pat
pearl penny price prince ray read rich rob robin rose ruby sandy scout sky south stone summer
sunny taylor tile victor violet wade ward west white will wood young
"""
_ALSO_WORDS: Final = frozenset(_WORD_NAMES.split())

# Every repetition is bounded, so no text can make these slow.
_LOCAL: Final = r"(?<![\w.+-])[\w.+-]{1,64}"
_LABEL: Final = r"[\w-]{1,63}"
_DOT: Final = r" ?(?:[\[(]dot[\])]|\.) ?"
_EMAIL: Final = (
    rf"{_LOCAL}@{_LABEL}(?:\.{_LABEL}){{1,8}}"
    rf"|{_LOCAL} ?[\[(]at[\])] ?{_LABEL}(?:{_DOT}{_LABEL}){{1,8}}"  # name [at] host [dot] com
)
_URL: Final = (
    r"(?i:\b(?:https?://|www\.)[^\s<>\"'()\[\]]{1,2000}(?<![.,;:!?]))"
    r"|(?<![\w.@/-])(?:[A-Za-z0-9-]{1,63}\.){1,5}[A-Za-z]{2,10}/[^\s<>\"'()\[\]]{1,2000}(?<![.,;:!?])"
)
_PHONE: Final = (
    r"(?<![\w.+-])(?:"
    r"\+\d{1,3}[ -]?(?:\(\d{1,4}\)[ -]?)?\d{2,5}(?:[ -]?\d{2,5}){1,3}"  # +91 98765 43210
    r"|[6-9]\d{4}[ -]?\d{5}"  # an Indian mobile number
    r"|(?:\(\d{3}\) ?|\d{3}[ -])\d{3}-\d{4}"  # (212) 555-0199
    r")(?![\w-]|\.\d)"
)


@dataclass(frozen=True, slots=True, repr=False)
class Identity:
    """What we know about one team. It has no ``repr``, so it cannot end up in a log."""

    people: tuple[str, ...] = ()
    teams: tuple[str, ...] = ()
    colleges: tuple[str, ...] = ()
    accounts: tuple[str, ...] = ()


def _words(value: str) -> list[str]:
    """The words of an identifier, written the way they are in cleaned evidence."""
    return _WORD.findall(clean(value).text)


def _phrase(words: Iterable[str]) -> str:
    """The words in this order, with little or nothing between them, as in ``campus-queue``."""
    return f"(?i:{_START}{_GAP.join(re.escape(word) for word in words)}{_END})"


def _phrases(values: Iterable[str]) -> Iterator[str]:
    for value in values:
        words = _words(value)
        if len("".join(words)) >= MIN_NAME_LETTERS:
            yield _phrase(words)


def _people(names: Iterable[str]) -> Iterator[str]:
    """Full names in both orders first, then each part on its own."""
    parts = [_words(name) for name in names]
    for words in parts:
        if len(words) > 1:
            yield _phrase(words)
            yield _phrase(reversed(words))
    for word in sorted({w for words in parts for w in words if len(w) >= MIN_NAME_LETTERS}):
        if word.casefold() in _ALSO_WORDS:
            yield f"{_START}(?:{re.escape(word.title())}|{re.escape(word.upper())}){_END}"
        else:
            yield _phrase([word])


def _longest_first(patterns: Iterable[str]) -> list[str]:
    return sorted(set(patterns), key=lambda pattern: (-len(pattern), pattern))


@dataclass(frozen=True, slots=True)
class Redactor:
    identity: Identity
    _pattern: re.Pattern[str] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        known = self.identity
        groups = {
            "EMAIL": [_EMAIL],
            "URL": [_URL],
            "ACCOUNT": _longest_first(_phrases(known.accounts)),
            "TEAM": _longest_first(_phrases(known.teams)),
            "COLLEGE": _longest_first(_phrases(known.colleges)),
            "PERSON": _longest_first(_people(known.people)),
            "PHONE": [_PHONE],
        }
        combined = "|".join(
            f"(?P<{label}>{'|'.join(patterns)})" for label, patterns in groups.items() if patterns
        )
        object.__setattr__(self, "_pattern", re.compile(combined))

    def redact(self, text: str) -> tuple[str, dict[str, int]]:
        """Return the text without identifiers, and how many of each kind were replaced."""
        counts: Counter[str] = Counter()

        def replace(match: re.Match[str]) -> str:
            label = match.lastgroup or ""
            counts[label] += 1
            return f"[{label}]"

        return self._pattern.sub(replace, text), dict(counts)
