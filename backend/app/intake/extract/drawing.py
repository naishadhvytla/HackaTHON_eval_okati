"""Reading DrawingML text, which slides, speaker notes, diagrams and charts share."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final
from xml.etree.ElementTree import Element

from app.intake.archive import local_name, relationship_id
from app.intake.extract.blocks import address

_SLIDE_NUMBER: Final = "slidenum"
_TINY_SIZE: Final = 200  # hundredths of a point: 2 points
_NO_LINKS: Final[Mapping[str, str]] = MappingProxyType({})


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


def at_most(size: str | None, limit: int) -> bool:
    return size is not None and size.isdigit() and int(size) <= limit


def _is_tiny(run: Element) -> bool:
    properties = child(run, "rPr")
    return properties is not None and at_most(attribute(properties, "sz"), _TINY_SIZE)


def _address_of(run: Element, links: Mapping[str, str]) -> str:
    properties = child(run, "rPr")
    link = None if properties is None else child(properties, "hlinkClick")
    return "" if link is None else links.get(relationship_id(link), "")


def _paragraph(
    element: Element,
    shown: list[str],
    hidden: list[str],
    *,
    off: bool,
    links: Mapping[str, str],
) -> None:
    for item in element:
        name = local_name(item)
        target = hidden if off or _is_tiny(item) else shown
        if name == "t":
            target.append(item.text or "")
        elif name == "br":
            target.append("\n")
        elif name != "Fallback" and attribute(item, "type") != _SLIDE_NUMBER:
            before = len(target)
            _paragraph(item, shown, hidden, off=target is hidden, links=links)
            target.append(address("".join(target[before:]), _address_of(item, links)))


def drawing_text(
    element: Element, *, hidden: bool = False, links: Mapping[str, str] = _NO_LINKS
) -> tuple[list[str], list[str]]:
    """The visible and the hidden paragraphs below ``element``, in document order."""
    shown_lines: list[str] = []
    hidden_lines: list[str] = []
    for item in element:
        name = local_name(item)
        if name == "Fallback":  # repeats its Choice for older programs
            continue
        item_hidden = hidden or _is_hidden(item)
        if name == "p":
            shown: list[str] = []
            tiny: list[str] = []
            _paragraph(item, shown, tiny, off=item_hidden, links=links)
            shown_lines.append("".join(shown))
            hidden_lines.append("".join(tiny))
            continue
        shown_below, hidden_below = drawing_text(item, hidden=item_hidden, links=links)
        shown_lines += shown_below
        hidden_lines += hidden_below
    return shown_lines, hidden_lines


def chart_text(chart: Element) -> tuple[list[str], list[str]]:
    """Titles and labels, then the names and numbers the chart was drawn from."""
    shown, hidden = drawing_text(chart)
    values = [item.text or "" for item in chart.iter() if local_name(item) == "v"]
    return [*shown, ", ".join(values)], hidden
