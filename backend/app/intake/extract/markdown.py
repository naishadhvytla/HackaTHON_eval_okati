"""Markdown: one block per heading. HTML comments do not show when rendered, so they are hidden."""

import re
from typing import Final

from app.intake.extract.blocks import Block, visible_and_hidden
from app.package.models import UnitKind

_HEADING: Final = re.compile(r" {0,3}#{1,6}(\s|$)")
_FENCE: Final = re.compile(r" {0,3}(```|~~~)")
_COMMENT: Final = re.compile(r"<!--(.*?)(?:-->|\Z)", re.DOTALL)


def _sections(text: str) -> list[str]:
    sections: list[list[str]] = [[]]
    in_code = False
    for line in text.splitlines():
        if _FENCE.match(line):
            in_code = not in_code
        elif _HEADING.match(line) and not in_code:
            sections.append([])
        sections[-1].append(line)
    return ["\n".join(lines) for lines in sections]


def read_markdown(text: str, kind: UnitKind = "text") -> list[Block]:
    blocks: list[Block] = []
    written = [section for section in _sections(text) if section.strip()]
    for number, section in enumerate(written, start=1):
        hidden = [comment.strip() for comment in _COMMENT.findall(section)]
        shown = [_COMMENT.sub("", section).strip()]
        blocks += visible_and_hidden(f"h{number}", f"section {number}", kind, shown, hidden)
    return blocks
