"""Upload checks by extension and by content (FR-05(a), SEC-03, BD-07, DEC-34).

A file is accepted only if its extension is allowed and its content is really of that type. A file
that is the right type but cannot be read, for example because it has a password, is accepted here.
It is found unreadable during extraction and the submission becomes UNSUPPORTED (TC-05).

The original name is only cleaned for display. It is never used as a path.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Final

from app.intake.archive import ArchiveError, MacroError, OfficeArchive, UnsafeArchiveError
from app.intake.limits import MAX_FILE_BYTES, MAX_FILES

PDF_SIGNATURE: Final = b"%PDF-"
OLE_SIGNATURE: Final = bytes.fromhex("d0cf11e0a1b11ae1")
MAX_STEM_CHARS: Final = 100
_PROTECTED_STREAMS: Final = ("EncryptionInfo", "EncryptedPackage")
# One of these is in every old .doc, .xls or .ppt, and in anything with macros.
_OLD_STREAMS: Final = ("WordDocument", "Workbook", "PowerPoint Document", "_VBA_PROJECT")
_OFFICE: Final = "application/vnd.openxmlformats-officedocument."


class FileKind(StrEnum):
    PDF = "PDF"
    DOCX = "DOCX"
    PPTX = "PPTX"
    MARKDOWN = "MARKDOWN"


class Rejection(StrEnum):
    TYPE_NOT_ALLOWED = "TYPE_NOT_ALLOWED"
    CONTENT_MISMATCH = "CONTENT_MISMATCH"
    EMPTY_FILE = "EMPTY_FILE"
    TOO_LARGE = "TOO_LARGE"
    TOO_MANY_FILES = "TOO_MANY_FILES"
    UNSAFE_ARCHIVE = "UNSAFE_ARCHIVE"
    MACROS = "MACROS"


# Shown to the student. They never repeat the file's name or content.
_MESSAGES: Final = {
    Rejection.TYPE_NOT_ALLOWED: "Only PDF, DOCX, PPTX or Markdown files are accepted.",
    Rejection.CONTENT_MISMATCH: "The file's content does not match its extension.",
    Rejection.EMPTY_FILE: "The file is empty.",
    Rejection.TOO_LARGE: "A file can be at most 10 MB.",
    Rejection.TOO_MANY_FILES: f"A submission can have at most {MAX_FILES} files.",
    Rejection.UNSAFE_ARCHIVE: "The file contains unsafe entries.",
    Rejection.MACROS: "Files with macros are not accepted.",
}
_KINDS: Final = {
    ".pdf": FileKind.PDF,
    ".docx": FileKind.DOCX,
    ".pptx": FileKind.PPTX,
    ".md": FileKind.MARKDOWN,
    ".markdown": FileKind.MARKDOWN,
}
MAIN_PART_TYPES: Final = {
    FileKind.DOCX: f"{_OFFICE}wordprocessingml.document.main+xml",
    FileKind.PPTX: f"{_OFFICE}presentationml.presentation.main+xml",
}


class RejectedFileError(ValueError):
    def __init__(self, code: Rejection) -> None:
        super().__init__(_MESSAGES[code])
        self.code = code


@dataclass(frozen=True, slots=True)
class CheckedFile:
    kind: FileKind
    display_name: str
    size: int
    sha256: str


def check_file_count(*, already_stored: int) -> None:
    """Refuse one more file when the submission is full."""
    if already_stored >= MAX_FILES:
        raise RejectedFileError(Rejection.TOO_MANY_FILES)


def check_upload(name: str, data: bytes) -> CheckedFile:
    base = re.split(r"[\\/]", unicodedata.normalize("NFC", name))[-1]
    extension = PurePosixPath(base).suffix
    kind = _KINDS.get(extension.lower())
    if kind is None:
        raise RejectedFileError(Rejection.TYPE_NOT_ALLOWED)
    if not data:
        raise RejectedFileError(Rejection.EMPTY_FILE)
    if len(data) > MAX_FILE_BYTES:
        raise RejectedFileError(Rejection.TOO_LARGE)
    _check_content(kind, data)
    return CheckedFile(
        kind=kind,
        display_name=_safe_stem(base.removesuffix(extension)) + extension.lower(),
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )


def _safe_stem(stem: str) -> str:
    """Drop control, direction and path characters, so the name shows what it says."""
    visible = (ch for ch in stem if unicodedata.category(ch)[0] != "C" and ch not in '<>:"|?*')
    return "".join(visible)[:MAX_STEM_CHARS].strip(" .") or "file"


def is_password_protected_office(data: bytes) -> bool:
    """A protected DOCX or PPTX is an OLE container with two known streams and no old ones."""

    def has(stream: str) -> bool:
        return stream.encode("utf-16-le") in data

    return (
        data.startswith(OLE_SIGNATURE)
        and all(has(stream) for stream in _PROTECTED_STREAMS)
        and not any(has(stream) for stream in _OLD_STREAMS)
    )


def _check_content(kind: FileKind, data: bytes) -> None:
    if kind is FileKind.PDF:
        matches = data.startswith(PDF_SIGNATURE)
    elif kind is FileKind.MARKDOWN:
        matches = _is_utf8_text(data)
    else:
        matches = is_password_protected_office(data) or _is_office(kind, data)
    if not matches:
        raise RejectedFileError(Rejection.CONTENT_MISMATCH)


def _is_utf8_text(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return b"\x00" not in data


def _is_office(kind: FileKind, data: bytes) -> bool:
    try:
        archive = OfficeArchive(data)
        return archive.type_of(archive.main_part()) == MAIN_PART_TYPES[kind]
    except UnsafeArchiveError:
        raise RejectedFileError(Rejection.UNSAFE_ARCHIVE) from None
    except MacroError:
        raise RejectedFileError(Rejection.MACROS) from None
    except ArchiveError:
        return False
