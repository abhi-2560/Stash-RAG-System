"""Split text into overlapping chunks, each an exact slice of the original text.

Sizes are in characters. Chunks end at sentence or line breaks where possible, and a
heading always stays with the text that follows it.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

CHUNKER = "sentences-v1"  # stored with each index version; change it if the output changes

_BREAK = re.compile(r"\n+|(?<=[.!?])[ \t]+")
_HEADING = re.compile(r"#{1,6} ")


@dataclass(frozen=True)
class Span:
    start: int
    end: int


def chunk_pages(
    text: str, page_starts: Sequence[int], *, chunk_size: int, overlap: int
) -> list[Span]:
    """Like chunk_text, but no chunk crosses a page, so a citation's page number is exact."""
    starts = page_starts or [0]
    return [
        Span(start + span.start, start + span.end)
        for start, end in zip(starts, [*starts[1:], len(text)], strict=True)
        for span in chunk_text(text[start:end], chunk_size=chunk_size, overlap=overlap)
    ]


def chunk_text(text: str, *, chunk_size: int, overlap: int) -> list[Span]:
    if not 0 <= overlap < chunk_size:
        raise ValueError("overlap must be at least 0 and smaller than chunk_size")
    units = _units(text, chunk_size)
    headings = [bool(_HEADING.match(text, unit.start)) for unit in units]
    chunks: list[Span] = []
    first = 0
    while first < len(units):
        end = first + 1  # exclusive
        while end < len(units) and units[end].end - units[first].start <= chunk_size:
            # Once a chunk is half full, let a new section start its own.
            if headings[end] and units[end].start - units[first].start >= chunk_size / 2:
                break
            end += 1
        if end < len(units):
            while end - first > 1 and headings[end - 1]:
                end -= 1
        chunks.append(Span(units[first].start, units[end - 1].end))
        if end == len(units):
            break
        first = end if headings[end] else _overlap_start(units, first, end, chunk_size, overlap)
    return chunks


def _overlap_start(units: list[Span], first: int, end: int, chunk_size: int, overlap: int) -> int:
    """Step back from `end` by whole units, leaving room for at least one new unit."""
    start = end
    while (
        start - 1 > first
        and units[end - 1].end - units[start - 1].start <= overlap
        and units[end].end - units[start - 1].start <= chunk_size
    ):
        start -= 1
    return start


def _units(text: str, max_size: int) -> list[Span]:
    """Sentences and lines, cut further if one is longer than a whole chunk."""
    units: list[Span] = []
    position = 0
    for start, end in [*(m.span() for m in _BREAK.finditer(text)), (len(text), len(text))]:
        units += _cut(text, position, start, max_size)
        position = end
    return units


def _cut(text: str, start: int, end: int, max_size: int) -> list[Span]:
    pieces: list[Span] = []
    while start < end:
        if text[start].isspace():
            start += 1
            continue
        stop = end
        if end - start > max_size:
            space = text.rfind(" ", start + 1, start + max_size + 1)
            stop = space if space != -1 else start + max_size
        trimmed = start + len(text[start:stop].rstrip())
        pieces.append(Span(start, trimmed))
        start = stop
    return pieces
