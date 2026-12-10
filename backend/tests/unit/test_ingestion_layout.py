"""Focused tests for deterministic PDF layout analysis and parsing."""

from __future__ import annotations

from collections import Counter

import pymupdf
import pytest

from app.core.ingestion.exceptions import CorruptPDFException
from app.core.ingestion.layout import (
    ExtractedTextBlock,
    PageLayoutAnalysis,
    analyze_page_layout,
    is_footer_candidate,
)
from app.core.ingestion.models import BlockGeometry
from app.core.ingestion.parser import parse_pdf_bytes
from app.core.ingestion.validator import validate_pdf_bytes
from tests.fixtures import pdf_factory

PAGE_WIDTH = 612.0
PAGE_HEIGHT = 792.0


def make_block(
    source_index: int,
    text: str,
    bbox: tuple[float, float, float, float],
) -> ExtractedTextBlock:
    """Build an immutable block from normalized page-relative coordinates."""
    nx0, ny0, nx1, ny1 = bbox
    return ExtractedTextBlock(
        source_index=source_index,
        text=text,
        geometry=BlockGeometry(
            x0=nx0 * PAGE_WIDTH,
            y0=ny0 * PAGE_HEIGHT,
            x1=nx1 * PAGE_WIDTH,
            y1=ny1 * PAGE_HEIGHT,
            nx0=nx0,
            ny0=ny0,
            nx1=nx1,
            ny1=ny1,
        ),
    )


def make_two_column_blocks() -> list[ExtractedTextBlock]:
    """A spanning title, paired body prose, and a spanning caption."""
    blocks = [make_block(0, "Full-width title", (0.1, 0.02, 0.9, 0.06))]
    for row, top in enumerate((0.12, 0.28, 0.44)):
        blocks.append(
            make_block(
                row + 1,
                f"Left paragraph {row} contains enough prose to anchor this column.",
                (0.1, top, 0.44, top + 0.1),
            )
        )
        blocks.append(
            make_block(
                row + 4,
                f"Right paragraph {row} contains enough prose to anchor this column.",
                (0.56, top, 0.9, top + 0.1),
            )
        )
    blocks.append(make_block(7, "Full-width figure caption", (0.1, 0.72, 0.9, 0.76)))
    blocks.append(make_block(8, "Full-width conclusion", (0.1, 0.82, 0.9, 0.87)))
    return blocks


def assert_all_text_preserved(source: list[ExtractedTextBlock], result: PageLayoutAnalysis) -> None:
    """Check every non-empty input block occurs once in the ordered output."""
    assert Counter(block.source.text for block in result.ordered_blocks) == Counter(
        block.text for block in source
    )


class TestSingleColumnAndInsufficientEvidence:
    """Single-column pages and local multi-object layouts should not force columns."""

    def test_single_column_spans_remain_top_to_bottom(self) -> None:
        blocks = [
            make_block(2, "Body paragraph below", (0.1, 0.4, 0.9, 0.48)),
            make_block(0, "Full-width heading", (0.1, 0.1, 0.9, 0.14)),
            make_block(1, "Equation fragment", (0.2, 0.25, 0.38, 0.28)),
            make_block(3, "Another body paragraph", (0.1, 0.55, 0.9, 0.63)),
        ]

        result = analyze_page_layout(blocks)

        assert [block.source.text for block in result.ordered_blocks] == [
            "Full-width heading",
            "Equation fragment",
            "Body paragraph below",
            "Another body paragraph",
        ]
        assert result.layout_kind == "single_column"
        assert_all_text_preserved(blocks, result)

    def test_author_grid_and_short_figure_labels_do_not_form_columns(self) -> None:
        blocks = [
            make_block(0, "Alice Researcher, Example Institute", (0.12, 0.08, 0.43, 0.11)),
            make_block(1, "Bob Scientist, Sample University", (0.57, 0.08, 0.88, 0.11)),
            make_block(2, "x1", (0.15, 0.4, 0.25, 0.42)),
            make_block(3, "x2", (0.62, 0.43, 0.72, 0.45)),
            make_block(4, "Introduction", (0.1, 0.6, 0.9, 0.66)),
        ]

        result = analyze_page_layout(blocks)

        assert result.layout_kind != "two_column"
        assert [block.source.source_index for block in result.ordered_blocks] == [0, 1, 2, 3, 4]
        assert_all_text_preserved(blocks, result)

    def test_empty_and_insufficient_pages_keep_deterministic_results(self) -> None:
        empty = analyze_page_layout([])
        insufficient_blocks = [
            make_block(0, "Only one uncertain text block.", (0.46, 0.3, 0.54, 0.34))
        ]
        insufficient = analyze_page_layout(insufficient_blocks)

        assert empty.layout_kind == "insufficient_evidence"
        assert empty.ordered_blocks == ()
        assert insufficient.layout_kind == "insufficient_evidence"
        assert [block.source.text for block in insufficient.ordered_blocks] == [
            "Only one uncertain text block."
        ]
        assert_all_text_preserved(insufficient_blocks, insufficient)


class TestColumnRegions:
    """Column detection is local to bands and requires repeated vertical evidence."""

    def test_two_column_reading_order_and_spanning_blocks(self) -> None:
        blocks = make_two_column_blocks()

        result = analyze_page_layout(blocks)

        assert result.layout_kind == "two_column"
        assert [block.source.text for block in result.ordered_blocks] == [
            "Full-width title",
            "Left paragraph 0 contains enough prose to anchor this column.",
            "Left paragraph 1 contains enough prose to anchor this column.",
            "Left paragraph 2 contains enough prose to anchor this column.",
            "Right paragraph 0 contains enough prose to anchor this column.",
            "Right paragraph 1 contains enough prose to anchor this column.",
            "Right paragraph 2 contains enough prose to anchor this column.",
            "Full-width figure caption",
            "Full-width conclusion",
        ]
        assert result.ordered_blocks[0].role == "spanning"
        assert result.ordered_blocks[7].role == "spanning"
        assert_all_text_preserved(blocks, result)

    def test_gutter_spill_does_not_hide_real_columns(self) -> None:
        blocks = []
        for row, top in enumerate((0.15, 0.33, 0.51)):
            blocks.append(
                make_block(
                    row,
                    f"Left paragraph {row} extends slightly toward the gutter.",
                    (0.1, top, 0.49, top + 0.1),
                )
            )
            blocks.append(
                make_block(
                    row + 3,
                    f"Right paragraph {row} starts close to the center gutter.",
                    (0.505, top, 0.9, top + 0.1),
                )
            )

        result = analyze_page_layout(blocks)

        assert result.layout_kind == "two_column"
        assert [block.column for block in result.ordered_blocks] == [
            "left",
            "left",
            "left",
            "right",
            "right",
            "right",
        ]
        assert_all_text_preserved(blocks, result)

    def test_paired_author_preamble_precedes_column_body(self) -> None:
        blocks = [
            make_block(0, "Full-width paper title", (0.1, 0.02, 0.9, 0.06)),
            make_block(1, "Alice Researcher, Example Institute", (0.1, 0.1, 0.44, 0.14)),
            make_block(2, "Bob Scientist, Sample University", (0.56, 0.1, 0.9, 0.14)),
            make_block(
                3,
                "Left body paragraph contains enough text to identify the first column "
                "and establish a stable reading order for later sections.",
                (0.1, 0.22, 0.44, 0.3),
            ),
            make_block(
                4,
                "Right body paragraph contains enough text to identify the second column "
                "and establish a stable reading order for later sections.",
                (0.56, 0.22, 0.9, 0.3),
            ),
            make_block(
                5,
                "Second left body paragraph continues the first column narrative with "
                "additional supporting evidence and interpretation.",
                (0.1, 0.4, 0.44, 0.48),
            ),
            make_block(
                6,
                "Second right body paragraph continues the second column narrative with "
                "additional supporting evidence and interpretation.",
                (0.56, 0.4, 0.9, 0.48),
            ),
        ]

        result = analyze_page_layout(blocks)

        assert result.layout_kind == "two_column"
        assert [block.source.source_index for block in result.ordered_blocks] == [
            0,
            1,
            2,
            3,
            5,
            4,
            6,
        ]
        assert_all_text_preserved(blocks, result)

    def test_mixed_page_reclassifies_each_region_after_spanning_caption(self) -> None:
        blocks = [
            make_block(0, "Full-width abstract", (0.1, 0.03, 0.9, 0.08)),
            make_block(
                1, "Left prose one has enough characters for evidence.", (0.1, 0.16, 0.44, 0.24)
            ),
            make_block(
                2, "Right prose one has enough characters for evidence.", (0.56, 0.16, 0.9, 0.24)
            ),
            make_block(
                3, "Left prose two has enough characters for evidence.", (0.1, 0.32, 0.44, 0.4)
            ),
            make_block(
                4, "Right prose two has enough characters for evidence.", (0.56, 0.32, 0.9, 0.4)
            ),
            make_block(5, "Figure caption spans both columns", (0.1, 0.55, 0.9, 0.59)),
            make_block(6, "Appendix note begins below the figure.", (0.1, 0.7, 0.42, 0.74)),
            make_block(7, "Appendix detail follows below the figure.", (0.1, 0.79, 0.42, 0.83)),
        ]

        result = analyze_page_layout(blocks)

        assert result.layout_kind == "mixed_layout"
        assert [region.kind for region in result.regions if region.blocks] == [
            "two_column",
            "single_column",
        ]
        assert_all_text_preserved(blocks, result)

    def test_short_figure_labels_preserve_two_column_figure_plus_prose(self) -> None:
        blocks: list[ExtractedTextBlock] = []
        for index, top in enumerate((0.12, 0.2, 0.28, 0.36, 0.44, 0.52)):
            blocks.append(make_block(index, f"F{index}", (0.12, top, 0.36, top + 0.045)))
        prose = [
            make_block(
                10 + index,
                f"Right-column prose paragraph {index} describes the result in detail.",
                (0.56, top, 0.9, top + 0.12),
            )
            for index, top in enumerate((0.14, 0.34, 0.54))
        ]
        blocks.extend(prose)

        result = analyze_page_layout(blocks)

        assert result.layout_kind == "two_column"
        assert [block.source.text for block in result.ordered_blocks[:6]] == [
            f"F{index}" for index in range(6)
        ]
        assert [block.source.text for block in result.ordered_blocks[6:]] == [
            block.text for block in prose
        ]
        assert_all_text_preserved(blocks, result)

    def test_ambiguous_blocks_keep_role_and_spatial_position(self) -> None:
        blocks = make_two_column_blocks()
        ambiguous = make_block(9, "Gutter note", (0.47, 0.35, 0.53, 0.39))
        blocks.insert(4, ambiguous)

        result = analyze_page_layout(blocks)

        placed = next(
            block for block in result.ordered_blocks if block.source.text == "Gutter note"
        )
        right_last = next(
            block
            for block in result.ordered_blocks
            if block.source.text.startswith("Right paragraph 2")
        )
        assert placed.role == "ambiguous"
        assert placed.column == "right"
        assert result.ordered_blocks.index(placed) < result.ordered_blocks.index(right_last)
        assert_all_text_preserved(blocks, result)

    def test_numeric_footer_is_retained_after_main_content(self) -> None:
        blocks = make_two_column_blocks()
        margin = make_block(
            98,
            "arXiv:1502.03167v3 [cs.LG] 2 Mar 2015",
            (0.02, 0.24, 0.06, 0.68),
        )
        footer = make_block(99, "4", (0.49, 0.95, 0.51, 0.97))
        blocks.append(margin)
        blocks.append(footer)

        result = analyze_page_layout(blocks)

        assert is_footer_candidate(footer)
        assert result.ordered_blocks[-2].source.text == margin.text
        assert result.ordered_blocks[-2].role == "margin_candidate"
        assert result.ordered_blocks[-1].source.text == "4"
        assert result.ordered_blocks[-1].role == "footer_candidate"
        assert_all_text_preserved(blocks, result)

    def test_overlapping_spanning_blocks_order_by_vertical_center(self) -> None:
        """Two full-width blocks overlap so the ny0 order differs from the center order."""
        blocks = [
            make_block(0, "Span A", (0.1, 0.10, 0.9, 0.60)),
            make_block(1, "Span B", (0.1, 0.20, 0.9, 0.30)),
            make_block(2, "Top text", (0.1, 0.12, 0.4, 0.16)),
            make_block(3, "Middle text", (0.1, 0.28, 0.4, 0.32)),
            make_block(4, "Bottom text", (0.1, 0.70, 0.4, 0.74)),
        ]

        result = analyze_page_layout(blocks)

        assert [block.source.text for block in result.ordered_blocks] == [
            "Top text",
            "Span B",
            "Middle text",
            "Span A",
            "Bottom text",
        ]
        assert_all_text_preserved(blocks, result)

    @pytest.mark.parametrize(
        ("source_case", "blocks", "expected_text"),
        [
            (
                "arxiv_1412_6980 page 3: prose, inline math, heading",
                [
                    make_block(
                        0, "Earlier prose begins before inline math.", (0.1, 0.2, 0.44, 0.26)
                    ),
                    make_block(1, "x = y", (0.2, 0.3, 0.38, 0.33)),
                    make_block(2, "Section 3", (0.1, 0.4, 0.42, 0.44)),
                    make_block(3, "Later prose follows the heading.", (0.1, 0.5, 0.44, 0.56)),
                ],
                [
                    "Earlier prose begins before inline math.",
                    "x = y",
                    "Section 3",
                    "Later prose follows the heading.",
                ],
            ),
            (
                "arxiv_1312_6114 page 2: sentence around list and figure blocks",
                [
                    make_block(0, "Figure label", (0.12, 0.15, 0.32, 0.18)),
                    make_block(
                        1, "Sentence prefix introduces the example.", (0.1, 0.3, 0.45, 0.36)
                    ),
                    make_block(2, "i = 1", (0.58, 0.37, 0.72, 0.4)),
                    make_block(
                        3, "Sentence continuation explains the example.", (0.1, 0.44, 0.45, 0.5)
                    ),
                ],
                [
                    "Figure label",
                    "Sentence prefix introduces the example.",
                    "i = 1",
                    "Sentence continuation explains the example.",
                ],
            ),
        ],
    )
    def test_annotated_single_column_equation_cases_stay_geometric(
        self,
        source_case: str,
        blocks: list[ExtractedTextBlock],
        expected_text: list[str],
    ) -> None:
        """Regression analogues for M1.2 pages whose short math resembles columns."""
        result = analyze_page_layout(blocks)

        assert source_case
        assert result.layout_kind != "two_column"
        assert [block.source.text for block in result.ordered_blocks] == expected_text
        assert_all_text_preserved(blocks, result)

    def test_short_table_cells_keep_rowwise_geometric_order(self) -> None:
        blocks = [
            make_block(0, "A", (0.1, 0.2, 0.3, 0.23)),
            make_block(1, "1.0", (0.62, 0.2, 0.78, 0.23)),
            make_block(2, "B", (0.1, 0.28, 0.3, 0.31)),
            make_block(3, "2.0", (0.62, 0.28, 0.78, 0.31)),
        ]

        result = analyze_page_layout(blocks)

        assert result.layout_kind != "two_column"
        assert [block.source.text for block in result.ordered_blocks] == ["A", "1.0", "B", "2.0"]
        assert_all_text_preserved(blocks, result)


class TestParser:
    """PyMuPDF extraction integrates with the existing validation contract."""

    def test_parser_preserves_every_extracted_text_block_and_page_geometry(self) -> None:
        data = pdf_factory.two_page_pdf_bytes()
        report = validate_pdf_bytes(data, source_name="two-pages.pdf")
        document = pymupdf.open(  # type: ignore[no-untyped-call]
            stream=data, filetype="pdf"
        )
        try:
            extracted_by_page = []
            for page_index in range(document.page_count):
                page = document.load_page(page_index)  # type: ignore[no-untyped-call]
                page_texts = [
                    block[4].strip()
                    for block in page.get_text("blocks")
                    if int(block[6]) == 0 and str(block[4]).strip()
                ]
                extracted_by_page.append(page_texts)
        finally:
            document.close()  # type: ignore[no-untyped-call]

        parsed = parse_pdf_bytes(data, validation_report=report)

        assert len(parsed) == 2
        for page_number, (page, expected_texts) in enumerate(
            zip(parsed, extracted_by_page, strict=True), start=1
        ):
            assert page.page_number == page_number
            assert Counter(block.text for block in page.blocks) == Counter(expected_texts)
            assert [block.order for block in page.blocks] == list(range(len(page.blocks)))
            assert all(block.page_number == page_number for block in page.blocks)
            assert all(
                0.0 <= coordinate <= 1.0
                for block in page.blocks
                for coordinate in (
                    block.geometry.nx0,
                    block.geometry.ny0,
                    block.geometry.nx1,
                    block.geometry.ny1,
                )
            )

    def test_parser_retains_an_empty_page_inside_a_valid_document(self) -> None:
        data = pdf_factory.build_pdf_bytes([pdf_factory.dense_text(), "", pdf_factory.dense_text()])
        report = validate_pdf_bytes(data, source_name="sparse-middle-page.pdf")

        parsed = parse_pdf_bytes(data, validation_report=report)

        assert len(parsed) == 3
        assert parsed[1].page_number == 2
        assert parsed[1].blocks == ()
        assert parsed[1].char_count == 0
        assert parsed[1].is_sparse is True
        assert parsed[0].blocks and parsed[2].blocks

    def test_parser_rejects_bytes_that_do_not_match_the_validation_report(self) -> None:
        validated_bytes = pdf_factory.normal_pdf_bytes()
        changed_bytes = pdf_factory.build_pdf_bytes(
            [pdf_factory.dense_text() + " changed after validation"]
        )
        report = validate_pdf_bytes(validated_bytes, source_name="paper.pdf")

        with pytest.raises(CorruptPDFException, match="inconsistent with its validation report"):
            parse_pdf_bytes(changed_bytes, validation_report=report)

    def test_parser_output_is_deterministic(self) -> None:
        data = pdf_factory.normal_pdf_bytes()
        report = validate_pdf_bytes(data, source_name="stable.pdf")

        assert parse_pdf_bytes(data, validation_report=report) == parse_pdf_bytes(
            data, validation_report=report
        )

    def test_normalized_geometry_tracks_rendered_rotation(self) -> None:
        document = pymupdf.open()  # type: ignore[no-untyped-call]
        try:
            page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
            page.insert_textbox(
                pymupdf.Rect(  # type: ignore[no-untyped-call]
                    50, 50, PAGE_WIDTH - 50, PAGE_HEIGHT - 50
                ),
                pdf_factory.dense_text(),
            )
            page.set_rotation(90)  # type: ignore[no-untyped-call]
            data = bytes(document.tobytes())  # type: ignore[no-untyped-call]
        finally:
            document.close()  # type: ignore[no-untyped-call]

        report = validate_pdf_bytes(data, source_name="rotated.pdf")
        parsed = parse_pdf_bytes(data, validation_report=report)
        with pymupdf.open(  # type: ignore[no-untyped-call]
            stream=data, filetype="pdf"
        ) as reopened:
            page = reopened.load_page(0)
            raw_block = next(
                block
                for block in page.get_text("blocks")
                if int(block[6]) == 0 and str(block[4]).strip()
            )
            visual_box = (
                pymupdf.Rect(raw_block[:4])  # type: ignore[no-untyped-call]
                * page.rotation_matrix
            )
            rendered_width = page.rect.width
            rendered_height = page.rect.height

        block_geometry = parsed[0].blocks[0].geometry
        assert (parsed[0].width, parsed[0].height) == (PAGE_HEIGHT, PAGE_WIDTH)
        assert (block_geometry.x0, block_geometry.y0, block_geometry.x1, block_geometry.y1) == (
            *map(float, raw_block[:4]),
        )
        assert (
            block_geometry.nx0,
            block_geometry.ny0,
            block_geometry.nx1,
            block_geometry.ny1,
        ) == pytest.approx(
            (
                visual_box.x0 / rendered_width,
                visual_box.y0 / rendered_height,
                visual_box.x1 / rendered_width,
                visual_box.y1 / rendered_height,
            )
        )
