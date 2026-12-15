"""PPTX: one block per slide, plus hidden slides and shapes, notes, comments and SmartArt."""

from xml.etree.ElementTree import Element

from app.intake.archive import ArchiveError, OfficeArchive, local_name
from app.intake.extract.blocks import Block, tidy, visible_and_hidden
from app.intake.extract.drawing import attribute, drawing_text


def _slide_parts(archive: OfficeArchive) -> list[str]:
    """Slides in the order they are shown, which is not the order of their file names."""
    parts = []
    for main in archive.parts_of_type("presentationml.presentation.main+xml"):
        targets = {key: part for key, _, part in archive.relationships(main)}
        for item in archive.xml(main).iter():
            if local_name(item) == "sldId":
                key = next((v for k, v in item.attrib.items() if k.endswith("}id")), "")
                if key not in targets:
                    msg = "a slide is missing"
                    raise ArchiveError(msg)
                parts.append(targets[key])
    return parts


def _comments(root: Element) -> list[str]:
    """Old comments hold plain ``text`` elements, newer ones hold paragraphs."""
    plain = [item.text or "" for item in root.iter() if local_name(item) == "text"]
    shown, hidden = drawing_text(root)
    return [*plain, *shown, *hidden]


def read_pptx(data: bytes) -> list[Block]:
    archive = OfficeArchive(data)
    blocks: list[Block] = []
    for number, part in enumerate(_slide_parts(archive), start=1):
        slide = archive.xml(part)
        off = attribute(slide, "show") in ("0", "false")
        shown, hidden = drawing_text(slide, hidden=off)
        notes: list[str] = []
        comments: list[str] = []
        for _, relation, target in archive.relationships(part):
            if relation.endswith("/diagramData"):
                (hidden if off else shown).extend(drawing_text(archive.xml(target))[0])
            elif relation.endswith("/notesSlide"):
                notes += [line for lines in drawing_text(archive.xml(target)) for line in lines]
            elif relation.endswith("/comments"):
                comments += _comments(archive.xml(target))
        anchor, location = f"s{number}", f"slide {number}"
        blocks += visible_and_hidden(anchor, location, "text", shown, hidden)
        blocks.append(Block(f"{anchor}n", f"{location}, speaker notes", "notes", tidy(notes)))
        blocks.append(Block(f"{anchor}c", f"{location}, comments", "comment", tidy(comments)))
    return [block for block in blocks if block.text]
