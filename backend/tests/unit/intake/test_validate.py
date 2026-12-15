"""Upload checks: type, real content, size, count and safe archives (FR-05, SEC-03, TC-04)."""

import hashlib
import stat
import zipfile

import pytest

from app.intake.archive import MAX_CONTROL_BYTES, MAX_ENTRIES, MAX_UNPACKED_BYTES
from app.intake.limits import MAX_FILE_BYTES, MAX_FILES
from app.intake.validate import (
    FileKind,
    RejectedFileError,
    Rejection,
    check_file_count,
    check_upload,
)
from tests.support.files import (
    CONTENT_TYPES,
    DOCX_MAIN,
    OLE_SIGNATURE,
    PPTX_MAIN,
    ROOT_RELS,
    content_types,
    docx_bytes,
    docx_with_raw_name,
    minimal_docx,
    pdf_bytes,
    pptx_bytes,
    root_relationship,
    with_parts,
    zip_bytes,
)

PROTECTED = OLE_SIGNATURE + b"\x00".join(
    name.encode("utf-16-le") for name in ("EncryptionInfo", "EncryptedPackage")
)


def rejection(name: str, data: bytes) -> Rejection:
    with pytest.raises(RejectedFileError) as caught:
        check_upload(name, data)
    return caught.value.code


@pytest.mark.parametrize(
    ("name", "data", "kind"),
    [
        ("report.pdf", pdf_bytes(["Hello"]), FileKind.PDF),
        ("report.docx", docx_bytes(), FileKind.DOCX),
        ("deck.pptx", pptx_bytes(), FileKind.PPTX),
        ("README.md", "# Title\n\nकतार प्रबंधन".encode(), FileKind.MARKDOWN),
        ("notes.markdown", b"\xef\xbb\xbf# With a byte order mark", FileKind.MARKDOWN),
        ("REPORT.PDF", pdf_bytes(["Hello"]), FileKind.PDF),
    ],
)
def test_an_allowed_file_is_accepted_with_its_hash(name: str, data: bytes, kind: FileKind) -> None:
    checked = check_upload(name, data)
    assert checked.kind is kind
    assert checked.size == len(data)
    assert checked.sha256 == hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("report.pdf", b"MZ\x90\x00" + b"\x00" * 200),  # an executable
        ("report.pdf", b"  %PDF-1.7"),  # the signature must come first
        ("report.docx", b"MZ\x90\x00"),
        ("report.docx", pdf_bytes(["Hello"])),
        ("report.docx", pptx_bytes()),
        ("deck.pptx", docx_bytes()),
        ("report.docx", zip_bytes({"anything.txt": "not an Office file"})),
        ("report.docx", zip_bytes({CONTENT_TYPES: content_types("application/xml")})),
        ("report.docx", zip_bytes({CONTENT_TYPES: "<Types"})),
        ("report.docx", OLE_SIGNATURE + b"an old .doc file"),
        ("report.docx", docx_bytes()[:-40]),  # cut short: nothing inside can be verified
        ("README.md", b"text with \x00 inside"),
        ("README.md", "UTF-16 text".encode("utf-16")),
        ("README.md", b"\xff\xfe\xfa"),
    ],
)
def test_tc04_content_that_does_not_match_the_extension_is_rejected(name: str, data: bytes) -> None:
    assert rejection(name, data) is Rejection.CONTENT_MISMATCH


@pytest.mark.parametrize(
    "name",
    ["run.exe", "report.pdf.exe", "page.html", "macro.docm", "old.doc", "archive.zip", "pdf"],
)
def test_other_types_are_rejected_by_extension(name: str) -> None:
    assert rejection(name, pdf_bytes(["Hello"])) is Rejection.TYPE_NOT_ALLOWED


# ---------------------------------------------------------------- archives
def test_the_minimal_package_used_below_is_itself_accepted() -> None:
    assert check_upload("a.docx", minimal_docx()).kind is FileKind.DOCX


@pytest.mark.parametrize(
    "name",
    [
        "../evil.xml",
        "word/../../evil.xml",
        "/etc/passwd",
        "C:/evil.xml",
        "word\\..\\evil.xml",
        "word/evil\x00.xml",
        "WORD/DOCUMENT.XML",  # the same part twice: two readers could see different content
    ],
)
def test_tc04_an_archive_with_an_unsafe_entry_is_rejected(name: str) -> None:
    assert rejection("a.docx", docx_with_raw_name(name)) is Rejection.UNSAFE_ARCHIVE


def test_a_link_inside_an_archive_is_rejected() -> None:
    link = zipfile.ZipInfo("word/link")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    assert rejection("a.docx", minimal_docx((link, b"/etc/passwd"))) is Rejection.UNSAFE_ARCHIVE


def test_an_encrypted_zip_entry_is_rejected() -> None:
    data = bytearray(minimal_docx())
    data[data.rindex(b"PK\x01\x02") + 8] |= 0x1  # the flag in the central directory
    assert rejection("a.docx", bytes(data)) is Rejection.UNSAFE_ARCHIVE


def test_an_archive_with_too_many_entries_is_rejected() -> None:
    extra = [(f"word/{n}.xml", b"") for n in range(MAX_ENTRIES - 3)]
    assert check_upload("a.docx", minimal_docx(*extra)).kind is FileKind.DOCX
    one_more = minimal_docx(*extra, ("word/x.xml", b""))
    assert rejection("a.docx", one_more) is Rejection.UNSAFE_ARCHIVE


def test_an_archive_that_unpacks_to_too_much_is_rejected() -> None:
    bomb = minimal_docx(("word/media/zeros.bin", b"\x00" * (MAX_UNPACKED_BYTES + 1)))
    assert len(bomb) < MAX_FILE_BYTES
    assert rejection("a.docx", bomb) is Rejection.UNSAFE_ARCHIVE


@pytest.mark.parametrize(
    "content_type",
    [
        "application/vnd.ms-office.vbaProject",
        "application/vnd.ms-word.document.macroEnabled.main+xml",
    ],
)
def test_macros_are_rejected(content_type: str) -> None:
    extra = f'<Override PartName="/word/vba.bin" ContentType="{content_type}"/>'
    data = minimal_docx(types=content_types(DOCX_MAIN, extra=extra))
    assert rejection("a.docx", data) is Rejection.MACROS


@pytest.mark.parametrize("name", ["word/vbaProject.bin", "word/activeX/activeX1.bin"])
def test_macros_are_rejected_even_if_they_are_not_declared(name: str) -> None:
    assert rejection("a.docx", minimal_docx((name, b"x"))) is Rejection.MACROS


def test_the_control_parts_are_small_before_anything_parses_them() -> None:
    # This check runs outside the sandbox. 8 KB of ZIP can hold 8 MB of tags, and a parser turns
    # that into hundreds of megabytes of memory.
    types = content_types(DOCX_MAIN, extra="<a/>" * (MAX_CONTROL_BYTES // 4))
    assert rejection("a.docx", minimal_docx(types=types)) is Rejection.UNSAFE_ARCHIVE


def test_a_main_part_that_nothing_opens_does_not_make_a_word_file() -> None:
    data = with_parts(minimal_docx(), {ROOT_RELS: root_relationship("word/other.xml")})
    assert rejection("a.docx", data) is Rejection.CONTENT_MISMATCH


def test_content_types_cannot_attack_the_xml_parser() -> None:
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]><Types>&b;</Types>'
    assert rejection("a.docx", zip_bytes({CONTENT_TYPES: bomb})) is Rejection.CONTENT_MISMATCH


@pytest.mark.parametrize("name", ["report.docx", "deck.pptx"])
def test_a_password_protected_office_file_is_accepted_for_now(name: str) -> None:
    # TC-05: it is found unreadable later and the submission becomes UNSUPPORTED.
    checked = check_upload(name, PROTECTED)
    assert checked.kind is FileKind(name.rsplit(".", 1)[1].upper())


@pytest.mark.parametrize("stream", ["WordDocument", "PowerPoint Document", "_VBA_PROJECT"])
def test_an_old_office_file_cannot_pass_as_a_protected_one(stream: str) -> None:
    # Old formats can carry macros. They always contain one of these streams, protected ones never.
    data = PROTECTED + stream.encode("utf-16-le")
    assert rejection("report.docx", data) is Rejection.CONTENT_MISMATCH


def test_the_main_part_is_recognised_wherever_it_is() -> None:
    data = zip_bytes(
        {
            CONTENT_TYPES: content_types(PPTX_MAIN, part="/custom/place.xml"),
            ROOT_RELS: root_relationship("custom/place.xml"),
            "custom/place.xml": "<presentation/>",
        }
    )
    assert check_upload("deck.pptx", data).kind is FileKind.PPTX


# ---------------------------------------------------------------- size and count
def test_size_limits_are_exact() -> None:
    assert check_upload("a.md", b"a" * MAX_FILE_BYTES).size == MAX_FILE_BYTES
    assert rejection("a.md", b"a" * (MAX_FILE_BYTES + 1)) is Rejection.TOO_LARGE
    assert rejection("a.md", b"") is Rejection.EMPTY_FILE


def test_at_most_five_files() -> None:
    assert MAX_FILES == 5
    check_file_count(already_stored=4)
    with pytest.raises(RejectedFileError) as caught:
        check_file_count(already_stored=5)
    assert caught.value.code is Rejection.TOO_MANY_FILES


# ---------------------------------------------------------------- display names
@pytest.mark.parametrize(
    ("name", "display"),
    [
        ("My Report.pdf", "My Report.pdf"),
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\Users\\x\\report.pdf", "report.pdf"),
        ('a<b>:"c|?*.pdf', "abc.pdf"),
        (f"report{chr(0x202E)}fdp.pdf", "reportfdp.pdf"),  # right-to-left: hides an extension
        ("line\r\nbreak.pdf", "linebreak.pdf"),
        ("  . .pdf", "file.pdf"),
        ("रिपोर्ट.pdf", "रिपोर्ट.pdf"),
        ("x" * 300 + ".pdf", "x" * 100 + ".pdf"),
        ("REPORT.PDF", "REPORT.pdf"),
    ],
)
def test_the_display_name_is_safe_to_show_and_store(name: str, display: str) -> None:
    assert check_upload(name, pdf_bytes(["Hello"])).display_name == display


def test_a_rejection_explains_itself_without_repeating_the_file() -> None:
    with pytest.raises(RejectedFileError) as caught:
        check_upload("<script>.exe", b"secret content")
    message = str(caught.value)
    assert "PDF, DOCX, PPTX or Markdown" in message
    assert "script" not in message
    assert "secret" not in message
