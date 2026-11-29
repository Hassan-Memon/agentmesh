"""Split a document into retrievable chunks.

Markdown-aware and character-bounded:

1. The text is cut into sections at headings, and every chunk remembers its heading path
   ("Decision > Consequences"), which is what a citation should point at.
2. Inside a section, paragraphs are packed into chunks of at most `chunk_chars`. Fenced code
   blocks count as one paragraph so a snippet is not cut in half.
3. A paragraph longer than a chunk is split at sentence ends, then hard-split as a last resort.
4. Each chunk after the first in a section starts with the tail of the previous one
   (`overlap_chars`), so a fact that straddles a boundary is still retrievable.

Sizes are in characters, not tokens: characters are what the API limits count, they need no
tokenizer, and at roughly 4 characters per token a 900-character chunk is about 225 tokens,
well inside the 512-token window of small embedding models.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")


@dataclass(slots=True)
class Chunk:
    index: int
    text: str
    heading: str  # heading path, "" when the document has no headings
    char_start: int  # offset of the chunk's first new character in the source document


def chunk_document(text: str, *, chunk_chars: int = 900, overlap_chars: int = 120) -> list[Chunk]:
    """Chunk `text`. Deterministic: the same text and sizes always give the same chunks."""
    overlap_chars = max(0, min(overlap_chars, chunk_chars // 2))
    chunks: list[Chunk] = []
    for heading, paragraphs in _sections(text):
        pieces = [
            piece
            for offset, paragraph in paragraphs
            for piece in _fit(paragraph, offset, chunk_chars - overlap_chars)
        ]
        tail = ""  # lead-in carried over from the previous chunk of this section
        buffer: list[str] = []
        buffer_start = 0
        size = 0
        for i, (piece_offset, piece) in enumerate(pieces):
            if not buffer:
                buffer_start = piece_offset
            buffer.append(piece)
            size += len(piece) + 2
            is_last = i == len(pieces) - 1
            next_fits = not is_last and size + len(pieces[i + 1][1]) + 2 <= chunk_chars - len(tail)
            if is_last or not next_fits:
                body = "\n\n".join(buffer)
                chunks.append(Chunk(len(chunks), (tail + body).strip(), heading, buffer_start))
                tail = _tail(body, overlap_chars)
                buffer, size = [], 0
    return chunks


def _sections(text: str) -> list[tuple[str, list[tuple[int, str]]]]:
    """[(heading_path, [(char_offset, paragraph), ...]), ...] in document order."""
    sections: list[tuple[str, list[tuple[int, str]]]] = []
    path: list[tuple[int, str]] = []
    current: list[tuple[int, str]] = []
    para_lines: list[str] = []
    para_start = 0
    in_fence = False
    offset = 0

    def heading_path() -> str:
        return " > ".join(title for _, title in path)

    def end_paragraph() -> None:
        nonlocal para_lines
        body = "\n".join(para_lines).strip()
        if body:
            current.append((para_start, body))
        para_lines = []

    def end_section() -> None:
        nonlocal current
        end_paragraph()
        if current:
            sections.append((heading_path(), current))
        current = []

    for line in text.splitlines(keepends=True):
        stripped = line.rstrip("\r\n")
        if _FENCE_RE.match(stripped):
            in_fence = not in_fence
        heading = None if in_fence else _HEADING_RE.match(stripped)
        if heading:
            end_section()
            level = len(heading.group(1))
            while path and path[-1][0] >= level:
                path.pop()
            path.append((level, heading.group(2)))
        elif not stripped.strip() and not in_fence:
            end_paragraph()
        else:
            if not para_lines:
                para_start = offset
            para_lines.append(stripped)
        offset += len(line)
    end_section()
    return sections


def _fit(paragraph: str, offset: int, limit: int) -> list[tuple[int, str]]:
    """Break a paragraph that is longer than `limit` into pieces that fit."""
    if len(paragraph) <= limit:
        return [(offset, paragraph)]
    pieces: list[tuple[int, str]] = []
    current = ""
    current_start = offset
    cursor = offset
    for sentence in _SENTENCE_END_RE.split(paragraph):
        while len(sentence) > limit:  # one sentence longer than a chunk: hard split
            if current:
                pieces.append((current_start, current))
                current = ""
            pieces.append((cursor, sentence[:limit]))
            sentence = sentence[limit:]
            cursor += limit
        if current and len(current) + 1 + len(sentence) > limit:
            pieces.append((current_start, current))
            current = ""
        if not current:
            current_start = cursor
            current = sentence
        else:
            current = f"{current} {sentence}"
        cursor += len(sentence) + 1
    if current:
        pieces.append((current_start, current))
    return pieces


def _tail(text: str, overlap_chars: int) -> str:
    """The last `overlap_chars` of a chunk, cut at a word boundary, as the next chunk's lead-in."""
    if overlap_chars <= 0 or len(text) <= overlap_chars:
        return ""
    tail = text[-overlap_chars:]
    space = tail.find(" ")
    tail = tail[space + 1 :] if space != -1 else tail
    return tail.strip() + "\n\n" if tail.strip() else ""
