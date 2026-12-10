"""Deterministic region classification and reading-order reconstruction.

This module contains no PDF-library types or I/O. Intermediate roles retain
uncertainty and footer information even though the M1.1 ``LayoutBlock`` contract
does not expose dedicated fields for either.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import Literal

from app.core.ingestion.models import BlockGeometry, Column

BlockRole = Literal[
    "ordinary_text",
    "spanning",
    "ambiguous",
    "margin_candidate",
    "footer_candidate",
]
RegionKind = Literal["single_column", "two_column", "insufficient_evidence"]
PageLayoutKind = Literal["single_column", "two_column", "mixed_layout", "insufficient_evidence"]

_FOOTER_NUMBER = re.compile(r"^\d{1,4}$")
_SPAN_WIDTH_RATIO = 0.70
_SPAN_CENTER_LEFT = 0.40
_SPAN_CENTER_RIGHT = 0.60
_GUTTER_LEFT = 0.45
_GUTTER_RIGHT = 0.55
_PROSE_ANCHOR_MIN_CHARS = 25
_MIN_PAIR_OVERLAP = 0.25
_MIN_REGION_COVERAGE = 0.18
_MIN_FIGURE_LABEL_COVERAGE = 0.25
_MIN_FIGURE_SUPPORT_BLOCKS = 4


@dataclass(frozen=True, slots=True)
class ExtractedTextBlock:
    """Plain-Python text block extracted from one page."""

    source_index: int
    text: str
    geometry: BlockGeometry

    def __post_init__(self) -> None:
        if self.source_index < 0:
            raise ValueError(f"source_index must not be negative: {self.source_index}.")
        if not self.text.strip():
            raise ValueError("Extracted text blocks must contain non-whitespace text.")


@dataclass(frozen=True, slots=True)
class ClassifiedBlock:
    """A retained text block with its intermediate role and emitted column."""

    source: ExtractedTextBlock
    role: BlockRole
    column: Column
    region_index: int


@dataclass(frozen=True, slots=True)
class LayoutRegion:
    """One vertical region between spanning blocks, in final local reading order."""

    index: int
    kind: RegionKind
    blocks: tuple[ClassifiedBlock, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "blocks", tuple(self.blocks))
        if self.index < 0:
            raise ValueError(f"Region index must not be negative: {self.index}.")


@dataclass(frozen=True, slots=True)
class PageLayoutAnalysis:
    """Ordered page analysis, including intermediate roles and region decisions."""

    layout_kind: PageLayoutKind
    regions: tuple[LayoutRegion, ...]
    ordered_blocks: tuple[ClassifiedBlock, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "regions", tuple(self.regions))
        object.__setattr__(self, "ordered_blocks", tuple(self.ordered_blocks))


@dataclass(frozen=True, slots=True)
class _Candidate:
    source: ExtractedTextBlock
    role: BlockRole
    column: Column


def is_footer_candidate(block: ExtractedTextBlock) -> bool:
    """Identify a short page-bottom label without discarding it."""
    geometry = block.geometry
    if geometry.ny0 < 0.88 or len(block.text.strip()) > 20:
        return False

    compact = block.text.strip()
    if _FOOTER_NUMBER.fullmatch(compact):
        return True

    center_x = (geometry.nx0 + geometry.nx1) / 2.0
    return abs(center_x - 0.5) <= 0.08 and len(compact) <= 10


def _is_vertical_margin_candidate(block: ExtractedTextBlock) -> bool:
    """Separate narrow, tall margin text from the prose columns."""
    geometry = block.geometry
    width = geometry.nx1 - geometry.nx0
    height = geometry.ny1 - geometry.ny0
    return (
        width <= 0.08
        and height >= 0.20
        and height >= width * 3.0
        and len(block.text) <= 100
        and (geometry.nx1 <= 0.08 or geometry.nx0 >= 0.92)
    )


def _classify(block: ExtractedTextBlock) -> _Candidate:
    geometry = block.geometry
    if is_footer_candidate(block):
        return _Candidate(block, "footer_candidate", "single")
    if _is_vertical_margin_candidate(block):
        return _Candidate(block, "margin_candidate", "single")

    width = geometry.nx1 - geometry.nx0
    crosses_centerline = geometry.nx0 < _SPAN_CENTER_LEFT and geometry.nx1 > _SPAN_CENTER_RIGHT
    if width > _SPAN_WIDTH_RATIO or crosses_centerline:
        return _Candidate(block, "spanning", "spanning")

    in_gutter = geometry.nx0 >= _GUTTER_LEFT and geometry.nx1 <= _GUTTER_RIGHT
    crosses_gutter = geometry.nx0 < _GUTTER_LEFT and geometry.nx1 > _GUTTER_RIGHT
    if in_gutter or crosses_gutter:
        return _Candidate(block, "ambiguous", "single")

    if geometry.nx1 <= _GUTTER_RIGHT:
        return _Candidate(block, "ordinary_text", "left")
    if geometry.nx0 >= _GUTTER_LEFT:
        return _Candidate(block, "ordinary_text", "right")
    return _Candidate(block, "ambiguous", "single")


def _block_key(block: _Candidate) -> tuple[float, float, int]:
    geometry = block.source.geometry
    return geometry.ny0, geometry.nx0, block.source.source_index


def _span_key(block: _Candidate) -> tuple[float, int]:
    """Order spanning blocks by vertical center, not by top edge.

    ``bisect_right`` over the region boundaries requires the spans' centers to be
    ascending. Sorting by ``ny0`` does not guarantee that when two full-width
    blocks overlap vertically, so the center is the primary key here.
    """
    geometry = block.source.geometry
    return (geometry.ny0 + geometry.ny1) / 2.0, block.source.source_index


def _vertical_overlap(
    first: ExtractedTextBlock, second: ExtractedTextBlock
) -> tuple[float, float] | None:
    first_geometry = first.geometry
    second_geometry = second.geometry
    overlap_start = max(first_geometry.ny0, second_geometry.ny0)
    overlap_end = min(first_geometry.ny1, second_geometry.ny1)
    shorter_height = min(
        first_geometry.ny1 - first_geometry.ny0,
        second_geometry.ny1 - second_geometry.ny0,
    )
    if shorter_height <= 0.0 or overlap_end <= overlap_start:
        return None
    if (overlap_end - overlap_start) / shorter_height < _MIN_PAIR_OVERLAP:
        return None
    return overlap_start, overlap_end


def _evidence_extent(intervals: list[tuple[float, float]]) -> float:
    if not intervals:
        return 0.0
    return max(end for _, end in intervals) - min(start for start, _ in intervals)


def _paired_evidence(
    anchors: list[_Candidate], supports: list[_Candidate]
) -> tuple[set[int], set[int], list[tuple[float, float]]]:
    paired_anchors: set[int] = set()
    paired_supports: set[int] = set()
    intervals: list[tuple[float, float]] = []

    for anchor in anchors:
        if len(anchor.source.text.strip()) < _PROSE_ANCHOR_MIN_CHARS:
            continue
        for support in supports:
            overlap = _vertical_overlap(anchor.source, support.source)
            if overlap is not None:
                paired_anchors.add(anchor.source.source_index)
                paired_supports.add(support.source.source_index)
                intervals.append(overlap)

    return paired_anchors, paired_supports, intervals


def _has_two_column_evidence(blocks: list[_Candidate], region_height: float) -> bool:
    left = [block for block in blocks if block.column == "left"]
    right = [block for block in blocks if block.column == "right"]
    if not left or not right or region_height <= 0.0:
        return False

    left_anchors, paired_right, left_intervals = _paired_evidence(left, right)
    right_anchors, paired_left, right_intervals = _paired_evidence(right, left)
    ordinary_coverage = _evidence_extent(left_intervals + right_intervals)
    if (
        len(left_anchors) >= 2
        and len(right_anchors) >= 2
        and len(paired_left) >= 2
        and len(paired_right) >= 2
        and ordinary_coverage / region_height >= _MIN_REGION_COVERAGE
    ):
        return True

    left_figure_coverage = _evidence_extent(left_intervals)
    if (
        len(left_anchors) >= 2
        and len(paired_right) >= _MIN_FIGURE_SUPPORT_BLOCKS
        and left_figure_coverage / region_height >= _MIN_FIGURE_LABEL_COVERAGE
    ):
        return True

    right_figure_coverage = _evidence_extent(right_intervals)
    return (
        len(right_anchors) >= 2
        and len(paired_left) >= _MIN_FIGURE_SUPPORT_BLOCKS
        and right_figure_coverage / region_height >= _MIN_FIGURE_LABEL_COVERAGE
    )


def _classify_region(blocks: list[_Candidate], region_height: float) -> RegionKind:
    if not blocks:
        return "insufficient_evidence"
    left_count = sum(block.column == "left" for block in blocks)
    right_count = sum(block.column == "right" for block in blocks)

    if _has_two_column_evidence(blocks, region_height):
        return "two_column"
    if left_count == 0 or right_count == 0:
        return "single_column" if len(blocks) >= 2 else "insufficient_evidence"
    return "insufficient_evidence"


def _as_classified(
    block: _Candidate, region_index: int, *, column: Column | None = None
) -> ClassifiedBlock:
    return ClassifiedBlock(
        source=block.source,
        role=block.role,
        column=block.column if column is None else column,
        region_index=region_index,
    )


def _leading_preamble(blocks: list[_Candidate]) -> list[_Candidate]:
    """Keep a paired short top-row (for example, author affiliations) row-wise."""
    body_blocks = [block for block in blocks if len(block.source.text.strip()) >= 80]
    if not body_blocks:
        return []

    first_body_center = min(
        (block.source.geometry.ny0 + block.source.geometry.ny1) / 2.0 for block in body_blocks
    )
    short_blocks = [
        block
        for block in blocks
        if block.column in ("left", "right")
        and len(block.source.text.strip()) < 80
        and (block.source.geometry.ny0 + block.source.geometry.ny1) / 2.0 < first_body_center
    ]
    left_short = [block for block in short_blocks if block.column == "left"]
    right_short = [block for block in short_blocks if block.column == "right"]
    if not any(
        _vertical_overlap(left.source, right.source) is not None
        for left in left_short
        for right in right_short
    ):
        return []
    return sorted(short_blocks, key=_block_key)


def _order_region(
    blocks: list[_Candidate],
    region_index: int,
    region_kind: RegionKind,
) -> tuple[ClassifiedBlock, ...]:
    if region_kind != "two_column":
        return tuple(
            _as_classified(block, region_index, column="single")
            for block in sorted(blocks, key=_block_key)
        )

    preamble = _leading_preamble(blocks)
    preamble_indices = {block.source.source_index for block in preamble}
    left_stream: list[tuple[_Candidate, Column]] = []
    right_stream: list[tuple[_Candidate, Column]] = []
    for block in blocks:
        if block.source.source_index in preamble_indices:
            continue
        if block.column == "left":
            left_stream.append((block, "left"))
        elif block.column == "right":
            right_stream.append((block, "right"))
        else:
            midpoint = (block.source.geometry.nx0 + block.source.geometry.nx1) / 2.0
            if midpoint < 0.5:
                left_stream.append((block, "left"))
            else:
                right_stream.append((block, "right"))

    left_stream.sort(key=lambda item: _block_key(item[0]))
    right_stream.sort(key=lambda item: _block_key(item[0]))
    return tuple(
        [
            *(_as_classified(block, region_index) for block in preamble),
            *(_as_classified(block, region_index, column=column) for block, column in left_stream),
            *(_as_classified(block, region_index, column=column) for block, column in right_stream),
        ]
    )


def analyze_page_layout(
    blocks: tuple[ExtractedTextBlock, ...] | list[ExtractedTextBlock],
) -> PageLayoutAnalysis:
    """Classify page regions and produce deterministic reading order.

    Spanning blocks partition content by vertical center. Column order is enabled
    only for regions with repeated, vertically distributed evidence; uncertain
    regions retain every block in top-to-bottom geometric order.
    """
    candidates = [_classify(block) for block in blocks]
    spanning = sorted(
        (block for block in candidates if block.role == "spanning"),
        key=_span_key,
    )
    footers = sorted(
        (block for block in candidates if block.role == "footer_candidate"),
        key=_block_key,
    )
    margins = sorted(
        (block for block in candidates if block.role == "margin_candidate"),
        key=_block_key,
    )
    active = [
        block
        for block in candidates
        if block.role not in ("spanning", "margin_candidate", "footer_candidate")
    ]
    span_centers = [
        (block.source.geometry.ny0 + block.source.geometry.ny1) / 2.0 for block in spanning
    ]
    grouped: list[list[_Candidate]] = [[] for _ in range(len(spanning) + 1)]
    for block in active:
        geometry = block.source.geometry
        center_y = (geometry.ny0 + geometry.ny1) / 2.0
        grouped[bisect_right(span_centers, center_y)].append(block)

    regions: list[LayoutRegion] = []
    ordered: list[ClassifiedBlock] = []
    for region_index, region_blocks in enumerate(grouped):
        top = span_centers[region_index - 1] if region_index > 0 else 0.0
        bottom = span_centers[region_index] if region_index < len(span_centers) else 1.0
        if bottom <= top:
            region_height = max(
                (block.source.geometry.ny1 - block.source.geometry.ny0 for block in region_blocks),
                default=0.0,
            )
        else:
            region_height = bottom - top

        kind = _classify_region(region_blocks, region_height)
        region_order = _order_region(region_blocks, region_index, kind)
        regions.append(LayoutRegion(region_index, kind, region_order))
        ordered.extend(region_order)

        if region_index < len(spanning):
            span = spanning[region_index]
            ordered.append(_as_classified(span, region_index, column="spanning"))

    ordered.extend(_as_classified(margin, -1, column="single") for margin in margins)
    ordered.extend(_as_classified(footer, -1, column="single") for footer in footers)

    region_kinds = [region.kind for region in regions if region.blocks]
    if "two_column" in region_kinds:
        layout_kind: PageLayoutKind = (
            "two_column" if all(kind == "two_column" for kind in region_kinds) else "mixed_layout"
        )
    elif "single_column" in region_kinds:
        layout_kind = "single_column"
    elif spanning:
        layout_kind = "single_column"
    else:
        layout_kind = "insufficient_evidence"

    return PageLayoutAnalysis(
        layout_kind=layout_kind,
        regions=tuple(regions),
        ordered_blocks=tuple(ordered),
    )
