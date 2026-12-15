"""DOCX: one block per heading, plus hidden text, comments, headers, footers, notes and drawings.

The XML is read directly. Libraries that model a Word document skip text boxes, footnotes, diagrams
and charts, which is where an injection would hide (DEC-32, DEC-75).

Only parts that Word shows are read: those the main document points to. A judge must be able to see
everything the evaluators see. Text that was deleted with "track changes" is not read either.
"""

import re
from collections.abc import Iterable, Iterator, Mapping
from typing import Final
from xml.etree.ElementTree import Element

from app.intake.archive import OfficeArchive, local_name, relationship_id
from app.intake.extract.blocks import Block, address, visible_and_hidden
from app.intake.extract.drawing import at_most, attribute, chart_text, child, drawing_text
from app.package.models import UnitKind

# Deleted text is not part of the document. A Fallback repeats its Choice for older programs.
_SKIPPED: Final = frozenset({"Fallback", "del", "moveFrom", "instrText", "pPr", "rPr"})
_CHARACTERS: Final = {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-"}
_LAST_HEADING_LEVEL: Final = 8  # level 9 means body text
_TINY_SIZE: Final = 4  # half points: 2 points
_LINK_FIELD: Final = re.compile(r'HYPERLINK\s+"(https?://[^"\s]+)"')  # how older files store links
_BY_REFERENCE: Final = frozenset({"header", "footer"})  # shown only if a page refers to them
_OTHER_PARTS: Final[tuple[tuple[str, str, str, UnitKind], ...]] = (
    ("header", "hd", "header", "header"),
    ("footer", "ft", "footer", "footer"),
    ("footnotes", "fn", "footnotes", "text"),
    ("endnotes", "en", "endnotes", "text"),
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


class _Shown:
    """The parts the main document points to, by the kind of relationship."""

    def __init__(self, archive: OfficeArchive, main: str, document: Element) -> None:
        self._relations = archive.relationships(main)
        self._referenced = {
            relationship_id(element)
            for element in document.iter()
            if local_name(element) in ("headerReference", "footerReference")
        }

    def parts(self, relation: str) -> list[str]:
        found = {
            target
            for key, kind, target in self._relations
            if kind.rsplit("/", 1)[-1] == relation
            and (relation not in _BY_REFERENCE or key in self._referenced)
        }
        return sorted(found, key=lambda part: (len(part), part))


class _Styles:
    """Which styles hide text and which are headings, including what they inherit."""

    def __init__(self, parts: Iterable[Element]) -> None:
        self._styles: dict[str, Element] = {}
        for part in parts:
            for style in part:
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


def _field_address(instruction: str | None) -> str:
    found = _LINK_FIELD.search(instruction or "")
    return found[1] if found else ""


class _Text:
    """Collects the visible and hidden paragraphs of one part, split into sections."""

    def __init__(self, styles: _Styles, links: Mapping[str, str]) -> None:
        self._styles = styles
        self._links = links
        self._instruction = ""
        self._open_link: tuple[list[str], int, str] | None = None
        self.sections: list[tuple[list[str], list[str]]] = [([], [])]

    def read(self, element: Element) -> None:
        for item in element:
            name = local_name(item)
            if name == "p":
                self._paragraph(item)
            elif name not in _SKIPPED:
                self.read(item)

    def _paragraph(self, paragraph: Element, *, in_box: bool = False) -> None:
        properties = child(paragraph, "pPr")
        style = _value(properties, "pStyle")
        shown: list[str] = []
        hidden: list[str] = []
        inner: list[Element] = []
        self._runs(paragraph, bool(self._styles.hides(style)), shown, hidden, inner)
        self._end_link()

        own_level = _heading_level(properties)
        heading = self._styles.is_heading(style) if own_level is None else own_level
        has_text = any(line.strip() for lines in self.sections[-1] for line in lines)
        if heading and not in_box and "".join(shown).strip() and has_text:
            self.sections.append(([], []))
        self.sections[-1][0].append("".join(shown))
        self.sections[-1][1].append("".join(hidden))
        for box in inner:  # text boxes sit inside a paragraph but are read after it
            self._paragraph(box, in_box=True)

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
                off = paragraph_hidden if state is None else state
                off = off or at_most(_value(properties, "sz"), _TINY_SIZE)
                self._run(item, hidden if off else shown, inner)
            else:
                before = len(shown), len(hidden)
                self._runs(item, paragraph_hidden, shown, hidden, inner)
                url = self._address_of(item)
                for lines, start in zip((shown, hidden), before, strict=True):
                    lines.append(address("".join(lines[start:]), url))

    def _address_of(self, element: Element) -> str:
        if local_name(element) == "hyperlink":
            return self._links.get(relationship_id(element), "")
        return _field_address(attribute(element, "instr"))

    def _field_mark(self, mark: str | None, target: list[str]) -> None:
        """An older link is a field: an instruction with the address, then the text it shows."""
        if mark == "begin":
            self._instruction = ""
        elif mark == "separate" and (url := _field_address(self._instruction)):
            self._open_link = (target, len(target), url)
        elif mark == "end":
            self._end_link()

    def _end_link(self) -> None:
        if self._open_link is not None:
            lines, start, url = self._open_link
            lines.append(address("".join(lines[start:]), url))
            self._open_link = None

    def _run(self, element: Element, target: list[str], inner: list[Element]) -> None:
        for item in element:
            name = local_name(item)
            if name == "instrText":
                self._instruction += item.text or ""
            elif name == "fldChar":
                self._field_mark(attribute(item, "fldCharType"), target)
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


def _small_part(
    anchor: str, location: str, kind: UnitKind, element: Element, text: _Text
) -> list[Block]:
    text.read(element)
    shown = [line for lines, _ in text.sections for line in lines]
    hidden = [line for _, lines in text.sections for line in lines]
    return visible_and_hidden(anchor, location, kind, shown, hidden)


def read_docx(data: bytes) -> list[Block]:
    """The body, then headers, footers, notes, comments, diagrams and charts, in that order."""
    archive = OfficeArchive(data)
    main = archive.main_part()
    document = archive.xml(main)
    related = _Shown(archive, main, document)
    styles = _Styles(archive.xml(part) for part in related.parts("styles"))
    body = _Text(styles, archive.links(main))
    body.read(document)

    blocks: list[Block] = []
    for number, (shown, hidden) in enumerate(body.sections, start=1):
        blocks += visible_and_hidden(f"h{number}", f"section {number}", "text", shown, hidden)
    for relation, anchor, label, kind in _OTHER_PARTS:
        for number, part in enumerate(related.parts(relation), start=1):
            where = f"{label} {number}"
            text = _Text(styles, archive.links(part))
            blocks += _small_part(f"{anchor}{number}", where, kind, archive.xml(part), text)
    comments = [
        (comment, _Text(styles, archive.links(part)))
        for part in related.parts("comments")
        for comment in archive.xml(part)
    ]
    for number, (comment, text) in enumerate(comments, start=1):
        blocks += _small_part(f"c{number}", f"comment {number}", "comment", comment, text)
    for relation, anchor, label, read in (
        ("diagramData", "dg", "diagram", drawing_text),
        ("chart", "ch", "chart", chart_text),
    ):
        for number, part in enumerate(related.parts(relation), start=1):
            shown, hidden = read(archive.xml(part))
            where = f"{label} {number}"
            blocks += visible_and_hidden(f"{anchor}{number}", where, "text", shown, hidden)
    return blocks
