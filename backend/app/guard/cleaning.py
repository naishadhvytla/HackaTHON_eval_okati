"""Cleaning evidence text before it is frozen into the package (FR-06, SEC-11 layer 3).

- Characters that do not show are removed and counted: zero-width and direction characters, control
  characters, variation selectors and the "tag" characters that can carry a whole hidden message.
- Letters in an unusual form (full-width, ligature, bold mathematical) become plain ones.
- Superscripts and fractions stay, because a 10 squared must not become 102.
- Line breaks and long runs of spaces are made uniform.

The same text always gives the same result, and cleaning twice changes nothing more.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import Final

_LINE_BREAKS: Final = re.compile("\r\n|[\r\x0b\x0c\x1c-\x1e\x85" + chr(0x2028) + chr(0x2029) + "]")
# Forms that only change how a letter looks. <super>, <sub>, <fraction> and <circle> are not here.
_PLAIN_FORMS: Final = frozenset(
    {
        "<wide>",
        "<narrow>",
        "<compat>",
        "<font>",
        "<noBreak>",
        "<initial>",
        "<medial>",
        "<final>",
        "<isolated>",
    }
)
_TAG_BLOCK: Final = range(0xE0000, 0xE0080)
_TAG_ASCII: Final = range(0xE0020, 0xE007F)
_VARIATION_SELECTORS: Final = (
    range(0x180B, 0x1810),
    range(0xFE00, 0xFE10),
    range(0xE0100, 0xE01F0),
)


@dataclass(frozen=True, slots=True)
class Cleaned:
    """``smuggled`` is text that was hidden in tag characters. It is scanned but never sent.

    ``hidden_characters`` is for information only. Emoji and Indian scripts use some of these
    characters properly, so the count alone is never a reason for review.
    """

    text: str
    hidden_characters: int
    smuggled: str


def _is_hidden(ch: str) -> bool:
    code = ord(ch)
    return unicodedata.category(ch)[0] == "C" or any(code in r for r in _VARIATION_SELECTORS)


def _plain(ch: str) -> str:
    form = unicodedata.decomposition(ch).split(" ", 1)[0]
    return unicodedata.normalize("NFKC", ch) if form in _PLAIN_FORMS else ch


def _tidy_spaces(text: str) -> str:
    lines = [re.sub(r"(?<=\S)[ \t]{3,}", " ", line).rstrip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def clean(text: str) -> Cleaned:
    kept: list[str] = []
    smuggled: list[str] = []
    hidden = 0
    for ch in unicodedata.normalize("NFC", _LINE_BREAKS.sub("\n", text)):
        if ch in "\n\t":
            kept.append(ch)
        elif ord(ch) in _TAG_BLOCK:
            hidden += 1
            if ord(ch) in _TAG_ASCII:
                smuggled.append(chr(ord(ch) - _TAG_BLOCK.start))
        elif unicodedata.category(ch) == "Co":  # symbol fonts in PDFs use these for bullets
            kept.append(" ")
        elif _is_hidden(ch):
            hidden += 1
        else:
            kept.append(_plain(ch))
    return Cleaned(
        text=_tidy_spaces(unicodedata.normalize("NFC", "".join(kept))),
        hidden_characters=hidden,
        smuggled="".join(smuggled),
    )
