"""Focused tests for M1.4 metadata extraction and document structure."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

import pytest

from app.core.ingestion.document import (
    BlockTypography,
    DocumentStructure,
    PageTypography,
    ParsedDocument,
    Section,
    StructuredBlock,
)
from app.core.ingestion.layout import BlockRole
from app.core.ingestion.metadata import extract_metadata
from app.core.ingestion.models import (
    BlockGeometry,
    Column,
    DocumentMetadata,
    LayoutBlock,
    PageLayout,
)
from app.core.ingestion.parser import parse_document
from app.core.ingestion.structure import (
    BLOCK_SEPARATOR,
    assemble_document,
    build_document_structure,
    detect_headings,
    segment_sections,
)
from app.core.ingestion.validator import validate_pdf_bytes
from tests.fixtures import pdf_factory

PAGE_WIDTH = 612.0
PAGE_HEIGHT = 792.0

UNIT_GEOMETRY = BlockGeometry(
    x0=0.0,
    y0=0.0,
    x1=1.0,
    y1=1.0,
    nx0=0.0,
    ny0=0.0,
    nx1=1.0,
    ny1=1.0,
)
"""A full-page normalized geometry reused by model-level tests."""

BODY = (
    "This body paragraph is deliberately long enough to exceed the minimum length "
    "threshold used for prose detection and ordinary section body content."
)
SHORT_BODY = BODY[:120]
AFFILIATION = "Example University, Department of Computer Science"


@dataclass(frozen=True)
class Spec:
    """A concise description of one synthetic block."""

    text: str
    size: float = 10.0
    role: BlockRole = "ordinary_text"
    column: Column = "single"
    bold: bool = False
    bold_ratio: float | None = None
    """Bold-character coverage; defaults to ``1.0`` for a bold block, else ``0.0``."""

    def resolved_bold_ratio(self) -> float:
        if self.bold_ratio is not None:
            return self.bold_ratio
        return 1.0 if self.bold else 0.0


def _make_page(
    specs: list[Spec],
    *,
    page_number: int,
) -> tuple[PageLayout, PageTypography, tuple[BlockRole, ...]]:
    blocks: list[LayoutBlock] = []
    typography: list[BlockTypography] = []
    roles: list[BlockRole] = []
    for order, spec in enumerate(specs):
        geometry = BlockGeometry(
            x0=0.0,
            y0=float(order),
            x1=1.0,
            y1=float(order) + 1.0,
            nx0=0.0,
            ny0=0.0,
            nx1=1.0,
            ny1=1.0,
        )
        blocks.append(
            LayoutBlock(
                order=order,
                text=spec.text,
                geometry=geometry,
                column=spec.column,
                page_number=page_number,
            )
        )
        typography.append(
            BlockTypography(
                block_order=order,
                text=spec.text,
                max_font_size=spec.size,
                min_font_size=spec.size,
                is_bold=spec.bold,
                bold_ratio=spec.resolved_bold_ratio(),
                font_names=("Test",),
                geometry=geometry,
            )
        )
        roles.append(spec.role)
    layout = PageLayout(
        page_number=page_number,
        width=PAGE_WIDTH,
        height=PAGE_HEIGHT,
        blocks=tuple(blocks),
        char_count=sum(len(block.text) for block in blocks),
        is_sparse=False,
    )
    return layout, PageTypography(page_number=page_number, blocks=tuple(typography)), tuple(roles)


def build_document(pages: list[list[Spec]], *, source_name: str = "paper.pdf") -> ParsedDocument:
    layouts: list[PageLayout] = []
    typographies: list[PageTypography] = []
    roles: list[tuple[BlockRole, ...]] = []
    for page_index, specs in enumerate(pages, start=1):
        layout, typography, page_roles = _make_page(specs, page_number=page_index)
        layouts.append(layout)
        typographies.append(typography)
        roles.append(page_roles)
    return ParsedDocument(
        source_name=source_name,
        pages=tuple(layouts),
        typography=tuple(typographies),
        block_roles=tuple(roles),
    )


def assert_text_preserved(document: ParsedDocument, structure: DocumentStructure) -> None:
    """Every non-empty block text occurs exactly once, in reading order."""
    expected = [block.text for page in document.pages for block in page.blocks]
    assert [block.text for block in structure.blocks] == expected
    assert structure.text == BLOCK_SEPARATOR.join(expected)


class TestDocumentTextAssembly:
    """The assembly contract fixes separators, offsets and page provenance."""

    def test_blocks_joined_by_double_newline_with_half_open_offsets(self) -> None:
        document = build_document([[Spec("Alpha"), Spec("Beta")]])

        text, blocks = assemble_document(document)

        assert text == "Alpha\n\nBeta"
        assert [(block.char_start, block.char_end) for block in blocks] == [(0, 5), (7, 11)]
        assert all(block.char_end - block.char_start == len(block.text) for block in blocks)

    def test_internal_whitespace_is_preserved_verbatim(self) -> None:
        document = build_document([[Spec("Alpha  Beta\tGamma")]])

        text, _blocks = assemble_document(document)

        assert text == "Alpha  Beta\tGamma"

    def test_page_provenance_spans_pages_in_reading_order(self) -> None:
        document = build_document([[Spec("Page one block")], [Spec("Page two block")]])

        structure = build_document_structure(document)

        assert [block.page_number for block in structure.blocks] == [1, 2]
        assert structure.text == "Page one block\n\nPage two block"
        assert_text_preserved(document, structure)


class TestMetadata:
    """Title and authors come from page-1 typography plus position."""

    def test_title_and_authors_detected_from_display_font(self) -> None:
        document = build_document(
            [
                [
                    Spec("A Study of Layout Parsing", size=20.0, column="spanning"),
                    Spec("Alice Smith, Bob Jones", size=11.0, column="spanning"),
                    Spec(AFFILIATION, size=9.0, column="spanning"),
                    Spec(BODY, size=10.0, column="spanning"),
                    Spec(BODY, size=10.0, column="spanning"),
                ]
            ]
        )

        metadata = extract_metadata(document)

        assert metadata.title == "A Study of Layout Parsing"
        assert metadata.authors == ("Alice Smith", "Bob Jones")
        assert metadata.page_count == 1
        assert metadata.source_name == "paper.pdf"

    def test_weak_evidence_yields_no_title_or_authors(self) -> None:
        document = build_document([[Spec(BODY), Spec(BODY)]])

        metadata = extract_metadata(document)

        assert metadata.title is None
        assert metadata.authors == ()

    def test_metadata_requires_at_least_one_page(self) -> None:
        document = build_document([[Spec(BODY)]])
        empty = ParsedDocument(source_name="empty.pdf", pages=(), typography=(), block_roles=())

        assert document.pages
        with pytest.raises(ValueError, match="no pages"):
            extract_metadata(empty)


class TestHeadingDetectionAndHierarchy:
    """Typography leads; numbering and named headings support."""

    def test_numbered_headings_use_numbering_depth_when_sizes_are_equal(self) -> None:
        document = build_document(
            [
                [
                    Spec("1 Introduction", size=12.0),
                    Spec(SHORT_BODY),
                    Spec("1.1 Setup", size=12.0),
                    Spec(SHORT_BODY),
                ]
            ]
        )

        sections = segment_sections(document)

        assert [section.title for section in sections] == ["1 Introduction", "1.1 Setup"]
        assert [section.level for section in sections] == [1, 2]

    def test_distinct_typography_sizes_define_levels(self) -> None:
        document = build_document(
            [
                [
                    Spec("Abstract", size=14.0),
                    Spec(BODY),
                    Spec("References", size=12.0),
                    Spec(BODY),
                ]
            ]
        )

        sections = segment_sections(document)

        assert [section.title for section in sections] == ["Abstract", "References"]
        assert [section.level for section in sections] == [1, 2]

    def test_title_and_authors_do_not_become_sections(self) -> None:
        document = build_document(
            [
                [
                    Spec("A Study of Layout Parsing", size=20.0, column="spanning"),
                    Spec("Alice Smith, Bob Jones", size=13.0, column="spanning"),
                    Spec(AFFILIATION, size=12.0, column="spanning"),
                    Spec("Abstract", size=12.0, column="spanning"),
                    Spec(BODY, size=10.0, column="spanning"),
                    Spec(BODY, size=10.0, column="spanning"),
                ]
            ]
        )

        structure = build_document_structure(document)

        titles = [section.title for section in structure.sections]
        assert "A Study of Layout Parsing" not in titles
        assert "Alice Smith, Bob Jones" not in titles
        assert "Abstract" in titles

    def test_footer_and_margin_roles_are_not_headings(self) -> None:
        document = build_document(
            [
                [
                    Spec("1 Introduction", size=12.0),
                    Spec(BODY),
                    Spec("4", size=12.0, role="footer_candidate", bold=True),
                    Spec("arXiv:1502.03167v3", size=12.0, role="margin_candidate", bold=True),
                ]
            ]
        )

        headings = detect_headings(document, assemble_document(document)[1])

        assert [heading.text for heading in headings] == ["1 Introduction"]


class TestHeadingHardening:
    """M1.5 hardening: cut headline false positives without losing real headings."""

    def test_single_incidental_bold_span_is_not_a_heading(self) -> None:
        paragraph = (
            "This paragraph mentions one bold keyword in passing but is otherwise "
            "plain running prose and must never be treated as a section heading."
        )
        document = build_document([[Spec(paragraph, size=10.0, bold=True, bold_ratio=0.05)]])

        headings = detect_headings(document, assemble_document(document)[1])

        assert headings == ()

    def test_bare_generic_words_in_running_text_do_not_create_sections(self) -> None:
        document = build_document(
            [[Spec(BODY), Spec("Method"), Spec(BODY), Spec("Results"), Spec(BODY)]]
        )

        structure = build_document_structure(document)

        assert [section.title for section in structure.sections] == ["Body"]

    def test_generic_word_with_display_size_is_still_a_heading(self) -> None:
        document = build_document([[Spec(BODY), Spec("Method", size=14.0), Spec(BODY)]])

        structure = build_document_structure(document)

        assert [section.title for section in structure.sections] == ["Front Matter", "Method"]

    def test_bare_roman_word_does_not_match_numbering(self) -> None:
        document = build_document([[Spec("I propose a new method for retrieval")]])

        headings = detect_headings(document, assemble_document(document)[1])

        assert headings == ()

    def test_roman_numbered_heading_is_detected(self) -> None:
        document = build_document([[Spec("I. Introduction"), Spec(BODY)]])

        sections = segment_sections(document)

        assert [section.title for section in sections] == ["I. Introduction"]
        assert [section.level for section in sections] == [1]

    def test_numbering_depth_sets_level_even_when_fonts_match(self) -> None:
        document = build_document(
            [
                [
                    Spec("1 Introduction", size=12.0),
                    Spec(SHORT_BODY),
                    Spec("2 Related Work", size=12.0),
                    Spec(SHORT_BODY),
                    Spec("2.1 Prior Art", size=12.0),
                    Spec(SHORT_BODY),
                ]
            ]
        )

        sections = segment_sections(document)

        assert [section.title for section in sections] == [
            "1 Introduction",
            "2 Related Work",
            "2.1 Prior Art",
        ]
        assert [section.level for section in sections] == [1, 1, 2]


class TestHeadingProvenance:
    """Heading blocks stay accessible and keep their source provenance."""

    def test_heading_blocks_flag_their_section_and_retain_provenance(self) -> None:
        document = build_document(
            [
                [
                    Spec("1 Introduction", size=12.0),
                    Spec(BODY),
                    Spec("2 Methods", size=12.0),
                    Spec(BODY),
                ]
            ]
        )

        structure = build_document_structure(document)

        heading_blocks = [block for block in structure.blocks if block.is_heading]
        assert [block.text for block in heading_blocks] == ["1 Introduction", "2 Methods"]
        assert [block.section_index for block in heading_blocks] == [0, 1]
        for block in heading_blocks:
            section = structure.sections[block.section_index]
            assert section.title == " ".join(block.text.split())
            source = document.pages[block.page_number - 1].blocks[block.order]
            assert block.geometry == source.geometry
            assert block.text == source.text
            assert block.role == "ordinary_text"

    def test_heading_blocks_are_not_removed_or_duplicated(self) -> None:
        document = build_document(
            [
                [
                    Spec("1 Introduction", size=12.0),
                    Spec(BODY),
                    Spec("2 Methods", size=12.0),
                    Spec(BODY),
                ]
            ]
        )

        structure = build_document_structure(document)

        source_texts = [block.text for page in document.pages for block in page.blocks]
        assert [block.text for block in structure.blocks] == source_texts
        assert sum(block.is_heading for block in structure.blocks) == 2


class TestSectionSegmentation:
    """Sections tile the text with no gaps or overlaps."""

    def test_sections_are_ordered_contiguous_and_cover_all_text(self) -> None:
        document = build_document(
            [
                [
                    Spec("1 Introduction", size=12.0),
                    Spec(BODY),
                    Spec("2 Methods", size=12.0),
                    Spec(BODY),
                    Spec("3 Results", size=12.0),
                    Spec(BODY),
                ]
            ]
        )

        structure = build_document_structure(document)

        assert [section.title for section in structure.sections] == [
            "1 Introduction",
            "2 Methods",
            "3 Results",
        ]
        assert structure.sections[0].char_start == 0
        assert structure.sections[-1].char_end == len(structure.text)
        for earlier, later in pairwise(structure.sections):
            assert earlier.char_end == later.char_start
        assert_text_preserved(document, structure)

    def test_front_matter_section_precedes_the_first_heading(self) -> None:
        document = build_document(
            [
                [
                    Spec("Preliminary note before any heading."),
                    Spec(BODY),
                    Spec("1 Introduction", size=12.0),
                    Spec(BODY),
                ]
            ]
        )

        structure = build_document_structure(document)

        assert structure.sections[0].title == "Front Matter"
        assert structure.sections[0].char_start == 0
        assert structure.sections[1].title == "1 Introduction"
        assert_text_preserved(document, structure)

    def test_no_headings_yields_a_single_body_section(self) -> None:
        document = build_document([[Spec(BODY), Spec(BODY)]])

        structure = build_document_structure(document)

        assert len(structure.sections) == 1
        assert structure.sections[0].title == "Body"
        assert structure.sections[0].level == 1
        assert (structure.sections[0].char_start, structure.sections[0].char_end) == (
            0,
            len(structure.text),
        )

    def test_sections_track_page_ranges_across_pages(self) -> None:
        document = build_document(
            [
                [Spec("1 Introduction", size=12.0), Spec(BODY)],
                [Spec(BODY), Spec("2 Methods", size=12.0), Spec(BODY)],
            ]
        )

        structure = build_document_structure(document)

        assert structure.sections[0].title == "1 Introduction"
        assert (structure.sections[0].start_page, structure.sections[0].end_page) == (1, 2)
        assert structure.sections[1].title == "2 Methods"
        assert (structure.sections[1].start_page, structure.sections[1].end_page) == (2, 2)


class TestDocumentStructureModel:
    """Immutable model invariants guard the M1.5 offsets."""

    def test_structure_rejects_non_contiguous_sections(self) -> None:
        metadata = DocumentMetadata(title=None, authors=(), page_count=1, source_name="x.pdf")
        block = StructuredBlock(
            page_number=1,
            order=0,
            role="ordinary_text",
            column="single",
            char_start=0,
            char_end=3,
            text="abc",
            geometry=UNIT_GEOMETRY,
            is_heading=False,
            section_index=0,
        )
        gapped = (
            Section(title="A", level=1, start_page=1, end_page=1, char_start=0, char_end=1),
            Section(title="B", level=1, start_page=1, end_page=1, char_start=2, char_end=3),
        )

        with pytest.raises(ValueError, match="contiguous"):
            DocumentStructure(metadata=metadata, text="abc", blocks=(block,), sections=gapped)

    def test_structured_block_range_must_match_text_length(self) -> None:
        with pytest.raises(ValueError, match="len\\(text\\)"):
            StructuredBlock(
                page_number=1,
                order=0,
                role="ordinary_text",
                column="single",
                char_start=0,
                char_end=5,
                text="abc",
                geometry=UNIT_GEOMETRY,
                is_heading=False,
                section_index=0,
            )

    def test_structured_block_rejects_out_of_range_section_index(self) -> None:
        metadata = DocumentMetadata(title=None, authors=(), page_count=1, source_name="x.pdf")
        block = StructuredBlock(
            page_number=1,
            order=0,
            role="ordinary_text",
            column="single",
            char_start=0,
            char_end=3,
            text="abc",
            geometry=UNIT_GEOMETRY,
            is_heading=False,
            section_index=1,
        )
        only_section = (
            Section(title="A", level=1, start_page=1, end_page=1, char_start=0, char_end=3),
        )

        with pytest.raises(ValueError, match="out of range"):
            DocumentStructure(metadata=metadata, text="abc", blocks=(block,), sections=only_section)


class TestDeterminism:
    """Identical input yields identical structure."""

    def test_build_document_structure_is_deterministic(self) -> None:
        document = build_document(
            [
                [Spec("1 Introduction", size=12.0), Spec(BODY)],
                [Spec(BODY), Spec("2 Methods", size=12.0), Spec(BODY)],
            ]
        )

        assert build_document_structure(document) == build_document_structure(document)


class TestParserIntegration:
    """parse_document preserves pages, typography and roles for real PDFs."""

    def test_parse_document_aligns_typography_and_roles_with_blocks(self) -> None:
        data = pdf_factory.two_page_pdf_bytes()
        report = validate_pdf_bytes(data, source_name="two-pages.pdf")

        document = parse_document(data, validation_report=report)

        assert len(document.pages) == 2
        assert len(document.typography) == 2
        assert len(document.block_roles) == 2
        for page, typography, roles in zip(
            document.pages, document.typography, document.block_roles, strict=True
        ):
            assert len(typography.blocks) == len(page.blocks)
            assert len(roles) == len(page.blocks)
            assert [block.block_order for block in typography.blocks] == list(
                range(len(page.blocks))
            )
            assert all(block.max_font_size > 0.0 for block in typography.blocks)

    def test_sparse_page_document_parses_without_raising(self) -> None:
        data = pdf_factory.sparse_page_pdf_bytes()
        report = validate_pdf_bytes(data, source_name="sparse.pdf")

        document = parse_document(data, validation_report=report)
        structure = build_document_structure(document)

        assert structure.metadata.page_count == 3
        assert structure.sections
        assert structure.sections[0].char_start == 0
        assert structure.sections[-1].char_end == len(structure.text)
        assert_text_preserved(document, structure)

    def test_empty_page_inside_document_keeps_alignment(self) -> None:
        data = pdf_factory.build_pdf_bytes([pdf_factory.dense_text(), "", pdf_factory.dense_text()])
        report = validate_pdf_bytes(data, source_name="blank-middle.pdf")

        document = parse_document(data, validation_report=report)

        assert document.pages[1].blocks == ()
        assert document.typography[1].blocks == ()
        assert document.block_roles[1] == ()
        assert build_document_structure(document).sections
