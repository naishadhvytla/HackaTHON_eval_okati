"""Removing identifiers from evidence before it is sent to a provider (FR-06(c), SEC-13, DEC-17).

Two kinds are replaced by a label such as ``[PERSON]``:
- what we know about the team: names, team name, college and GitHub account;
- what can be recognised by its form: email addresses, phone numbers and links to profiles.

Other links stay, so that references can be judged (``links``).

Remaining risk, documented in DEC-17: a name nobody told us about, a nickname, a name of one or two
letters, or one that the team disguised on purpose can stay.

Everything is replaced in one pass, so a label is never searched again. Only counts are kept. The
values themselves are never returned, stored or shown in a ``repr``.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Final
from urllib.parse import quote

from app.guard.cleaning import clean
from app.guard.links import KEY, decoded, leads_to_a_person, read_link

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

# Names that are also ordinary or technical words are matched alone only when written as a name:
# ``Ram`` but not ``RAM`` or ``ram``. The full name is always matched.
_WORD_NAMES: Final = """
abbey amber angel april art august autumn baker bill bishop brook brown carol chance chase
christian clay cliff cook crystal daisy dawn dean drew earl east faith fisher forest frank gene
glen grace grant gray green hall harmony hill hope hunter iris ivy jack jade jay jewel joy june
king lane lily long major mark marsh mason max may melody miles mill miller north page parker pat
pearl penny price prince ray read rich rob robin rose ruby sandy scout sky south stone summer
sunny taylor tile victor violet wade ward west white will wood young
ada ajax alpha ash basil bash beta berry blaze bond bush cash chip code cole cross dale dash day
dev diamond dot echo eve fern field fox gem ginger grid guy hash heath jasper jenkins jet kit
lance link lotus love minor moon noble nova olive opal pi piper pip poppy power ram ridge river
rocky rod rust sage scala sharp shell silver sol star sterling storm swift teal tiger token vale
vector wolf
"""
_ALSO_WORDS: Final = frozenset(_WORD_NAMES.split())
_SHORT_LETTERS: Final = 4
_SMALL: Final = frozenset({"and", "at", "for", "in", "of", "the"})
_ACADEMIC: Final = re.compile(r"edu|(?:ac|edu|res)\.[a-z]{2}")
# Short forms that mean something else in a project.
_TECHNICAL_NAMES: Final = """
AES API APK APP AWS CDN CLI CNN CPU CSS CSV DNS GAN GCP GIT GPS GPU GUI HTML IDE IOT JSON JWT LLM
LSTM MCP MIT MVC NFC NLP OCR ORM PDF PWA RAG RAM RFID RNN ROM SDK SMS SQL SSH SVM TLS URL USB VPN
XML YAML
"""
_TECHNICAL: Final = frozenset(_TECHNICAL_NAMES.split())

# Every repetition is bounded, so no text can make these slow.
_LOCAL: Final = r"(?<![\w.+-])[\w.+-]{1,64}"
_LABEL: Final = r"[\w-]{1,63}"
_DOT: Final = r" ?(?:[\[(]dot[\])]|\.) ?"
_ENDING: Final = r"[^\W\d_]{2,24}(?![\w-])"  # letters only, so ``numpy@1.26.0`` is not an address
_EMAIL: Final = (
    rf"{_LOCAL}@(?:{_LABEL}\.){{1,8}}{_ENDING}"
    rf"|{_LOCAL} ?[\[(]at[\])] ?(?:{_LABEL}{_DOT}){{1,8}}{_ENDING}"  # name [at] host [dot] com
)
_PATH: Final = r"[^\s<>\"'()\[\]]{1,2000}(?<![.,;:!?])"
# Without http:// only common endings count: ``Node.js/Express`` and ``main.py/run`` are not links.
_SITES: Final = "com|org|net|edu|gov|io|dev|app|ac|in|co|me|uk|us|ai|tech|xyz|site|online|live|link"
_URL: Final = (
    rf"(?i:\b(?:https?://|www\.){_PATH}"
    rf"|(?<![\w.@/-])(?:[a-z0-9-]{{1,63}}\.){{1,5}}(?:{_SITES})/{_PATH})"
)
_PHONE: Final = (
    r"(?<![\w.+-])(?:"
    r"\+\d{1,3}[ -]?(?:\(\d{1,4}\)[ -]?)?\d{2,5}(?:[ -]?\d{2,5}){1,3}"  # +91 98765 43210
    r"|(?!\d+0000(?!\d))0?[6-9]\d{4}[ -]?\d{5}"  # an Indian mobile number, not 7500000000
    r"|(?:\(0\d{2,4}\)[ -]?|0\d{2,4}-)\d{3,4}[ -]?\d{3,4}"  # (022) 2345 6789
    r"|(?:\(\d{3}\) ?|\d{3}[ -])\d{3}-\d{4}"  # (212) 555-0199
    r")(?![\w-]|\.\d)"
)


@dataclass(frozen=True, slots=True, repr=False)
class Identity:
    """What we know about one team. It has no ``repr``, so it cannot end up in a log.

    ``sites`` are the web sites of their college (``links.college_sites``).
    """

    people: tuple[str, ...] = ()
    teams: tuple[str, ...] = ()
    colleges: tuple[str, ...] = ()
    accounts: tuple[str, ...] = ()
    sites: tuple[str, ...] = ()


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
            yield f"{_START}{re.escape(word.title())}{_END}"
        else:
            yield _phrase([word])


def _short_forms(colleges: Iterable[str], sites: Iterable[str]) -> Iterator[str]:
    """``HIT`` for Hilltop Institute of Technology, and ``hilltop`` from its site hilltop.edu.

    Only in capitals if it is short: a VIT student may well write about a ViT model.
    """
    for college in colleges:
        initials = "".join(word[0] for word in _words(college) if word.casefold() not in _SMALL)
        yield from _in_capitals(initials)
    for site in sites:
        name, _, ending = site.partition(".")
        if not _ACADEMIC.fullmatch(ending):
            continue  # a member's employer, whose name can be an ordinary word in a project
        if len(name) > _SHORT_LETTERS:
            yield from _phrases([name])
        else:
            yield from _in_capitals(name)


def _in_capitals(short: str) -> Iterator[str]:
    capitals = short.upper()
    if len(capitals) >= MIN_NAME_LETTERS and capitals not in _TECHNICAL:
        yield f"{_START}{re.escape(capitals)}{_END}"


def _sites(sites: Iterable[str]) -> Iterator[str]:
    for site in sites:
        yield rf"(?i:(?<![\w.@-])(?:[\w-]{{1,63}}\.){{0,4}}{re.escape(site)}(?![\w-]|\.\w))"


def _longest_first(patterns: Iterable[str]) -> list[str]:
    return sorted(set(patterns), key=lambda pattern: (-len(pattern), pattern))


def _combine(groups: Mapping[str, list[str]]) -> re.Pattern[str]:
    return re.compile(
        "|".join(
            f"(?P<{label}>{'|'.join(patterns)})" for label, patterns in groups.items() if patterns
        )
    )


def _encoded(url: str) -> str:
    """Only what would end the link, or could not be seen, is written as ``%20`` again."""
    return "".join(ch if ch.isprintable() and ch not in ' "<>%' else quote(ch) for ch in url)


@dataclass(frozen=True, slots=True)
class Redactor:
    identity: Identity
    _pattern: re.Pattern[str] = field(init=False, repr=False)
    _inside_links: re.Pattern[str] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        known = self.identity
        groups = {
            "EMAIL": [_EMAIL],
            "URL": [_URL],
            "ACCOUNT": _longest_first(_phrases(known.accounts)),
            "TEAM": _longest_first(_phrases(known.teams)),
            # The short forms come last: they are part of the longer ones.
            "COLLEGE": [
                *_longest_first([*_phrases(known.colleges), *_sites(known.sites)]),
                *_longest_first(_short_forms(known.colleges, known.sites)),
            ],
            "PERSON": _longest_first(_people(known.people)),
            "PHONE": [_PHONE],
        }
        inside = {label: groups[label] for label in groups if label != "URL"} | {"KEY": [KEY]}
        object.__setattr__(self, "_pattern", _combine(groups))
        object.__setattr__(self, "_inside_links", _combine(inside))

    def redact(self, text: str) -> tuple[str, dict[str, int]]:
        """Return the text without identifiers, and how many of each kind were replaced."""
        counts: Counter[str] = Counter()

        def replace(match: re.Match[str]) -> str:
            label = match.lastgroup or ""
            return link(match[0]) if label == "URL" else removed(label)

        def removed(label: str) -> str:
            counts[label] += 1
            return f"[{label}]"

        def link(url: str) -> str:
            found = read_link(url)
            if found is None:
                return removed("URL")
            # A name can be written as asha%20rao, or in encoded full-width letters.
            plain = clean(decoded(found.text)).text
            if leads_to_a_person(plain):
                return removed("PROFILE")
            if found.is_on(self.identity.sites):
                return removed("COLLEGE")
            without = self._inside_links.sub(lambda m: removed(m.lastgroup or ""), plain)
            return found.text if without == plain else _encoded(without)

        return self._pattern.sub(replace, text), dict(counts)
