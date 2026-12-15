"""Reading the text of an uploaded file, with locations (FR-05, FR-06(b)).

``extract`` either returns at least one block with text or raises ``UnreadableFileError``. Any
unexpected error counts as a damaged file, so it can never pass silently as "no problems". Use
``app.intake.sandbox.extract_safely`` for real uploads: it runs this in a process it can stop.
"""

from app.intake.archive import ArchiveError
from app.intake.extract.blocks import (
    MAX_TEXT_CHARS,
    Block,
    Unreadable,
    UnreadableFileError,
)
from app.intake.extract.docx import read_docx
from app.intake.extract.markdown import read_markdown
from app.intake.extract.pdf import read_pdf
from app.intake.extract.pptx import read_pptx
from app.intake.validate import FileKind, is_password_protected_office
from app.verification.gates import has_text

__all__ = ["Block", "Unreadable", "UnreadableFileError", "extract"]


def _read(kind: FileKind, data: bytes) -> list[Block]:
    if kind is FileKind.PDF:
        return read_pdf(data)
    if kind is FileKind.MARKDOWN:
        return read_markdown(data.decode("utf-8-sig"))
    if is_password_protected_office(data):
        raise UnreadableFileError(Unreadable.ENCRYPTED)
    return read_docx(data) if kind is FileKind.DOCX else read_pptx(data)


def extract(kind: FileKind, data: bytes) -> tuple[Block, ...]:
    try:
        blocks = _read(kind, data)
    except UnreadableFileError:
        raise
    except ArchiveError:
        raise UnreadableFileError(Unreadable.CORRUPT) from None
    except Exception:  # noqa: BLE001 - fail closed: a reader that fails has not read the file
        raise UnreadableFileError(Unreadable.CORRUPT) from None
    if sum(len(block.text) for block in blocks) > MAX_TEXT_CHARS:
        raise UnreadableFileError(Unreadable.TOO_LARGE)
    if not any(has_text(block.text) for block in blocks):
        raise UnreadableFileError(Unreadable.NO_TEXT)
    return tuple(blocks)
