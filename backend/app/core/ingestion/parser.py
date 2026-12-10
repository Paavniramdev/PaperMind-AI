"""Validated PDF text extraction and immutable page-layout construction."""

from __future__ import annotations

import math
from typing import NamedTuple

import pymupdf

from app.core.ingestion.document import (
    BlockTypography,
    PageTypography,
    ParsedDocument,
)
from app.core.ingestion.exceptions import (
    CorruptPDFException,
    EncryptedPDFException,
)
from app.core.ingestion.layout import (
    BlockRole,
    ExtractedTextBlock,
    analyze_page_layout,
)
from app.core.ingestion.models import BlockGeometry, LayoutBlock, PageLayout
from app.core.ingestion.validator import ValidationReport

_OPEN_ERRORS: tuple[type[Exception], ...] = (RuntimeError, ValueError)
_SPARSE_PAGE_CHAR_THRESHOLD = 50
_BOLD_FLAG = 1 << 4
"""PyMuPDF span ``flags`` bit that marks bold text (see the span flags table)."""

_DEFAULT_TYPOGRAPHY: tuple[float, float, bool, float, tuple[str, ...]] = (0.0, 0.0, False, 0.0, ())


class _ParsedPage(NamedTuple):
    """One page's layout, typography and per-block roles, kept aligned."""

    layout: PageLayout
    typography: PageTypography
    roles: tuple[BlockRole, ...]


def _normalize_coordinate(value: float, origin: float, extent: float) -> float:
    """Normalize a page coordinate and clamp small/outside-page excursions."""
    return min(1.0, max(0.0, (value - origin) / extent))


def _extract_text_blocks(
    page: pymupdf.Page,
    *,
    page_number: int,
    source_name: str,
    page_x0: float,
    page_y0: float,
    page_width: float,
    page_height: float,
    rotation_matrix: pymupdf.Matrix,
) -> tuple[ExtractedTextBlock, ...]:
    """Extract non-empty text blocks with raw and normalized geometry."""
    try:
        raw_blocks = page.get_text("blocks")  # type: ignore[no-untyped-call]
    except _OPEN_ERRORS as exc:
        raise CorruptPDFException(
            f"{source_name!r} could not extract text from page {page_number}: {exc}"
        ) from exc

    extracted: list[ExtractedTextBlock] = []
    for raw_block in raw_blocks:
        if len(raw_block) < 7:
            raise CorruptPDFException(
                f"{source_name!r} returned a malformed text block on page {page_number}."
            )

        try:
            block_type = int(raw_block[6])
            if block_type != 0:
                continue
            raw_text = raw_block[4]
            if not isinstance(raw_text, str):
                raise ValueError("text block content is not a string")
            text = raw_text.strip()
            if not text:
                continue

            x0, y0, x1, y1 = (float(raw_block[index]) for index in range(4))
            source_index = int(raw_block[5])
            coordinates = (x0, y0, x1, y1)
            if not all(math.isfinite(value) for value in coordinates):
                raise ValueError("text block coordinates are not finite")

            display_rect = (
                pymupdf.Rect(  # type: ignore[no-untyped-call]
                    x0, y0, x1, y1
                )
                * rotation_matrix
            )
            geometry = BlockGeometry(
                x0=x0,
                y0=y0,
                x1=x1,
                y1=y1,
                nx0=_normalize_coordinate(display_rect.x0, page_x0, page_width),
                ny0=_normalize_coordinate(display_rect.y0, page_y0, page_height),
                nx1=_normalize_coordinate(display_rect.x1, page_x0, page_width),
                ny1=_normalize_coordinate(display_rect.y1, page_y0, page_height),
            )
            extracted.append(
                ExtractedTextBlock(
                    source_index=source_index,
                    text=text,
                    geometry=geometry,
                )
            )
        except (IndexError, OverflowError, TypeError, ValueError) as exc:
            raise CorruptPDFException(
                f"{source_name!r} returned invalid text-block data on page {page_number}: {exc}"
            ) from exc

    return tuple(extracted)


def _extract_block_typography(
    page: pymupdf.Page,
    *,
    page_number: int,
    source_name: str,
) -> dict[int, tuple[float, float, bool, float, tuple[str, ...]]]:
    """Aggregate span font sizes, bold coverage and font names per text block.

    Keyed by PyMuPDF block number, which matches the ``source_index`` the text
    extractor records, so the two extractions align without geometry matching.
    ``bold_ratio`` is the fraction of the block's span *characters* that carry
    the bold flag, which separates a genuinely bold heading from a block with a
    single incidental bold span.
    """
    try:
        raw_dict = page.get_text("dict")  # type: ignore[no-untyped-call]
    except _OPEN_ERRORS as exc:
        raise CorruptPDFException(
            f"{source_name!r} could not extract typography from page {page_number}: {exc}"
        ) from exc

    typography: dict[int, tuple[float, float, bool, float, tuple[str, ...]]] = {}
    for block in raw_dict.get("blocks", ()):
        if int(block.get("type", -1)) != 0:
            continue
        sizes: list[float] = []
        fonts: list[str] = []
        is_bold = False
        total_chars = 0
        bold_chars = 0
        for line in block.get("lines", ()):
            for span in line.get("spans", ()):
                span_text = span.get("text")
                char_count = len(span_text) if isinstance(span_text, str) else 0
                total_chars += char_count
                if int(span.get("flags", 0)) & _BOLD_FLAG:
                    is_bold = True
                    bold_chars += char_count
                try:
                    size = float(span.get("size", 0.0))
                except (TypeError, ValueError):
                    continue
                if math.isfinite(size):
                    sizes.append(size)
                font = span.get("font")
                if isinstance(font, str) and font and font not in fonts:
                    fonts.append(font)
        if not sizes:
            continue
        bold_ratio = bold_chars / total_chars if total_chars else 0.0
        typography[int(block["number"])] = (
            max(sizes),
            min(sizes),
            is_bold,
            bold_ratio,
            tuple(fonts),
        )
    return typography


def _parse_page(
    page: pymupdf.Page,
    *,
    page_index: int,
    report: ValidationReport,
) -> _ParsedPage:
    page_number = page_index + 1
    try:
        page_text_count = len(page.get_text())  # type: ignore[no-untyped-call]
        page_rect = page.rect
        page_x0 = float(page_rect.x0)
        page_y0 = float(page_rect.y0)
        page_width = float(page_rect.width)
        page_height = float(page_rect.height)
    except _OPEN_ERRORS as exc:
        raise CorruptPDFException(
            f"{report.source_name!r} could not read page {page_number}: {exc}"
        ) from exc

    if page_text_count != report.page_char_counts[page_index]:
        raise CorruptPDFException(
            f"{report.source_name!r} has a text-character count inconsistent with its "
            f"validation report on page {page_number}."
        )
    if (
        not all(math.isfinite(value) for value in (page_x0, page_y0, page_width, page_height))
        or page_width <= 0.0
        or page_height <= 0.0
    ):
        raise CorruptPDFException(
            f"{report.source_name!r} has invalid page dimensions on page {page_number}."
        )

    extracted = _extract_text_blocks(
        page,
        page_number=page_number,
        source_name=report.source_name,
        page_x0=page_x0,
        page_y0=page_y0,
        page_width=page_width,
        page_height=page_height,
        rotation_matrix=page.rotation_matrix,
    )
    typography_by_number = _extract_block_typography(
        page,
        page_number=page_number,
        source_name=report.source_name,
    )

    analysis = analyze_page_layout(extracted)
    ordered_blocks = tuple(
        LayoutBlock(
            order=order,
            text=block.source.text,
            geometry=block.source.geometry,
            column=block.column,
            page_number=page_number,
        )
        for order, block in enumerate(analysis.ordered_blocks)
    )
    typography_blocks = tuple(
        _build_block_typography(
            order,
            block.source,
            typography_by_number.get(block.source.source_index, _DEFAULT_TYPOGRAPHY),
        )
        for order, block in enumerate(analysis.ordered_blocks)
    )
    char_count = sum(len(block.text) for block in ordered_blocks)

    layout = PageLayout(
        page_number=page_number,
        width=page_width,
        height=page_height,
        blocks=ordered_blocks,
        char_count=char_count,
        is_sparse=char_count < _SPARSE_PAGE_CHAR_THRESHOLD,
    )
    typography = PageTypography(page_number=page_number, blocks=typography_blocks)
    roles = tuple(block.role for block in analysis.ordered_blocks)
    return _ParsedPage(layout=layout, typography=typography, roles=roles)


def _build_block_typography(
    order: int,
    extracted: ExtractedTextBlock,
    metrics: tuple[float, float, bool, float, tuple[str, ...]],
) -> BlockTypography:
    max_size, min_size, is_bold, bold_ratio, font_names = metrics
    return BlockTypography(
        block_order=order,
        text=extracted.text,
        max_font_size=max_size,
        min_font_size=min_size,
        is_bold=is_bold,
        bold_ratio=bold_ratio,
        font_names=font_names,
        geometry=extracted.geometry,
    )


def _parse_document(
    data: bytes,
    *,
    validation_report: ValidationReport,
) -> ParsedDocument:
    """Open the PDF once and produce pages, typography and per-block roles."""
    try:
        document = pymupdf.open(stream=data, filetype="pdf")  # type: ignore[no-untyped-call]
    except _OPEN_ERRORS as exc:
        raise CorruptPDFException(
            f"{validation_report.source_name!r} could not be parsed as a PDF: {exc}"
        ) from exc

    try:
        if document.needs_pass:
            raise EncryptedPDFException(f"{validation_report.source_name!r} is password-protected.")
        if document.page_count != validation_report.page_count:
            raise CorruptPDFException(
                f"{validation_report.source_name!r} has a page count inconsistent with its "
                "validation report."
            )

        parsed_pages = tuple(
            _parse_page(
                document.load_page(index),  # type: ignore[no-untyped-call]
                page_index=index,
                report=validation_report,
            )
            for index in range(document.page_count)
        )
    finally:
        document.close()  # type: ignore[no-untyped-call]

    return ParsedDocument(
        source_name=validation_report.source_name,
        pages=tuple(parsed.layout for parsed in parsed_pages),
        typography=tuple(parsed.typography for parsed in parsed_pages),
        block_roles=tuple(parsed.roles for parsed in parsed_pages),
    )


def parse_pdf_bytes(
    data: bytes,
    *,
    validation_report: ValidationReport,
) -> tuple[PageLayout, ...]:
    """Parse validated PDF bytes into immutable page layouts.

    The supplied report's page count and per-page default text counts are checked
    against the current bytes. The report has no content digest, so it cannot
    establish byte-for-byte identity when a substituted PDF has matching counts.
    """
    return _parse_document(data, validation_report=validation_report).pages


def parse_document(
    data: bytes,
    *,
    validation_report: ValidationReport,
) -> ParsedDocument:
    """Parse validated PDF bytes into a ``ParsedDocument`` (pages + typography + roles).

    Uses the same single-open, single-validation path as ``parse_pdf_bytes`` so a
    document is never read twice.
    """
    return _parse_document(data, validation_report=validation_report)
