"""Builds small PDF, Word, PowerPoint and ZIP files for the intake tests, all synthetic."""

import io
import zipfile
from collections.abc import Callable, Mapping, Sequence

import docx
import pptx
from docx.document import Document
from pptx.presentation import Presentation

DOCX_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
PPTX_MAIN = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
OLE_SIGNATURE = bytes.fromhex("d0cf11e0a1b11ae1")
CONTENT_TYPES = "[Content_Types].xml"
ROOT_RELS = "_rels/.rels"

type Entry = tuple[str | zipfile.ZipInfo, bytes]


def docx_bytes(build: Callable[[Document], object] | None = None) -> bytes:
    """A real Word file, written by python-docx."""
    document = docx.Document()
    if build is None:
        document.add_paragraph("Campus Queue shortens cafeteria lines.")
    else:
        build(document)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def pptx_bytes(build: Callable[[Presentation], object] | None = None) -> bytes:
    """A real PowerPoint file, written by python-pptx."""
    deck = pptx.Presentation()
    if build is None:
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = "Campus Queue"
    else:
        build(deck)
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def pdf_bytes(
    pages: Sequence[str],
    *,
    page_extra: str = "",
    resources: str = "",
    objects: Sequence[str] = (),
) -> bytes:
    """A minimal PDF with one line of text per page.

    ``page_extra`` is added to every page dictionary. ``objects`` are appended after the pages, so
    the first one has the number ``4 + 2 * len(pages)``.
    """
    bodies = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    bodies.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_numbers = []
    for text in pages:
        escaped = text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET" if text else ""
        bodies.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        contents = len(bodies)
        bodies.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> {resources} >> "
            f"/Contents {contents} 0 R {page_extra} >>"
        )
        page_numbers.append(len(bodies))
    kids = " ".join(f"{n} 0 R" for n in page_numbers)
    bodies[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_numbers)} >>"
    bodies.extend(objects)

    out = io.BytesIO()
    out.write(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(bodies, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1"))
    start = out.tell()
    out.write(f"xref\n0 {len(bodies) + 1}\n0000000000 65535 f \n".encode())
    out.writelines(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out.write(f"trailer\n<< /Size {len(bodies) + 1} /Root 1 0 R >>\n".encode())
    out.write(f"startxref\n{start}\n%%EOF\n".encode())
    return out.getvalue()


def content_types(main_type: str, part: str = "/word/document.xml", extra: str = "") -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="{part}" ContentType="{main_type}"/>{extra}</Types>'
    )


def root_relationship(part: str = "word/document.xml") -> str:
    """``_rels/.rels``: which part a program opens first."""
    relation = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
    return (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{relation}" Target="{part}"/></Relationships>'
    )


def zip_bytes(entries: Mapping[str, str | bytes] | Sequence[Entry]) -> bytes:
    pairs = entries.items() if isinstance(entries, Mapping) else entries
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in pairs:
            archive.writestr(name, data)
    return buffer.getvalue()


def minimal_docx(*extra: Entry, types: str | None = None) -> bytes:
    """The smallest package that passes as Word, plus extra entries."""
    return zip_bytes(
        [
            (CONTENT_TYPES, (types or content_types(DOCX_MAIN)).encode()),
            (ROOT_RELS, root_relationship().encode()),
            ("word/document.xml", b"<document/>"),
            *extra,
        ]
    )


def docx_with_raw_name(name: str) -> bytes:
    """zipfile tidies hostile names when writing, so write a stand-in and put the bytes back."""
    stand_in = name.replace("\\", "~").replace("\x00", "~")
    return minimal_docx((stand_in, b"x")).replace(stand_in.encode(), name.encode())


def with_parts(original: bytes, changes: Mapping[str, str | bytes | None]) -> bytes:
    """Copy an Office file, replacing or adding parts. None removes a part."""
    with zipfile.ZipFile(io.BytesIO(original)) as archive:
        parts: dict[str, str | bytes | None] = {n: archive.read(n) for n in archive.namelist()}
    parts.update(changes)
    return zip_bytes({name: data for name, data in parts.items() if data is not None})


def read_part(original: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(original)) as archive:
        return archive.read(name).decode("utf-8")


def with_related_part(original: bytes, owner: str, relation: str, part: str, content: str) -> bytes:
    """Add a part and the relationship that makes a program show it. ``part`` is next to owner."""
    folder, name = owner.rsplit("/", 1)
    listing = f"{folder}/_rels/{name}.rels"
    entry = f'<Relationship Id="rId99{len(part)}" Type="{relation}" Target="{part}"/>'
    changed = read_part(original, listing).replace("</Relationships>", f"{entry}</Relationships>")
    return with_parts(original, {listing: changed, f"{folder}/{part}": content})


def markdown_upload(name: str, text: str = "# Notes") -> dict[str, tuple[str, bytes]]:
    """One file as a web form sends it."""
    return {"file": (name, text.encode())}
