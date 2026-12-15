"""Reading the text of an uploaded file, with locations (FR-05, FR-06(b)).

``extract`` either returns at least one block with text or raises ``UnreadableFileError``. Any
unexpected error counts as a damaged file, so it can never pass silently as "no problems". Use
``app.intake.sandbox.extract_safely`` for real uploads: it runs this in a process it can stop.
"""

from app.intake.archive import ArchiveError, PartTooLargeError
from app.intake.extract.blocks import (
    MAX_TEXT_CHARS,
    Block,
    Extraction,
    Unreadable,
    UnreadableFileError,
)
from app.intake.extract.docx import read_docx
from app.intake.extract.markdown import read_markdown
from app.intake.extract.pdf import read_pdf
from app.intake.extract.pptx import read_pptx
from app.intake.validate import FileKind, is_password_protected_office
from app.verification.gates import has_text

__all__ = ["Block", "Extraction", "Unreadable", "UnreadableFileError", "extract"]


def _read(kind: FileKind, data: bytes) -> Extraction:
    if kind is FileKind.PDF:
        return read_pdf(data)
    if kind is FileKind.MARKDOWN:
        return Extraction(tuple(read_markdown(data.decode("utf-8-sig"))))
    if is_password_protected_office(data):
        raise UnreadableFileError(Unreadable.ENCRYPTED)
    return Extraction(tuple(read_docx(data))) if kind is FileKind.DOCX else read_pptx(data)


def extract(kind: FileKind, data: bytes) -> Extraction:
    try:
        extraction = _read(kind, data)
    except UnreadableFileError:
        raise
    except PartTooLargeError:
        raise UnreadableFileError(Unreadable.TOO_LARGE) from None
    except ArchiveError:
        raise UnreadableFileError(Unreadable.CORRUPT) from None
    except Exception:  # noqa: BLE001 - fail closed: a reader that fails has not read the file
        raise UnreadableFileError(Unreadable.CORRUPT) from None
    if sum(len(block.text) for block in extraction.blocks) > MAX_TEXT_CHARS:
        raise UnreadableFileError(Unreadable.TOO_LARGE)
    if not any(has_text(block.text) for block in extraction.blocks):
        raise UnreadableFileError(Unreadable.NO_TEXT)
    return extraction
