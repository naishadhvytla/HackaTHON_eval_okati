"""PDF: one block per page with its filled-in form fields, plus its comments.

Text in white, or too small to see, cannot be told apart from ordinary text here. It is read like
the rest, so the injection scan and the evaluators see it.
"""

import io
import logging
from typing import Final, cast

from pypdf import PageObject, PdfReader
from pypdf.errors import (
    DependencyError,
    FileNotDecryptedError,
    LimitReachedError,
    WrongPasswordError,
)

from app.intake.extract.blocks import (
    Block,
    Extraction,
    Unreadable,
    UnreadableFileError,
    tidy,
)

MAX_PAGES: Final = 300

# pypdf logs a line for every oddity in a damaged file, which could repeat its content.
logging.getLogger("pypdf").setLevel(logging.CRITICAL)


def _annotations(page: PageObject) -> tuple[list[str], list[str]]:
    """The values of form fields, and the text of comments."""
    values: list[str] = []
    comments: list[str] = []
    for reference in page.annotations or ():
        annotation = reference.get_object()
        is_field = annotation.get("/Subtype") == "/Widget"
        text = annotation.get("/V" if is_field else "/Contents")
        if text is not None:
            (values if is_field else comments).append(str(text))
    return values, comments


def _has_pictures(page: PageObject) -> bool:
    resources = page.get("/Resources")
    if resources is None:
        return False
    return bool(cast("dict[str, object]", resources.get_object()).get("/XObject"))


def _read(data: bytes) -> Extraction:
    reader = PdfReader(io.BytesIO(data))
    # An empty password opens a file that is only protected against editing.
    if reader.is_encrypted and not reader.decrypt(""):
        raise UnreadableFileError(Unreadable.ENCRYPTED)
    if len(reader.pages) > MAX_PAGES:
        raise UnreadableFileError(Unreadable.TOO_LARGE)
    blocks = []
    only_pictures = 0
    for number, page in enumerate(reader.pages, start=1):
        values, comments = _annotations(page)
        text = tidy([*page.extract_text().splitlines(), *values])
        if not text and _has_pictures(page):
            only_pictures += 1
        blocks.append(Block(f"p{number}", f"page {number}", "text", text))
        blocks.append(Block(f"p{number}c", f"page {number} comments", "comment", tidy(comments)))
    written = tuple(block for block in blocks if block.text)
    return Extraction(written, len(reader.pages), only_pictures)


def read_pdf(data: bytes) -> Extraction:
    try:
        return _read(data)
    except UnreadableFileError:
        raise
    except (DependencyError, FileNotDecryptedError, WrongPasswordError):
        raise UnreadableFileError(Unreadable.ENCRYPTED) from None
    except LimitReachedError:
        raise UnreadableFileError(Unreadable.TOO_LARGE) from None
