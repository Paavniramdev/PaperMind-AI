"""Immutable document-level models bridging M1.3 parsing and M1.4 structure.

These value objects are plain Python data: no PyMuPDF type is exposed here, and
the module imports nothing from the PDF-processing layer. That keeps the pure
structure layer (``structure.py``, ``metadata.py``) free of any extraction
dependency and lets the parser hand it a fully typed result.

The M1.1 contracts (``BlockGeometry``, ``LayoutBlock``, ``PageLayout``,
``DocumentMetadata``) are reused unchanged; nothing in this module widens or
breaks them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.core.ingestion.layout import BlockRole
from app.core.ingestion.models import (
    COLUMN_VALUES,
    BlockGeometry,
    Column,
    DocumentMetadata,
    PageLayout,
)


@dataclass(frozen=True, slots=True)
class BlockTypography:
    """Aggregated typography of one reading-ordered block on a page.

    Font sizes are measured from the block's text spans. ``block_order`` matches
    the ``LayoutBlock.order`` of the corresponding block so the two records are
    aligned without relying on geometry equality.

    ``is_bold`` keeps its M1.4 meaning: true when *any* span in the block carries
    the bold flag. ``bold_ratio`` is the fraction of the block's span characters
    that are bold and is used as the stronger heading signal, so a single bold
    span cannot promote a whole paragraph to a heading.
    """

    block_order: int
    text: str
    max_font_size: float
    min_font_size: float
    is_bold: bool
    bold_ratio: float
    font_names: tuple[str, ...]
    geometry: BlockGeometry

    def __post_init__(self) -> None:
        object.__setattr__(self, "font_names", tuple(self.font_names))
        if self.block_order < 0:
            raise ValueError(f"block_order must not be negative: {self.block_order}.")
        if not self.text.strip():
            raise ValueError("Typography blocks must contain non-whitespace text.")
        if not math.isfinite(self.max_font_size) or not math.isfinite(self.min_font_size):
            raise ValueError(
                f"Font sizes must be finite: max={self.max_font_size}, min={self.min_font_size}."
            )
        if self.min_font_size < 0.0 or self.max_font_size < self.min_font_size:
            raise ValueError(
                f"Font sizes must satisfy 0 <= min <= max: "
                f"min={self.min_font_size}, max={self.max_font_size}."
            )
        if not math.isfinite(self.bold_ratio) or not 0.0 <= self.bold_ratio <= 1.0:
            raise ValueError(f"bold_ratio must be within [0, 1]: {self.bold_ratio}.")


@dataclass(frozen=True, slots=True)
class PageTypography:
    """Typography of one page, aligned block-for-block with its ``PageLayout``."""

    page_number: int
    blocks: tuple[BlockTypography, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "blocks", tuple(self.blocks))
        if self.page_number < 1:
            raise ValueError(f"Page numbers are 1-based: {self.page_number}.")
        expected_order = list(range(len(self.blocks)))
        if [block.block_order for block in self.blocks] != expected_order:
            raise ValueError("Typography blocks must be ordered by contiguous block_order.")


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    """The complete M1.3 parse result: pages, typography and per-block roles.

    ``block_roles[page][order]`` gives the intermediate layout role of the block
    at the same position in ``pages[page].blocks``, so downstream stages can tell
    body content apart from footer, margin or ambiguous candidates without the
    M1.1 contract having to carry role information.
    """

    source_name: str
    pages: tuple[PageLayout, ...]
    typography: tuple[PageTypography, ...]
    block_roles: tuple[tuple[BlockRole, ...], ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "pages", tuple(self.pages))
        object.__setattr__(self, "typography", tuple(self.typography))
        object.__setattr__(self, "block_roles", tuple(tuple(roles) for roles in self.block_roles))
        if not self.source_name:
            raise ValueError("source_name must not be empty.")
        if len(self.typography) != len(self.pages):
            raise ValueError(
                f"typography pages ({len(self.typography)}) must match pages ({len(self.pages)})."
            )
        if len(self.block_roles) != len(self.pages):
            raise ValueError(
                f"role pages ({len(self.block_roles)}) must match pages ({len(self.pages)})."
            )
        for index, page in enumerate(self.pages):
            block_count = len(page.blocks)
            if len(self.typography[index].blocks) != block_count:
                raise ValueError(
                    f"typography block count on page {page.page_number} does not match blocks."
                )
            if len(self.block_roles[index]) != block_count:
                raise ValueError(f"role count on page {page.page_number} does not match blocks.")


@dataclass(frozen=True, slots=True)
class Section:
    """One contiguous, non-overlapping section of the assembled document text."""

    title: str
    level: int
    start_page: int
    end_page: int
    char_start: int
    char_end: int

    def __post_init__(self) -> None:
        if self.level < 1:
            raise ValueError(f"Section level must be >= 1: {self.level}.")
        if self.start_page < 1 or self.end_page < self.start_page:
            raise ValueError(
                f"Section page range must satisfy 1 <= start <= end: "
                f"{self.start_page}..{self.end_page}."
            )
        if self.char_start < 0 or self.char_end <= self.char_start:
            raise ValueError(
                f"Section char range must satisfy 0 <= start < end: "
                f"{self.char_start}..{self.char_end}."
            )


@dataclass(frozen=True, slots=True)
class StructuredBlock:
    """A reading-ordered block with its role and half-open document-text range.

    ``order`` is **page-local**, matching ``LayoutBlock.order``; ``(page_number,
    order)`` is the canonical block identity and join key across parsing,
    typography, roles and structure. ``section_index`` is the index into
    ``DocumentStructure.sections`` of the section this block belongs to, and
    ``is_heading`` flags the blocks detected as section headings, so downstream
    stages never have to re-infer either by matching text or offsets.
    """

    page_number: int
    order: int
    role: BlockRole
    column: Column
    char_start: int
    char_end: int
    text: str
    geometry: BlockGeometry
    is_heading: bool
    section_index: int

    def __post_init__(self) -> None:
        if self.page_number < 1:
            raise ValueError(f"Page numbers are 1-based: {self.page_number}.")
        if self.order < 0:
            raise ValueError(f"Block order must not be negative: {self.order}.")
        if self.column not in COLUMN_VALUES:
            raise ValueError(f"Unknown column {self.column!r}; expected one of {COLUMN_VALUES}.")
        if self.char_start < 0 or self.char_end < self.char_start:
            raise ValueError(
                f"Block char range must satisfy 0 <= start <= end: "
                f"{self.char_start}..{self.char_end}."
            )
        if self.char_end - self.char_start != len(self.text):
            raise ValueError(
                "Block char range must equal len(text): "
                f"{self.char_end - self.char_start} != {len(self.text)}."
            )
        if self.section_index < 0:
            raise ValueError(f"section_index must not be negative: {self.section_index}.")


@dataclass(frozen=True, slots=True)
class DocumentStructure:
    """The M1.4 output: metadata, assembled text, role-carrying blocks, sections.

    Invariants enforced here are the ones M1.5 relies on: block ranges are
    ascending and non-overlapping, and the sections tile the whole text with no
    gaps and no overlaps, so ``char_start``/``char_end`` always index the exact
    assembled document text.
    """

    metadata: DocumentMetadata
    text: str
    blocks: tuple[StructuredBlock, ...]
    sections: tuple[Section, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "blocks", tuple(self.blocks))
        object.__setattr__(self, "sections", tuple(self.sections))

        previous_end = 0
        for block in self.blocks:
            if block.char_start < previous_end:
                raise ValueError("Structured block ranges must be ascending and non-overlapping.")
            if block.char_end > len(self.text):
                raise ValueError("Structured block range exceeds the assembled document text.")
            previous_end = block.char_end

        if not self.text:
            if self.sections:
                raise ValueError("An empty document must have no sections.")
            return

        if not self.sections:
            raise ValueError("A non-empty document must be covered by at least one section.")
        if self.sections[0].char_start != 0:
            raise ValueError("The first section must start at offset 0.")
        if self.sections[-1].char_end != len(self.text):
            raise ValueError("The last section must end at len(text).")
        for earlier, later in zip(self.sections, self.sections[1:], strict=False):
            if earlier.char_end != later.char_start:
                raise ValueError("Sections must be contiguous with no gaps or overlaps.")

        previous_section = 0
        for block in self.blocks:
            if not 0 <= block.section_index < len(self.sections):
                raise ValueError(
                    f"block section_index {block.section_index} is out of range for "
                    f"{len(self.sections)} sections."
                )
            if block.section_index < previous_section:
                raise ValueError("block section_index values must be non-decreasing.")
            section = self.sections[block.section_index]
            if block.char_start < section.char_start or block.char_end > section.char_end:
                raise ValueError("A block range must lie within its section's range.")
            previous_section = block.section_index
