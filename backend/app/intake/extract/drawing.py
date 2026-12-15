"""Reading DrawingML text, which slides, speaker notes and diagrams share."""

from typing import Final
from xml.etree.ElementTree import Element

from app.intake.archive import local_name

_SLIDE_NUMBER: Final = "slidenum"


def attribute(element: Element, name: str) -> str | None:
    """An attribute by its local name, with or without a namespace."""
    for key, value in element.attrib.items():
        if key.rsplit("}", 1)[-1] == name:
            return value
    return None


def child(element: Element, name: str) -> Element | None:
    return next((item for item in element if local_name(item) == name), None)


def _is_hidden(shape: Element) -> bool:
    """A shape names itself in ``nv*Pr/cNvPr``, where ``hidden`` is set."""
    for item in shape:
        if local_name(item).startswith("nv"):
            name = child(item, "cNvPr")
            return name is not None and attribute(name, "hidden") in ("1", "true")
    return False


def _paragraph(element: Element) -> str:
    text = []
    for item in element:
        name = local_name(item)
        if name == "t":
            text.append(item.text or "")
        elif name == "br":
            text.append("\n")
        elif name != "Fallback" and attribute(item, "type") != _SLIDE_NUMBER:
            text.append(_paragraph(item))
    return "".join(text)


def drawing_text(element: Element, *, hidden: bool = False) -> tuple[list[str], list[str]]:
    """The visible and the hidden paragraphs below ``element``, in document order."""
    shown_lines: list[str] = []
    hidden_lines: list[str] = []
    for item in element:
        name = local_name(item)
        if name == "Fallback":  # repeats its Choice for older programs
            continue
        item_hidden = hidden or _is_hidden(item)
        if name == "p":
            (hidden_lines if item_hidden else shown_lines).append(_paragraph(item))
            continue
        shown_below, hidden_below = drawing_text(item, hidden=item_hidden)
        shown_lines += shown_below
        hidden_lines += hidden_below
    return shown_lines, hidden_lines
