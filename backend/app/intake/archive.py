"""Opening DOCX and PPTX files, which are ZIP archives, without trusting them (SEC-03, SEC-12).

Nothing is ever unpacked to disk. Parts are read into memory one at a time, after the whole archive
has passed these checks:
- no path traversal, absolute paths, drive letters, links or encrypted entries;
- no two entries with the same name, so every program sees the same content;
- limits on the number of entries and on the unpacked size, against ZIP bombs;
- small control parts, because they are parsed during the upload check, outside the sandbox;
- no macros.

XML is parsed with ``defusedxml``, with DTDs and entities switched off.
"""

import io
import posixpath
import stat
import zipfile
import zlib
from typing import Final
from xml.etree.ElementTree import Element, ParseError

from defusedxml.ElementTree import fromstring

ZIP_SIGNATURE: Final = b"PK\x03\x04"
MAX_ENTRIES: Final = 2_000
MAX_UNPACKED_BYTES: Final = 100 * 1024 * 1024
MAX_CONTROL_BYTES: Final = 1024 * 1024
MAX_PART_BYTES: Final = 25 * 1024 * 1024
_CONTENT_TYPES: Final = "[Content_Types].xml"
_MACRO_MARKS: Final = ("macroenabled", "vbaproject")
_MACRO_NAMES: Final = ("vbaproject", "/activex/")
_READ_ERRORS: Final = (
    zipfile.BadZipFile,
    NotImplementedError,
    RuntimeError,
    EOFError,
    OSError,
    ValueError,
    zlib.error,
)


class ArchiveError(ValueError):
    """The bytes are not a readable Office archive."""


class UnsafeArchiveError(ArchiveError):
    """The archive could harm whatever opens it."""


class MacroError(ArchiveError):
    """The file contains macros."""


class PartTooLargeError(ArchiveError):
    """A part would take too much memory to parse."""


def relationship_id(element: Element) -> str:
    """The ``r:id`` attribute. A plain ``id`` is something else."""
    return next((value for key, value in element.attrib.items() if key.endswith("}id")), "")


def local_name(element: Element) -> str:
    """The tag without its namespace. Strict and transitional files use different namespaces."""
    return element.tag.rsplit("}", 1)[-1]


def _is_oversized_control_part(info: zipfile.ZipInfo) -> bool:
    control = info.filename == _CONTENT_TYPES or info.filename.endswith(".rels")
    return control and info.file_size > MAX_CONTROL_BYTES


def _is_unsafe(info: zipfile.ZipInfo) -> bool:
    name = info.orig_filename  # ``filename`` has already been tidied by zipfile
    return (
        not name
        or name.startswith("/")
        or any(ch in name for ch in ("\\", ":", "\x00"))
        or ".." in name.split("/")
        or stat.S_ISLNK(info.external_attr >> 16)
        or bool(info.flag_bits & 0x1)
    )


class OfficeArchive:
    """A checked archive. Creating one raises ``ArchiveError`` if any check fails."""

    def __init__(self, data: bytes) -> None:
        if not data.startswith(ZIP_SIGNATURE):
            msg = "not a ZIP archive"
            raise ArchiveError(msg)
        try:
            self._zip = zipfile.ZipFile(io.BytesIO(data))
        except _READ_ERRORS as exc:
            msg = "the archive cannot be opened"
            raise ArchiveError(msg) from exc
        self._check_entries()
        self._types: dict[str, str] = {}
        self._default_types: dict[str, str] = {}
        self._read_content_types()

    def _check_entries(self) -> None:
        entries = self._zip.infolist()
        names = {entry.orig_filename.casefold() for entry in entries}
        if (
            len(entries) > MAX_ENTRIES
            or len(names) != len(entries)
            or sum(entry.file_size for entry in entries) > MAX_UNPACKED_BYTES
            or any(_is_unsafe(entry) or _is_oversized_control_part(entry) for entry in entries)
        ):
            msg = "the archive has unsafe names, links, encryption, or too much content"
            raise UnsafeArchiveError(msg)
        if any(mark in name for name in names for mark in _MACRO_NAMES):
            msg = "the file contains macros"
            raise MacroError(msg)

    def _read_content_types(self) -> None:
        for element in self.xml(_CONTENT_TYPES):
            content_type = element.get("ContentType", "")
            if any(mark in content_type.casefold() for mark in _MACRO_MARKS):
                msg = "the file contains macros"
                raise MacroError(msg)
            if local_name(element) == "Override":
                self._types[element.get("PartName", "").lstrip("/")] = content_type
            else:
                self._default_types[element.get("Extension", "").casefold()] = content_type

    def read(self, part: str) -> bytes:
        # zipfile never returns more than the size declared in the directory, and the declared
        # sizes have been checked, so a lying entry cannot expand without limit.
        try:
            return self._zip.read(part)
        except (KeyError, *_READ_ERRORS) as exc:
            msg = "a part of the file is missing or damaged"
            raise ArchiveError(msg) from exc

    def xml(self, part: str) -> Element:
        if any(e.filename == part and e.file_size > MAX_PART_BYTES for e in self._zip.infolist()):
            msg = "a part of the file is too large"
            raise PartTooLargeError(msg)
        try:
            root: Element = fromstring(self.read(part), forbid_dtd=True)
        except (ParseError, ValueError, LookupError) as exc:
            msg = "a part of the file is not valid XML"
            raise ArchiveError(msg) from exc
        return root

    def type_of(self, part: str) -> str:
        extension = posixpath.splitext(part)[1].lstrip(".").casefold()
        return self._types.get(part) or self._default_types.get(extension, "")

    def main_part(self) -> str:
        """The part a program opens first. Anything not reachable from it is never shown."""
        for _, relation, target in self.relationships(""):
            if relation.endswith("/officeDocument"):
                return target
        msg = "the file has no main part"
        raise ArchiveError(msg)

    def relationships(self, part: str) -> list[tuple[str, str, str]]:
        """``(id, type, target part)`` for each part this one points to."""
        folder = posixpath.dirname(part)
        found = []
        for item in self._relationships(part):
            if item.get("TargetMode") != "External":
                target = posixpath.normpath(posixpath.join("/", folder, item.get("Target", "")))
                found.append((item.get("Id", ""), item.get("Type", ""), target.lstrip("/")))
        return found

    def links(self, part: str) -> dict[str, str]:
        """The web address behind each link of this part. Nothing is ever fetched from it."""
        return {
            item.get("Id", ""): item.get("Target", "")
            for item in self._relationships(part)
            if item.get("TargetMode") == "External" and item.get("Type", "").endswith("/hyperlink")
        }

    def _relationships(self, part: str) -> list[Element]:
        folder, name = posixpath.split(part)
        listing = posixpath.join(folder, "_rels", f"{name}.rels")
        return list(self.xml(listing)) if listing in self._zip.namelist() else []
