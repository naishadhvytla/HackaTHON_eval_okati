"""PPTX: one block per slide, plus hidden slides and shapes, notes and comments.

Diagram and chart text belongs to its slide and follows the slide's other text.
"""

from xml.etree.ElementTree import Element

from app.intake.archive import ArchiveError, OfficeArchive, local_name, relationship_id
from app.intake.extract.blocks import Block, Extraction, tidy, visible_and_hidden
from app.intake.extract.drawing import attribute, chart_text, drawing_text


def _slide_parts(archive: OfficeArchive) -> list[str]:
    """Slides in the order they are shown, which is not the order of their file names."""
    parts = []
    main = archive.main_part()
    targets = {key: part for key, _, part in archive.relationships(main)}
    for item in archive.xml(main).iter():
        if local_name(item) == "sldId":
            key = relationship_id(item)
            if key not in targets:
                msg = "a slide is missing"
                raise ArchiveError(msg)
            parts.append(targets[key])
    return parts


def _comments(root: Element) -> tuple[list[str], list[str]]:
    """Old comments hold plain ``text`` elements, newer ones hold paragraphs."""
    plain = [item.text or "" for item in root.iter() if local_name(item) == "text"]
    shown, hidden = drawing_text(root)
    return [*plain, *shown], hidden


def read_pptx(data: bytes) -> Extraction:
    archive = OfficeArchive(data)
    blocks: list[Block] = []
    slides = _slide_parts(archive)
    only_pictures = 0
    for number, part in enumerate(slides, start=1):
        slide = archive.xml(part)
        off = attribute(slide, "show") in ("0", "false")
        shown, hidden = drawing_text(slide, hidden=off, links=archive.links(part))
        notes: tuple[list[str], list[str]] = ([], [])
        comments: tuple[list[str], list[str]] = ([], [])
        for _, relation, target in archive.relationships(part):
            kind = relation.rsplit("/", 1)[-1]
            if kind in ("diagramData", "chart"):
                read = chart_text if kind == "chart" else drawing_text
                more_shown, more_hidden = read(archive.xml(target))
                (hidden if off else shown).extend(more_shown)
                hidden += more_hidden
            elif kind == "notesSlide":
                notes = drawing_text(archive.xml(target), links=archive.links(target))
            elif kind == "comments":
                comments = _comments(archive.xml(target))
        if not tidy(shown) and any(local_name(item) == "pic" for item in slide.iter()):
            only_pictures += 1
        anchor, where = f"s{number}", f"slide {number}"
        blocks += visible_and_hidden(anchor, where, "text", shown, hidden)
        blocks += visible_and_hidden(f"{anchor}n", f"{where}, speaker notes", "notes", *notes)
        blocks += visible_and_hidden(f"{anchor}c", f"{where}, comments", "comment", *comments)
    return Extraction(tuple(blocks), len(slides), only_pictures)
