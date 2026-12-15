"""DOCX: one block per section, plus hidden text, comments, headers, footers, notes and diagrams.

The XML is read directly. Libraries that model a Word document skip text boxes, footnotes and
diagrams, which is where an injection would hide (DEC-32, DEC-75).
"""

from collections.abc import Iterator
from typing import Final
from xml.etree.ElementTree import Element

from app.intake.archive import OfficeArchive, local_name
from app.intake.extract.blocks import Block, tidy, visible_and_hidden
from app.intake.extract.drawing import attribute, child, drawing_text
from app.package.models import UnitKind

# Deleted text is not part of the document. A Fallback repeats its Choice for older programs.
_SKIPPED: Final = frozenset({"Fallback", "del", "moveFrom", "instrText", "pPr", "rPr"})
_CHARACTERS: Final = {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-"}
_LAST_HEADING_LEVEL: Final = 8  # level 9 means body text
_OTHER_PARTS: Final[tuple[tuple[str, str, str, UnitKind], ...]] = (
    ("wordprocessingml.header+xml", "hd", "header", "header"),
    ("wordprocessingml.footer+xml", "ft", "footer", "footer"),
    ("wordprocessingml.footnotes+xml", "fn", "footnotes", "text"),
    ("wordprocessingml.endnotes+xml", "en", "endnotes", "text"),
)


def _switch(properties: Element | None, name: str) -> bool | None:
    """An on/off property: None if it is not set. ``<w:vanish/>`` alone means on."""
    found = None if properties is None else child(properties, name)
    if found is None:
        return None
    return attribute(found, "val") not in ("0", "false", "off")


def _value(properties: Element | None, name: str) -> str | None:
    found = None if properties is None else child(properties, name)
    return None if found is None else attribute(found, "val")


def _heading_level(properties: Element | None) -> bool | None:
    level = _value(properties, "outlineLvl")
    return None if level is None else level.isdigit() and int(level) <= _LAST_HEADING_LEVEL


class _Styles:
    """Which styles hide text and which are headings, including what they inherit."""

    def __init__(self, archive: OfficeArchive) -> None:
        self._styles: dict[str, Element] = {}
        for part in archive.parts_of_type("wordprocessingml.styles+xml"):
            for style in archive.xml(part):
                self._styles[attribute(style, "styleId") or ""] = style

    def _chain(self, style_id: str | None) -> Iterator[Element]:
        seen: set[str] = set()
        while style_id in self._styles and style_id not in seen:
            seen.add(style_id)
            yield self._styles[style_id]
            style_id = _value(self._styles[style_id], "basedOn")

    def hides(self, style_id: str | None) -> bool | None:
        for style in self._chain(style_id):
            hidden = _switch(child(style, "rPr"), "vanish")
            if hidden is not None:
                return hidden
        return None

    def is_heading(self, style_id: str | None) -> bool:
        for style in self._chain(style_id):
            level = _heading_level(child(style, "pPr"))
            if level is not None:
                return level
            name = (_value(style, "name") or "").casefold()
            if name.startswith("heading ") or name == "title":
                return True
        return False


class _Text:
    """Collects the visible and hidden paragraphs of one part, split into sections."""

    def __init__(self, styles: _Styles) -> None:
        self._styles = styles
        self.sections: list[tuple[list[str], list[str]]] = [([], [])]

    def read(self, element: Element) -> None:
        for item in element:
            name = local_name(item)
            if name == "p":
                self._paragraph(item)
            elif name not in _SKIPPED:
                self.read(item)

    def _paragraph(self, paragraph: Element) -> None:
        properties = child(paragraph, "pPr")
        style = _value(properties, "pStyle")
        shown: list[str] = []
        hidden: list[str] = []
        inner: list[Element] = []
        self._runs(paragraph, bool(self._styles.hides(style)), shown, hidden, inner)

        own_level = _heading_level(properties)
        heading = self._styles.is_heading(style) if own_level is None else own_level
        if heading and "".join(shown).strip() and any(self.sections[-1]):
            self.sections.append(([], []))
        self.sections[-1][0].append("".join(shown))
        self.sections[-1][1].append("".join(hidden))
        for box in inner:  # text boxes sit inside a paragraph but are read after it
            self._paragraph(box)

    def _runs(
        self,
        element: Element,
        paragraph_hidden: bool,
        shown: list[str],
        hidden: list[str],
        inner: list[Element],
    ) -> None:
        for item in element:
            name = local_name(item)
            if name in _SKIPPED:
                continue
            if name == "p":
                inner.append(item)
            elif name == "r":
                properties = child(item, "rPr")
                state = _switch(properties, "vanish")
                if state is None:
                    state = self._styles.hides(_value(properties, "rStyle"))
                target = hidden if (paragraph_hidden if state is None else state) else shown
                self._run(item, target, inner)
            else:
                self._runs(item, paragraph_hidden, shown, hidden, inner)

    def _run(self, element: Element, target: list[str], inner: list[Element]) -> None:
        for item in element:
            name = local_name(item)
            if name in _SKIPPED:
                continue
            if name == "t":
                target.append(item.text or "")
            elif name in _CHARACTERS:
                target.append(_CHARACTERS[name])
            elif name == "p":
                inner.append(item)
            else:
                self._run(item, target, inner)


def _everything(element: Element, styles: _Styles) -> str:
    """All text of a small part. Its kind already tells the evaluators where it came from."""
    text = _Text(styles)
    text.read(element)
    return tidy([line for shown, hidden in text.sections for line in (*shown, *hidden)])


def read_docx(data: bytes) -> list[Block]:
    archive = OfficeArchive(data)
    styles = _Styles(archive)
    body = _Text(styles)
    for part in archive.parts_of_type("wordprocessingml.document.main+xml"):
        body.read(archive.xml(part))

    blocks: list[Block] = []
    for number, (shown, hidden) in enumerate(body.sections, start=1):
        blocks += visible_and_hidden(f"h{number}", f"section {number}", "text", shown, hidden)
    for suffix, anchor, label, kind in _OTHER_PARTS:
        for number, part in enumerate(archive.parts_of_type(suffix), start=1):
            text = _everything(archive.xml(part), styles)
            blocks.append(Block(f"{anchor}{number}", f"{label} {number}", kind, text))
    comments = [
        comment
        for part in archive.parts_of_type("wordprocessingml.comments+xml")
        for comment in archive.xml(part)
    ]
    for number, comment in enumerate(comments, start=1):
        text = _everything(comment, styles)
        blocks.append(Block(f"c{number}", f"comment {number}", "comment", text))
    for number, part in enumerate(archive.parts_of_type("drawingml.diagramData+xml"), start=1):
        shown, _ = drawing_text(archive.xml(part))
        blocks.append(Block(f"dg{number}", f"diagram {number}", "text", tidy(shown)))
    return [block for block in blocks if block.text]
