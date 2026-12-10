"""Focused tests for the M1.5 structure-aware chunk planner.

These exercise the frozen ``Chunk`` contract through ``chunk_document``: the
hard section/page-boundary requirements (D6 / OD-1), bounded overlap, exact
half-open offsets, normalized bounding boxes, the auxiliary-role policy, the
deterministic sentence-boundary budget, and determinism itself. Synthetic
``DocumentStructure`` inputs reuse the ``Spec`` / ``build_document`` helpers from
the M1.4 structure tests so the two suites stay consistent.
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import count, pairwise

import pytest

from app.core.chunking.config import (
    DEFAULT_CHUNKING_LIMITS,
    ChunkingLimits,
)
from app.core.chunking.models import Chunk
from app.core.chunking.semantic import (
    _merge_short_tail,
    _sentence_boundaries,
    _split_region,
    chunk_document,
)
from app.core.ingestion.document import (
    DocumentStructure,
    Section,
    StructuredBlock,
)
from app.core.ingestion.models import BlockGeometry, DocumentMetadata
from app.core.ingestion.parser import parse_document
from app.core.ingestion.structure import BLOCK_SEPARATOR, build_document_structure
from app.core.ingestion.validator import validate_pdf_bytes
from tests.fixtures import pdf_factory
from tests.unit.test_ingestion_structure import BODY, Spec, build_document


def _ids() -> Callable[[], str]:
    """A deterministic id factory so repeated runs are directly comparable."""
    counter = count()
    return lambda: f"c_{next(counter)}"


def long_text(repetitions: int) -> str:
    """Repeat ``BODY`` separated by spaces so each sentence ends with ``. ``."""
    return " ".join([BODY] * repetitions)


def sentence_text(count: int) -> str:
    """Build short, evenly spaced sentences so boundaries are denser than overlaps."""
    return " ".join(
        f"Sentence {index:03d} carries enough words to be prose." for index in range(count)
    )


def _structure(pages: list[list[Spec]]) -> DocumentStructure:
    return build_document_structure(build_document(pages))


def _section_of(structure: DocumentStructure, chunk: Chunk) -> Section:
    matches = [section for section in structure.sections if section.title == chunk.section_title]
    assert len(matches) == 1, f"section title {chunk.section_title!r} is not unique"
    return matches[0]


def _global_span(structure: DocumentStructure, chunk: Chunk) -> tuple[int, int]:
    """Translate the chunk-local offsets back to document-global offsets."""
    section = _section_of(structure, chunk)
    return section.char_start + chunk.char_start, section.char_start + chunk.char_end


def _blocks_in(structure: DocumentStructure, start: int, end: int) -> list[StructuredBlock]:
    return [
        block for block in structure.blocks if block.char_start < end and block.char_end > start
    ]


def _geometry(nx0: float, ny0: float, nx1: float, ny1: float) -> BlockGeometry:
    return BlockGeometry(
        x0=nx0 * 100.0,
        y0=ny0 * 100.0,
        x1=nx1 * 100.0,
        y1=ny1 * 100.0,
        nx0=nx0,
        ny0=ny0,
        nx1=nx1,
        ny1=ny1,
    )


class TestChunkingLimits:
    """The injectable limits object validates its invariants on construction."""

    def test_defaults_match_the_architecture_budget(self) -> None:
        assert DEFAULT_CHUNKING_LIMITS.max_chunk_chars == 1600
        assert DEFAULT_CHUNKING_LIMITS.overlap_chars == 200
        assert DEFAULT_CHUNKING_LIMITS.overlap_chars < DEFAULT_CHUNKING_LIMITS.max_chunk_chars

    def test_rejects_overlap_at_or_above_the_budget(self) -> None:
        with pytest.raises(ValueError, match="strictly less"):
            ChunkingLimits(max_chunk_chars=100, overlap_chars=100)

    def test_rejects_empty_terminator_set(self) -> None:
        with pytest.raises(ValueError, match="sentence_terminators"):
            ChunkingLimits(sentence_terminators="")


class TestChunkBoundaries:
    """No chunk may cross a section boundary or a page boundary."""

    def test_empty_document_yields_no_chunks(self) -> None:
        metadata = DocumentMetadata(title=None, authors=(), page_count=1, source_name="x.pdf")
        empty = DocumentStructure(metadata=metadata, text="", blocks=(), sections=())

        assert chunk_document(empty, paper_id="p_1", chunk_id_factory=_ids()) == ()

    def test_chunks_never_cross_a_page_boundary(self) -> None:
        structure = _structure(
            [
                [Spec("1 Introduction", size=12.0), Spec(long_text(6))],
                [Spec(long_text(6)), Spec(long_text(6))],
            ]
        )

        chunks = chunk_document(
            structure,
            paper_id="p_1",
            limits=ChunkingLimits(max_chunk_chars=300, overlap_chars=50, min_chunk_chars=60),
            chunk_id_factory=_ids(),
        )

        assert len(chunks) >= 4
        assert len({chunk.section_title for chunk in chunks}) == 1
        for chunk in chunks:
            start, end = _global_span(structure, chunk)
            contributors = _blocks_in(structure, start, end)
            assert contributors
            assert {block.page_number for block in contributors} == {chunk.page_number}

    def test_chunks_never_cross_a_section_boundary(self) -> None:
        structure = _structure(
            [
                [
                    Spec("1 Introduction", size=12.0),
                    Spec(long_text(6)),
                    Spec("2 Methods", size=12.0),
                    Spec(long_text(6)),
                ]
            ]
        )

        chunks = chunk_document(
            structure,
            paper_id="p_1",
            limits=ChunkingLimits(max_chunk_chars=300, overlap_chars=50, min_chunk_chars=60),
            chunk_id_factory=_ids(),
        )

        assert {chunk.section_title for chunk in chunks} == {"1 Introduction", "2 Methods"}
        for chunk in chunks:
            section = _section_of(structure, chunk)
            start, end = _global_span(structure, chunk)
            assert section.char_start <= start < end <= section.char_end


class TestChunkOffsets:
    """Half-open offsets index the exact parent section text."""

    def test_chunk_text_matches_its_declared_offsets(self) -> None:
        structure = _structure(
            [
                [Spec("1 Introduction", size=12.0), Spec(long_text(8))],
                [Spec(long_text(8)), Spec("2 Methods", size=12.0), Spec(long_text(4))],
            ]
        )

        chunks = chunk_document(
            structure,
            paper_id="p_1",
            limits=ChunkingLimits(max_chunk_chars=400, overlap_chars=60, min_chunk_chars=80),
            chunk_id_factory=_ids(),
        )

        assert chunks
        for chunk in chunks:
            assert chunk.char_end - chunk.char_start == len(chunk.text)
            start, end = _global_span(structure, chunk)
            assert structure.text[start:end] == chunk.text

    def test_first_chunk_starts_at_the_scope_start(self) -> None:
        structure = _structure([[Spec("1 Introduction", size=12.0), Spec(long_text(6))]])

        chunks = chunk_document(
            structure,
            paper_id="p_1",
            limits=ChunkingLimits(max_chunk_chars=300, overlap_chars=50, min_chunk_chars=60),
            chunk_id_factory=_ids(),
        )

        assert chunks[0].char_start == 0

    def test_manual_offsets_and_bbox_are_consistent(self) -> None:
        first, second = "Alpha one.", "Beta two."
        text = first + BLOCK_SEPARATOR + second
        blocks = (
            StructuredBlock(
                page_number=1,
                order=0,
                role="ordinary_text",
                column="single",
                char_start=0,
                char_end=len(first),
                text=first,
                geometry=_geometry(0.1, 0.1, 0.5, 0.2),
                is_heading=False,
                section_index=0,
            ),
            StructuredBlock(
                page_number=1,
                order=1,
                role="ordinary_text",
                column="single",
                char_start=len(first) + len(BLOCK_SEPARATOR),
                char_end=len(text),
                text=second,
                geometry=_geometry(0.2, 0.4, 0.9, 0.6),
                is_heading=False,
                section_index=0,
            ),
        )
        section = Section(
            title="Body", level=1, start_page=1, end_page=1, char_start=0, char_end=len(text)
        )
        metadata = DocumentMetadata(title=None, authors=(), page_count=1, source_name="x.pdf")
        structure = DocumentStructure(
            metadata=metadata, text=text, blocks=blocks, sections=(section,)
        )

        chunks = chunk_document(structure, paper_id="p_1", chunk_id_factory=_ids())

        assert len(chunks) == 1
        chunk = chunks[0]
        assert (chunk.char_start, chunk.char_end) == (0, len(text))
        assert chunk.text == text
        assert chunk.page_number == 1
        assert chunk.section_title == "Body"
        assert chunk.bbox == (0.1, 0.1, 0.9, 0.6)


class TestChunkOverlap:
    """Overlap is bounded and strictly confined to one scope."""

    def test_overlap_is_bounded_and_present_within_a_scope(self) -> None:
        structure = _structure([[Spec("1 Introduction", size=12.0), Spec(sentence_text(30))]])
        limits = ChunkingLimits(max_chunk_chars=250, overlap_chars=100, min_chunk_chars=60)

        chunks = chunk_document(structure, paper_id="p_1", limits=limits, chunk_id_factory=_ids())

        assert len(chunks) >= 3
        for earlier, later in pairwise(chunks):
            assert later.char_start > earlier.char_start
            assert later.char_start <= earlier.char_end
            assert earlier.char_end - later.char_start <= limits.overlap_chars
        assert any(earlier.char_end > later.char_start for earlier, later in pairwise(chunks))

    def test_no_overlap_exists_at_a_scope_boundary(self) -> None:
        structure = _structure(
            [
                [Spec("1 Introduction", size=12.0), Spec(long_text(10))],
                [Spec(long_text(10))],
            ]
        )

        chunks = chunk_document(
            structure,
            paper_id="p_1",
            limits=ChunkingLimits(max_chunk_chars=250, overlap_chars=80, min_chunk_chars=50),
            chunk_id_factory=_ids(),
        )

        first_page_two = next(chunk for chunk in chunks if chunk.page_number == 2)
        start, _ = _global_span(structure, first_page_two)
        page_two_start = next(
            block.char_start for block in structure.blocks if block.page_number == 2
        )
        assert start == page_two_start


class TestChunkRolePolicy:
    """Auxiliary roles are excluded from chunks but preserved on the structure."""

    def test_footer_and_margin_blocks_are_excluded_but_preserved(self) -> None:
        footer_text = "Page 42 of the proceedings"
        margin_text = "arXiv:1502.03167v3"
        structure = _structure(
            [
                [
                    Spec("1 Introduction", size=12.0),
                    Spec(long_text(3)),
                    Spec(footer_text, size=12.0, role="footer_candidate"),
                    Spec(margin_text, size=12.0, role="margin_candidate"),
                    Spec(long_text(3)),
                ]
            ]
        )

        chunks = chunk_document(structure, paper_id="p_1", chunk_id_factory=_ids())

        assert chunks
        for chunk in chunks:
            assert footer_text not in chunk.text
            assert margin_text not in chunk.text
        preserved = {block.text for block in structure.blocks}
        assert footer_text in preserved
        assert margin_text in preserved


class TestSentenceBoundaries:
    """The terminator set is deterministic and abbreviation/decimal aware."""

    def test_abbreviations_and_decimals_do_not_end_sentences(self) -> None:
        text = "See e.g. Table 2.1 for 3.14 and et al. results. Next sentence."

        boundaries = _sentence_boundaries(text, ".?!")

        assert [text[:boundary] for boundary in boundaries] == [
            "See e.g. Table 2.1 for 3.14 and et al. results.",
            "See e.g. Table 2.1 for 3.14 and et al. results. Next sentence.",
        ]

    def test_never_exceeds_the_character_budget(self) -> None:
        structure = _structure([[Spec("1 Introduction", size=12.0), Spec(long_text(12))]])
        limits = ChunkingLimits(max_chunk_chars=200, overlap_chars=40, min_chunk_chars=50)

        chunks = chunk_document(structure, paper_id="p_1", limits=limits, chunk_id_factory=_ids())

        assert len(chunks) >= 2
        assert all(len(chunk.text) <= limits.max_chunk_chars for chunk in chunks)

    def test_falls_back_to_whitespace_then_a_hard_cut(self) -> None:
        limits = ChunkingLimits(max_chunk_chars=10, overlap_chars=2, min_chunk_chars=0)

        spans = _split_region("abcdefghijklmnopqrstuvwxyz", limits)

        assert spans == [(0, 10), (10, 20), (20, 26)]

    def test_snaps_to_the_latest_sentence_within_budget(self) -> None:
        limits = ChunkingLimits(max_chunk_chars=15, overlap_chars=0, min_chunk_chars=0)

        spans = _split_region("One two. Three four. Five six seven.", limits)

        # The first cut lands on the "One two." sentence end, not the raw budget.
        assert spans[0] == (0, 8)


class TestStrictChunkBudget:
    """``max_chunk_chars`` is a strict ceiling, even after short-tail merging."""

    def test_merge_short_tail_merges_when_the_result_fits(self) -> None:
        spans = [(0, 50), (50, 90), (90, 100)]

        assert _merge_short_tail(spans, 100, min_chars=20, max_chars=60) == [
            (0, 50),
            (50, 100),
        ]

    def test_merge_short_tail_keeps_the_tail_when_merge_would_exceed_budget(self) -> None:
        spans = [(0, 95), (95, 100)]

        assert _merge_short_tail(spans, 100, min_chars=20, max_chars=96) == [
            (0, 95),
            (95, 100),
        ]

    def test_merge_short_tail_ignores_a_tail_that_is_not_short(self) -> None:
        spans = [(0, 80), (80, 100)]

        assert _merge_short_tail(spans, 100, min_chars=20, max_chars=200) == spans

    def test_no_chunk_exceeds_the_strict_maximum_after_a_short_tail(self) -> None:
        # A 91-character first span sits near the 100-character budget; a
        # 11-character trailing span would push a naive merge to 102 > 100.
        text = "a" * 90 + ". " + "b" * 10
        structure = _structure([[Spec(text)]])
        limits = ChunkingLimits(max_chunk_chars=100, overlap_chars=0, min_chunk_chars=20)

        chunks = chunk_document(structure, paper_id="p_1", limits=limits, chunk_id_factory=_ids())

        assert len(chunks) == 2
        assert all(len(chunk.text) <= limits.max_chunk_chars for chunk in chunks)
        covered = [False] * len(structure.text)
        for chunk in chunks:
            assert chunk.char_end - chunk.char_start == len(chunk.text)
            start, end = _global_span(structure, chunk)
            assert structure.text[start:end] == chunk.text
            covered[start:end] = [True] * (end - start)
        assert all(covered)


class TestChunkDeterminism:
    """Identical input yields identical chunks."""

    def test_chunk_document_is_deterministic(self) -> None:
        structure = _structure(
            [
                [Spec("1 Introduction", size=12.0), Spec(long_text(10))],
                [Spec(long_text(10))],
            ]
        )
        limits = ChunkingLimits(max_chunk_chars=300, overlap_chars=50, min_chunk_chars=60)

        first = chunk_document(structure, paper_id="p_1", limits=limits, chunk_id_factory=_ids())
        second = chunk_document(structure, paper_id="p_1", limits=limits, chunk_id_factory=_ids())

        def fingerprint(chunk: Chunk) -> tuple[object, ...]:
            return (
                chunk.section_title,
                chunk.page_number,
                chunk.char_start,
                chunk.char_end,
                chunk.text,
                chunk.bbox,
            )

        assert [fingerprint(chunk) for chunk in first] == [fingerprint(chunk) for chunk in second]


class TestChunkingIntegration:
    """End-to-end: a real PDF is parsed, structured and chunked."""

    def test_two_page_pdf_chunks_stay_inside_their_page(self) -> None:
        data = pdf_factory.two_page_pdf_bytes()
        report = validate_pdf_bytes(data, source_name="two-pages.pdf")
        document = parse_document(data, validation_report=report)
        structure = build_document_structure(document)

        chunks = chunk_document(structure, paper_id="p_doc", chunk_id_factory=_ids())

        assert chunks
        assert {chunk.page_number for chunk in chunks} <= {1, 2}
        for chunk in chunks:
            assert chunk.paper_id == "p_doc"
            assert chunk.char_end - chunk.char_start == len(chunk.text)
            assert 0.0 <= chunk.bbox[0] <= chunk.bbox[2] <= 1.0
            assert 0.0 <= chunk.bbox[1] <= chunk.bbox[3] <= 1.0
            start, end = _global_span(structure, chunk)
            assert structure.text[start:end] == chunk.text
