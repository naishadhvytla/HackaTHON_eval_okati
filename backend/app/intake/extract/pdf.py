"""PDF: one block per page, plus its annotations.

Text in white, or too small to see, cannot be told apart from ordinary text here. It is read like
the rest, so the injection scan and the evaluators see it.
"""

import io
import logging
from typing import Final

from pypdf import PageObject, PdfReader
from pypdf.errors import (
    DependencyError,
    FileNotDecryptedError,
    LimitReachedError,
    WrongPasswordError,
)

from app.intake.extract.blocks import Block, Unreadable, UnreadableFileError, tidy

MAX_PAGES: Final = 300

# pypdf logs a line for every oddity in a damaged file, which could repeat its content.
logging.getLogger("pypdf").setLevel(logging.CRITICAL)


def _comments(page: PageObject) -> list[str]:
    found = []
    for reference in page.get("/Annots") or ():
        contents = reference.get_object().get("/Contents")
        if contents is not None:
            found.append(str(contents))
    return found


def _read(data: bytes) -> list[Block]:
    reader = PdfReader(io.BytesIO(data))
    # An empty password opens a file that is only protected against editing.
    if reader.is_encrypted and not reader.decrypt(""):
        raise UnreadableFileError(Unreadable.ENCRYPTED)
    if len(reader.pages) > MAX_PAGES:
        raise UnreadableFileError(Unreadable.TOO_LARGE)
    blocks = []
    for number, page in enumerate(reader.pages, start=1):
        text = tidy(page.extract_text().splitlines())
        comments = tidy(_comments(page))
        blocks.append(Block(f"p{number}", f"page {number}", "text", text))
        blocks.append(Block(f"p{number}c", f"page {number} comments", "comment", comments))
    return [block for block in blocks if block.text]


def read_pdf(data: bytes) -> list[Block]:
    try:
        return _read(data)
    except UnreadableFileError:
        raise
    except (DependencyError, FileNotDecryptedError, WrongPasswordError):
        raise UnreadableFileError(Unreadable.ENCRYPTED) from None
    except LimitReachedError:
        raise UnreadableFileError(Unreadable.TOO_LARGE) from None
