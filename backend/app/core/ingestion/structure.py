"""Document text assembly, heading detection and section segmentation (M1.4).

Pure and framework-free. This module turns a :class:`ParsedDocument` into a
:class:`DocumentStructure`: the reading-order document text, the role-carrying
blocks with half-open character offsets, and an ordered, gap-free, non-overlapping
tiling of that text into sections.

Document text assembly contract
-------------------------------
Blocks are concatenated in M1.3 reading order (page order, then ``LayoutBlock``
order within each page) and joined with the explicit separator ``"\\n\\n"``. Block
text is the already-stripped text emitted by the parser, so internal whitespace is
preserved verbatim and no re-normalization is applied. Each block occupies the
half-open interval ``[char_start, char_end)`` in the assembled text; separators
fall *between* block intervals and therefore never appear inside a block range.
Section ranges are aligned to block starts, so a section's ``[char_start,
char_end)`` always indexes the exact assembled text and tiles it with no gaps.
"""

from __future__ import annotations

import re
import statistics
from bisect import bisect_right
from dataclasses import dataclass, replace

from app.core.ingestion.document import (
    BlockTypography,
    DocumentStructure,
    ParsedDocument,
    Section,
    StructuredBlock,
)
from app.core.ingestion.metadata import extract_metadata

BLOCK_SEPARATOR = "\n\n"
"""Explicit, consistent separator placed between consecutive blocks in the text."""

_DEFAULT_SECTION_TITLE = "Body"
_FRONT_MATTER_TITLE = "Front Matter"

_MIN_HEADING_CHARS = 2
_MAX_HEADING_CHARS = 100
_BODY_MIN_CHARS = 100
_HEADING_SIZE_RATIO = 1.05
_BOLD_MIN_RATIO = 0.98
"""Minimum bold-character coverage for a block to count as a bold heading."""

_NON_HEADING_ROLES = frozenset({"footer_candidate", "margin_candidate"})

_NUMBERED_HEADING = re.compile(r"^\s*(?:(\d+(?:\.\d+)*)(?:[.)])?|([IVXLC]+)[.)])\s+\S")
"""A numbered heading: an arabic number (optional ``.``/``)``) or a roman numeral.

The roman branch *requires* a following ``.`` or ``)`` (e.g. ``I.``, ``III.``),
so a bare ``I `` at the start of an ordinary sentence ("I propose ...") is not a
heading.
"""

_STRONG_NAMED_HEADINGS: frozenset[str] = frozenset(
    {
        "abstract",
        "related work",
        "materials and methods",
        "acknowledgements",
        "acknowledgments",
        "references",
        "appendix",
    }
)
"""Named headings that are almost never running body text as a standalone line."""

_WEAK_NAMED_HEADINGS: frozenset[str] = frozenset(
    {
        "introduction",
        "background",
        "preliminaries",
        "method",
        "methods",
        "methodology",
        "approach",
        "system model",
        "experiments",
        "experimental setup",
        "results",
        "results and discussion",
        "evaluation",
        "discussion",
        "conclusion",
        "conclusions",
        "conclusion and future work",
        "future work",
        "limitations",
        "summary",
    }
)
"""Generic section words that also occur in running text; they need corroboration."""


@dataclass(frozen=True, slots=True)
class _HeadingCandidate:
    block: StructuredBlock
    text: str
    number_depth: int | None
    max_font_size: float


def assemble_document(
    document: ParsedDocument,
) -> tuple[str, tuple[StructuredBlock, ...]]:
    """Assemble reading-order document text and its offset-carrying blocks.

    Blocks carry their source ``geometry`` straight from the ``LayoutBlock`` so
    the geometry provenance survives into the structure layer. ``is_heading`` and
    ``section_index`` are attached later, once headings and section boundaries are
    known (see :func:`build_document_structure`); the placeholders here are
    overwritten before a ``DocumentStructure`` is constructed.
    """
    parts: list[str] = []
    blocks: list[StructuredBlock] = []
    offset = 0
    for page_index, page in enumerate(document.pages):
        roles = document.block_roles[page_index]
        for block in page.blocks:
            if parts:
                offset += len(BLOCK_SEPARATOR)
            char_start = offset
            char_end = char_start + len(block.text)
            blocks.append(
                StructuredBlock(
                    page_number=page.page_number,
                    order=block.order,
                    role=roles[block.order],
                    column=block.column,
                    char_start=char_start,
                    char_end=char_end,
                    text=block.text,
                    geometry=block.geometry,
                    is_heading=False,
                    section_index=0,
                )
            )
            parts.append(block.text)
            offset = char_end
    return BLOCK_SEPARATOR.join(parts), tuple(blocks)


def segment_sections(document: ParsedDocument) -> tuple[Section, ...]:
    """Return the ordered, gap-free section tiling of the document text."""
    text, blocks = assemble_document(document)
    return _build_sections(text, blocks, detect_headings(document, blocks))


def build_document_structure(document: ParsedDocument) -> DocumentStructure:
    """Build the full M1.4 output: metadata, text, blocks and sections.

    Headings and section boundaries are computed once and used both to build the
    sections and to annotate every block's ``is_heading`` / ``section_index``, so
    the two can never disagree.
    """
    text, blocks = assemble_document(document)
    candidates = detect_headings(document, blocks)
    sections = _build_sections(text, blocks, candidates)
    annotated = _annotate_blocks(blocks, candidates, sections)
    return DocumentStructure(
        metadata=extract_metadata(document),
        text=text,
        blocks=annotated,
        sections=sections,
    )


def _annotate_blocks(
    blocks: tuple[StructuredBlock, ...],
    candidates: tuple[_HeadingCandidate, ...],
    sections: tuple[Section, ...],
) -> tuple[StructuredBlock, ...]:
    """Attach ``is_heading`` and ``section_index`` from the heading/boundary pass."""
    if not sections:
        return blocks
    heading_keys = {
        (candidate.block.page_number, candidate.block.order) for candidate in candidates
    }
    starts = [section.char_start for section in sections]
    annotated: list[StructuredBlock] = []
    for block in blocks:
        index = bisect_right(starts, block.char_start) - 1
        annotated.append(
            replace(
                block,
                is_heading=(block.page_number, block.order) in heading_keys,
                section_index=index,
            )
        )
    return tuple(annotated)


def detect_headings(
    document: ParsedDocument,
    blocks: tuple[StructuredBlock, ...],
) -> tuple[_HeadingCandidate, ...]:
    """Detect heading blocks from typography, numbering patterns and position.

    A block is a heading when it carries reliable evidence: explicit numbering, a
    named-heading keyword, a display font size, or predominant bold coverage. A
    generic named word (``Method``, ``Results``, ``Summary``, ...) counts only when
    corroborated by typography, numbering or a leading layout position, so a bare
    word in running text never creates a section. Page-1 header blocks (the
    display-sized title and author lines above the first long body block) are
    excluded unless they carry explicit numbering, a named-heading keyword or bold
    coverage, so the title and author list do not become spurious sections.
    """
    body_size = _body_font_size(document)
    typography_map = _typography_map(document)
    header_end = _page_one_header_end(blocks)

    candidates: list[_HeadingCandidate] = []
    for block in blocks:
        if block.role in _NON_HEADING_ROLES:
            continue
        typography = typography_map.get((block.page_number, block.order))
        if typography is None:
            continue

        stripped = block.text.strip()
        if len(stripped) < _MIN_HEADING_CHARS or len(stripped) > _MAX_HEADING_CHARS:
            continue

        number_depth = _number_depth(stripped)
        strong_named = _is_strong_named_heading(stripped)
        weak_named = _is_weak_named_heading(stripped)
        display_based = typography.max_font_size > body_size * _HEADING_SIZE_RATIO
        bold_based = typography.bold_ratio >= _BOLD_MIN_RATIO
        numbered = number_depth is not None
        leading = block.order == 0

        if stripped.endswith(".") and not numbered and not (strong_named or weak_named):
            continue

        named = strong_named or (weak_named and (bold_based or display_based or leading))
        if not (numbered or named or display_based or bold_based):
            continue

        in_header = block.page_number == 1 and 0 <= block.order < header_end
        if in_header and display_based and not (bold_based or named or numbered):
            continue

        candidates.append(
            _HeadingCandidate(
                block=block,
                text=block.text,
                number_depth=number_depth,
                max_font_size=typography.max_font_size,
            )
        )
    return tuple(candidates)


def _build_sections(
    text: str,
    blocks: tuple[StructuredBlock, ...],
    candidates: tuple[_HeadingCandidate, ...],
) -> tuple[Section, ...]:
    if not text:
        return ()
    if not candidates:
        return (
            Section(
                title=_DEFAULT_SECTION_TITLE,
                level=1,
                start_page=blocks[0].page_number,
                end_page=blocks[-1].page_number,
                char_start=0,
                char_end=len(text),
            ),
        )

    levels = _assign_levels(candidates)
    boundaries: list[tuple[int, str, int]] = []
    if candidates[0].block.char_start > 0:
        boundaries.append((0, _FRONT_MATTER_TITLE, 1))
    for candidate, level in zip(candidates, levels, strict=True):
        boundaries.append((candidate.block.char_start, _normalize_heading(candidate.text), level))

    sections: list[Section] = []
    for index, (start, title, level) in enumerate(boundaries):
        end = boundaries[index + 1][0] if index + 1 < len(boundaries) else len(text)
        start_page, end_page = _page_range(blocks, start, end)
        sections.append(
            Section(
                title=title,
                level=level,
                start_page=start_page,
                end_page=end_page,
                char_start=start,
                char_end=end,
            )
        )
    return tuple(sections)


def _assign_levels(candidates: tuple[_HeadingCandidate, ...]) -> tuple[int, ...]:
    """Assign section levels: numbering depth leads, typography orders the rest.

    A numbered heading takes its hierarchy directly from the numbering depth (so
    ``2.1`` is level 2 even when its font equals ``1``'s). Unnumbered headings are
    ranked by distinct display font size, largest first.
    """
    sizes = sorted({round(candidate.max_font_size, 1) for candidate in candidates}, reverse=True)
    rank = {size: index + 1 for index, size in enumerate(sizes)}

    levels: list[int] = []
    for candidate in candidates:
        if candidate.number_depth is not None:
            level = candidate.number_depth
        else:
            level = rank[round(candidate.max_font_size, 1)]
        levels.append(level)
    return tuple(levels)


def _number_depth(text: str) -> int | None:
    match = _NUMBERED_HEADING.match(text)
    if match is None:
        return None
    arabic, _roman = match.group(1), match.group(2)
    if arabic is not None:
        return len(arabic.split("."))
    return 1


def _is_strong_named_heading(text: str) -> bool:
    return _name_key(text) in _STRONG_NAMED_HEADINGS


def _is_weak_named_heading(text: str) -> bool:
    return _name_key(text) in _WEAK_NAMED_HEADINGS


def _name_key(text: str) -> str:
    return text.strip().rstrip(":").strip().lower()


def _normalize_heading(text: str) -> str:
    return " ".join(text.split())


def _page_range(
    blocks: tuple[StructuredBlock, ...],
    char_start: int,
    char_end: int,
) -> tuple[int, int]:
    selected = [block.page_number for block in blocks if char_start <= block.char_start < char_end]
    if not selected:
        raise ValueError("A section range must cover at least one block.")
    return selected[0], selected[-1]


def _page_one_header_end(blocks: tuple[StructuredBlock, ...]) -> int:
    """Order of the first long body block on page 1, or ``-1`` when there is none."""
    for block in blocks:
        if block.page_number == 1 and len(block.text) >= _BODY_MIN_CHARS:
            return block.order
    return -1


def _typography_map(
    document: ParsedDocument,
) -> dict[tuple[int, int], BlockTypography]:
    return {
        (page_typography.page_number, block_typography.block_order): block_typography
        for page_typography in document.typography
        for block_typography in page_typography.blocks
    }


def _body_font_size(document: ParsedDocument) -> float:
    sizes = [
        block_typography.max_font_size
        for page_typography in document.typography
        for block_typography in page_typography.blocks
        if block_typography.max_font_size > 0.0
    ]
    return statistics.median(sizes) if sizes else 0.0
