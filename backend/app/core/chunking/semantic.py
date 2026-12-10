"""Deterministic, structure-aware chunk planning (M1.5).

Turns the M1.4 :class:`~app.core.ingestion.document.DocumentStructure` into the
final M1 deliverable: an ordered tuple of :class:`~app.core.chunking.models.Chunk`
objects. Every chunk is a contiguous slice of exactly one section on exactly one
page, so it carries a single ``page_number`` and a single normalized ``bbox``, and
its half-open ``[char_start, char_end)`` offsets index the parent section text with
``char_end - char_start == len(text)``.

Hard requirements (``M1_ARCHITECTURE.md`` D6 / OD-1):
- a chunk never crosses a section boundary;
- a chunk never crosses a page boundary;
- overlap is bounded and confined to a single ``(section_index, page_number)``
  scope, so it never carries text from another page or section.

The module is pure and framework-free: no PyMuPDF, no web framework, and no
randomness. Chunk ids come from the injected ``chunk_id_factory`` and ``paper_id``
is passed through unchanged (``M1_ARCHITECTURE.md`` section 1.4).
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterator

from app.core.chunking.config import DEFAULT_CHUNKING_LIMITS, ChunkingLimits
from app.core.chunking.models import Chunk
from app.core.ingestion.document import DocumentStructure, StructuredBlock

_EXCLUDED_ROLES = frozenset({"footer_candidate", "margin_candidate"})
"""Roles preserved on the structure but excluded from default retrieval chunks."""

_CLOSERS = "\"')]\u201d\u2019\u00bb"
"""Opening/closing marks that may follow a terminator before whitespace."""

_ABBREVIATIONS = frozenset(
    {
        "e.g",
        "i.e",
        "etc",
        "et al",
        "vs",
        "cf",
        "fig",
        "figs",
        "eq",
        "eqs",
        "sec",
        "ref",
        "refs",
        "no",
        "dr",
        "mr",
        "ms",
        "al",
    }
)
"""Fixed, deterministic token set whose trailing period does not end a sentence."""


def chunk_document(
    structure: DocumentStructure,
    *,
    paper_id: str,
    limits: ChunkingLimits = DEFAULT_CHUNKING_LIMITS,
    chunk_id_factory: Callable[[], str],
) -> tuple[Chunk, ...]:
    """Plan deterministic, section- and page-bounded chunks over ``structure``.

    Chunks are emitted in document reading order. ``chunk_id_factory`` supplies each
    id (the caller injects ``lambda: "c_" + uuid4().hex`` in production and a
    deterministic counter in tests); no id is generated here.
    """
    if not structure.text:
        return ()

    chunks: list[Chunk] = []
    for section_index, run in _iter_runs(structure):
        section = structure.sections[section_index]
        region_start = run[0].char_start
        region_end = run[-1].char_end
        region_text = structure.text[region_start:region_end]
        base = region_start - section.char_start

        for local_start, local_end in _split_region(region_text, limits):
            doc_start = region_start + local_start
            doc_end = region_start + local_end
            chunks.append(
                Chunk(
                    chunk_id=chunk_id_factory(),
                    paper_id=paper_id,
                    section_title=section.title,
                    page_number=run[0].page_number,
                    bbox=_union_bbox(_contributing_blocks(run, doc_start, doc_end)),
                    char_start=base + local_start,
                    char_end=base + local_end,
                    text=region_text[local_start:local_end],
                )
            )
    return tuple(chunks)


def _iter_runs(
    structure: DocumentStructure,
) -> Iterator[tuple[int, tuple[StructuredBlock, ...]]]:
    """Yield ``(section_index, run)`` for each maximal chunk-eligible block run.

    A run is a maximal sequence of *consecutive* structure blocks that share one
    ``(section_index, page_number)`` scope and contain no role-excluded block. Its
    blocks are therefore contiguous in the assembled text, so the slice
    ``text[run[0].char_start:run[-1].char_end]`` equals their joined text.
    """
    current_section = -1
    current_page = -1
    current_run: list[StructuredBlock] = []

    for block in structure.blocks:
        if block.role in _EXCLUDED_ROLES:
            if current_run:
                yield current_section, tuple(current_run)
                current_run = []
            current_page = -1
            continue

        if block.section_index != current_section or block.page_number != current_page:
            if current_run:
                yield current_section, tuple(current_run)
                current_run = []
            current_section = block.section_index
            current_page = block.page_number
        current_run.append(block)

    if current_run:
        yield current_section, tuple(current_run)


def _split_region(text: str, limits: ChunkingLimits) -> list[tuple[int, int]]:
    """Split one contiguous region into budget-bounded, sentence-snapped spans."""
    length = len(text)
    if length == 0:
        return []

    boundaries = _sentence_boundaries(text, limits.sentence_terminators)
    spans: list[tuple[int, int]] = []
    start = 0
    while start < length:
        budget_end = min(start + limits.max_chunk_chars, length)
        if budget_end >= length:
            end = length
        else:
            end = _latest_boundary(boundaries, start, budget_end)
            if end <= start:
                end = _latest_whitespace(text, start, budget_end)
            if end <= start:
                end = budget_end
        spans.append((start, end))
        if end >= length:
            break
        candidate = max(0, end - limits.overlap_chars)
        snapped = _first_boundary(boundaries, candidate, end)
        start = snapped if (snapped is not None and snapped > start) else end

    return _merge_short_tail(spans, length, limits.min_chunk_chars, limits.max_chunk_chars)


def _merge_short_tail(
    spans: list[tuple[int, int]],
    length: int,
    min_chars: int,
    max_chars: int,
) -> list[tuple[int, int]]:
    """Merge a trailing span shorter than ``min_chars`` into its predecessor.

    ``max_chars`` is a strict maximum: the merge is only applied when the
    combined span stays within it. When it would not, the trailing span is kept
    as its own span so no text is discarded and no offsets shift.
    """
    if len(spans) >= 2 and length - spans[-1][0] < min_chars and length - spans[-2][0] <= max_chars:
        return [*spans[:-2], (spans[-2][0], length)]
    return spans


def _sentence_boundaries(text: str, terminators: str) -> list[int]:
    """Return ascending cut positions right after each sentence terminator run.

    A boundary is the index immediately after a terminator run (and any closing
    quote/bracket) when it is followed by whitespace or end-of-text. Abbreviation
    periods (``e.g.``, ``et al.``) and decimal/version periods (``2.1``, ``3.14``)
    do not end a sentence.
    """
    boundaries: list[int] = []
    size = len(text)
    index = 0
    while index < size:
        if text[index] not in terminators:
            index += 1
            continue
        run_start = index
        while index < size and text[index] in terminators:
            index += 1
        if text[run_start] == "." and _is_protected_period(text, run_start):
            continue
        after = index
        while after < size and text[after] in _CLOSERS:
            after += 1
        if after == size or text[after].isspace():
            boundaries.append(after)
            index = after
    return boundaries


def _is_protected_period(text: str, index: int) -> bool:
    """True when the period at ``index`` is an abbreviation or a decimal point."""
    before = text[index - 1] if index > 0 else ""
    after = text[index + 1] if index + 1 < len(text) else ""
    if before.isdigit() and after.isdigit():
        return True
    scan = index - 1
    while scan >= 0 and (text[scan].isalpha() or text[scan] == "."):
        scan -= 1
    word = text[scan + 1 : index].lower().strip(".")
    return word in _ABBREVIATIONS


def _latest_boundary(boundaries: list[int], start: int, end: int) -> int:
    """Latest sentence boundary in ``(start, end]``, or ``0`` when none exists."""
    position = bisect_right(boundaries, end) - 1
    if position >= 0 and boundaries[position] > start:
        return boundaries[position]
    return 0


def _first_boundary(boundaries: list[int], low: int, high: int) -> int | None:
    """First sentence boundary in ``[low, high]``, or ``None`` when none exists."""
    position = bisect_left(boundaries, low)
    if position < len(boundaries) and boundaries[position] <= high:
        return boundaries[position]
    return None


def _latest_whitespace(text: str, start: int, end: int) -> int:
    """Latest cut position in ``(start, end]`` whose preceding character is blank."""
    for cut in range(end, start, -1):
        if text[cut - 1].isspace():
            return cut
    return 0


def _contributing_blocks(
    run: tuple[StructuredBlock, ...],
    doc_start: int,
    doc_end: int,
) -> list[StructuredBlock]:
    """The run's blocks overlapping ``[doc_start, doc_end)`` (never empty)."""
    selected = [block for block in run if block.char_start < doc_end and block.char_end > doc_start]
    if selected:
        return selected
    for block in run:
        if block.char_start <= doc_start:
            return [block]
    return [run[0]]


def _union_bbox(blocks: list[StructuredBlock]) -> tuple[float, float, float, float]:
    """Normalized union of ``blocks`` geometry, clipped component-wise to ``[0, 1]``."""
    nx0 = min(block.geometry.nx0 for block in blocks)
    ny0 = min(block.geometry.ny0 for block in blocks)
    nx1 = max(block.geometry.nx1 for block in blocks)
    ny1 = max(block.geometry.ny1 for block in blocks)
    return (
        min(1.0, max(0.0, nx0)),
        min(1.0, max(0.0, ny0)),
        min(1.0, max(0.0, nx1)),
        min(1.0, max(0.0, ny1)),
    )
