"""Title and author heuristics over the parsed first page.

Pure and framework-free: this module consumes only M1.4 immutable models and
plain Python data. Typography (span font size and bold flag) drives the decisions,
with position on the page acting as the supporting signal. The heuristics never
fabricate a value: when the evidence is weak the title is ``None`` and the author
tuple is empty.
"""

from __future__ import annotations

import re
import statistics

from app.core.ingestion.document import BlockTypography, ParsedDocument
from app.core.ingestion.models import DocumentMetadata, LayoutBlock

_BlockPair = tuple[LayoutBlock, BlockTypography]

_TITLE_SIZE_RATIO = 1.15
"""A title's font must exceed the page's body font by this factor."""

_TITLE_SIZE_TOLERANCE = 0.95
"""Near-title-size blocks are treated as additional lines of the same title."""

_MIN_TITLE_CHARS = 6
_MAX_TITLE_CHARS = 300
_BODY_MIN_CHARS = 100
"""A block this long (and not display-sized) marks where the body starts."""

_MAX_AUTHOR_NAME_CHARS = 60

_AUTHOR_SPLIT = re.compile(r"[,;]|\band\b|&")
_NAME_EDGE_CHARS = "*\u2020\u2021\u00a7\u00b6 0123456789"

_AFFILIATION_MARKERS: tuple[str, ...] = (
    "university",
    "institute",
    "institution",
    "department",
    "faculty",
    "college",
    "school",
    "laborator",
    "academy",
    "research",
    "inc.",
    "ltd",
    "corp",
    "gmbh",
    "@",
    "{",
    "}",
)

_NON_NAME_WORDS: frozenset[str] = frozenset({"abstract"})


def extract_metadata(document: ParsedDocument) -> DocumentMetadata:
    """Return document metadata derived from the first page's layout + typography."""
    if not document.pages:
        raise ValueError("Cannot extract metadata from a document with no pages.")

    page = document.pages[0]
    typography = document.typography[0]
    pairs: list[_BlockPair] = list(zip(page.blocks, typography.blocks, strict=True))

    sizes = [
        block_typography.max_font_size
        for _block, block_typography in pairs
        if block_typography.max_font_size > 0.0
    ]
    body_size = statistics.median(sizes) if sizes else 0.0
    title_threshold = body_size * _TITLE_SIZE_RATIO

    body_start = _body_start_index(pairs, title_threshold)
    header = pairs[:body_start]

    title_indices, title = _detect_title(header, title_threshold)
    last_title_index = max(title_indices) if title_indices else -1
    authors = _detect_authors(header[last_title_index + 1 :])

    return DocumentMetadata(
        title=title,
        authors=authors,
        page_count=len(document.pages),
        source_name=document.source_name,
    )


def _body_start_index(pairs: list[_BlockPair], title_threshold: float) -> int:
    """Index of the first ordinary long body block, or ``len(pairs)`` if absent."""
    for index, (block, typography) in enumerate(pairs):
        if typography.max_font_size <= title_threshold and len(block.text) >= _BODY_MIN_CHARS:
            return index
    return len(pairs)


def _detect_title(
    header: list[_BlockPair],
    title_threshold: float,
) -> tuple[list[int], str | None]:
    candidate_indices = [
        index
        for index, (block, typography) in enumerate(header)
        if typography.max_font_size > title_threshold
        and _MIN_TITLE_CHARS <= len(block.text) <= _MAX_TITLE_CHARS
    ]
    if not candidate_indices:
        return [], None

    max_size = max(header[index][1].max_font_size for index in candidate_indices)
    chosen = [
        index
        for index in candidate_indices
        if header[index][1].max_font_size >= max_size * _TITLE_SIZE_TOLERANCE
    ]
    title = _normalize_title(" ".join(header[index][0].text for index in chosen))
    return (chosen, title) if title else ([], None)


def _detect_authors(band: list[_BlockPair]) -> tuple[str, ...]:
    names: list[str] = []
    for block, _typography in band:
        if _looks_like_affiliation(block.text):
            continue
        for part in _AUTHOR_SPLIT.split(block.text):
            name = part.strip().strip(_NAME_EDGE_CHARS).strip()
            if not name or len(name) > _MAX_AUTHOR_NAME_CHARS:
                continue
            if name.lower() in _NON_NAME_WORDS:
                continue
            if not any(character.isalpha() for character in name):
                continue
            if name not in names:
                names.append(name)
    return tuple(names)


def _looks_like_affiliation(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _AFFILIATION_MARKERS)


def _normalize_title(text: str) -> str:
    return " ".join(text.split())
