"""What the readers return: blocks of text with a location, or the reason a file is unreadable."""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from app.package.models import UnitKind

# About 300 pages. The package keeps far less, and nobody could judge more.
MAX_TEXT_CHARS: Final = 1_000_000


class Unreadable(StrEnum):
    """Why a file gave no evidence (FR-05, TC-05)."""

    ENCRYPTED = "ENCRYPTED"
    CORRUPT = "CORRUPT"
    NO_TEXT = "NO_TEXT"
    TOO_LARGE = "TOO_LARGE"
    TIMED_OUT = "TIMED_OUT"
    READER_FAILED = "READER_FAILED"  # the process that reads files ended without an answer
    MISSING = "MISSING"  # not in storage any more
    CHANGED = "CHANGED"  # not the file that was uploaded


class UnreadableFileError(Exception):
    def __init__(self, code: Unreadable) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True, slots=True)
class Block:
    """A piece of one file. ``anchor`` becomes part of the evidence ID: page 3 is ``p3``.

    The location never contains text from the file, because it is shown next to the evidence and
    is not searched for names.
    """

    anchor: str
    location: str
    kind: UnitKind
    text: str


@dataclass(frozen=True, slots=True)
class Extraction:
    """The text of one file. ``pages`` counts PDF pages or slides; other types have none.

    The evaluators read text only. If most pages are pictures, they have not seen the project, and
    a judge has to decide.
    """

    blocks: tuple[Block, ...]
    pages: int = 0
    pages_without_text: int = 0

    @property
    def mostly_images(self) -> bool:
        return self.pages_without_text * 2 > self.pages


def address(text: str, url: str) -> str:
    """The web address behind a link, unless the text already shows it."""
    if not url.startswith(("https://", "http://")) or not text.strip():
        return ""
    bare = re.escape(url.partition("://")[2].removeprefix("www.").rstrip("/"))
    is_shown = re.search(rf"(?i)(?<![\w-])(?<!\w\.)(?:www\.)?{bare}/?(?![\w/?#&=%-])", text)
    return "" if is_shown else f" ({url})"


def tidy(lines: list[str]) -> str:
    """Join paragraphs, dropping the empty ones. Indentation stays: in code it has a meaning."""
    return "\n".join(line.rstrip() for line in lines if line.strip())


def visible_and_hidden(
    anchor: str, location: str, kind: UnitKind, shown: list[str], hidden: list[str]
) -> list[Block]:
    """One block for the visible text and one for the hidden text, without empty blocks."""
    candidates = (
        Block(anchor, location, kind, tidy(shown)),
        Block(f"{anchor}x", f"{location}, hidden text", "hidden", tidy(hidden)),
    )
    return [block for block in candidates if block.text]
