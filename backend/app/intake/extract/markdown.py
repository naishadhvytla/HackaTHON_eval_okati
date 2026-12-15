"""Markdown: one block per heading. Comments do not show when rendered, so they are hidden text.

The text is read line by line, because a comment can span headings, and neither a heading nor a
comment counts inside a code block.
"""

import re
from typing import Final

from app.intake.extract.blocks import Block, visible_and_hidden
from app.package.models import UnitKind

_HEADING: Final = re.compile(r" {0,3}#{1,6}(\s|$)")
_FENCE: Final = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
# ``[//]: # (text)`` and ``[x]: <> (text)`` define a link that nobody can see or follow.
_INVISIBLE_LINK: Final = re.compile(r" {0,3}\[[^\]]{1,99}\]:\s*(?:#|<>)\s+(.+)")


class _Reader:
    def __init__(self) -> None:
        self.sections: list[tuple[list[str], list[str]]] = [([], [])]
        self._fence = ""
        self._in_comment = False

    def line(self, line: str) -> None:
        if self._fence:
            self._show(line)
            self._close_fence(line)
            return
        if not self._in_comment:
            fence = _FENCE.match(line)
            if fence and "`" not in fence[2]:
                self._fence = fence[1]
                self._show(line)
                return
            invisible = _INVISIBLE_LINK.match(line)
            if invisible:
                self.sections[-1][1].append(invisible[1])
                return
            if _HEADING.match(line):
                self.sections.append(([], []))
        self._show(self._without_comments(line))

    def _show(self, text: str) -> None:
        self.sections[-1][0].append(text)

    def _close_fence(self, line: str) -> None:
        """Only a fence of the same character, at least as long and with nothing after it."""
        fence = _FENCE.match(line)
        if fence and fence[1].startswith(self._fence) and not fence[2].strip():
            self._fence = ""

    def _without_comments(self, line: str) -> str:
        shown = []
        rest = line
        while rest:
            if self._in_comment:
                hidden, end, rest = rest.partition("-->")
                self.sections[-1][1].append(hidden.strip())
                self._in_comment = not end
                continue
            before, start, after = rest.partition("<!--")
            shown.append(before)
            if start and "".join(shown).count("`") % 2:  # inside ``inline code``
                shown.append(start)
            else:
                self._in_comment = bool(start)
            rest = after
        return "".join(shown)


def read_markdown(text: str, kind: UnitKind = "text") -> list[Block]:
    reader = _Reader()
    for line in text.splitlines():
        reader.line(line)
    blocks: list[Block] = []
    number = 1
    for shown, hidden in reader.sections:
        found = visible_and_hidden(f"h{number}", f"section {number}", kind, shown, hidden)
        blocks += found
        number += bool(found)
    return blocks
