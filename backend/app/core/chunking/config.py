"""Centralized, framework-free chunking limits.

Every numeric limit used by the M1.5 chunker lives here exactly once, so no magic
number is scattered through the planner. Limits are modelled as a frozen,
dependency-injectable value object mirroring :class:`app.core.ingestion.config.IngestionLimits`:
tests can substitute their own instance without mutating global state.

Threshold provenance (``M1_ARCHITECTURE.md`` decision D7): the character budget is
``~400 tokens`` and the overlap is ``~50 tokens``. The token targets are translated
to characters with the conservative ``4 characters per token`` rule of thumb, giving
``1600`` and ``200`` characters.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_MAX_CHUNK_CHARS: int = 1600
"""Soft/hard character ceiling for one chunk (D7 ≈ 400 tokens)."""

DEFAULT_OVERLAP_CHARS: int = 200
"""Maximum overlap between consecutive chunks in the same scope (D7 ≈ 50 tokens)."""

DEFAULT_MIN_CHUNK_CHARS: int = 200
"""A trailing chunk shorter than this is merged into its predecessor in the scope."""

DEFAULT_SENTENCE_TERMINATORS: str = ".?!"
"""Characters that can end a sentence, before abbreviation/decimal guards."""


@dataclass(frozen=True, slots=True)
class ChunkingLimits:
    """Immutable, injectable chunk-planning limits."""

    max_chunk_chars: int = DEFAULT_MAX_CHUNK_CHARS
    overlap_chars: int = DEFAULT_OVERLAP_CHARS
    min_chunk_chars: int = DEFAULT_MIN_CHUNK_CHARS
    sentence_terminators: str = DEFAULT_SENTENCE_TERMINATORS

    def __post_init__(self) -> None:
        if self.max_chunk_chars <= 0:
            raise ValueError("max_chunk_chars must be positive.")
        if self.overlap_chars < 0:
            raise ValueError("overlap_chars must not be negative.")
        if self.overlap_chars >= self.max_chunk_chars:
            raise ValueError("overlap_chars must be strictly less than max_chunk_chars.")
        if self.min_chunk_chars < 0:
            raise ValueError("min_chunk_chars must not be negative.")
        if self.min_chunk_chars > self.max_chunk_chars:
            raise ValueError("min_chunk_chars must not exceed max_chunk_chars.")
        if not self.sentence_terminators:
            raise ValueError("sentence_terminators must not be empty.")


DEFAULT_CHUNKING_LIMITS: ChunkingLimits = ChunkingLimits()
"""Process-wide default chunk limits; overridden per call."""
