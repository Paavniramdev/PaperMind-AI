"""PyMuPDF Layout Measurement Probe for M1.2 Layout Reconnaissance (EXP-M1.2).

Evaluates the M1 D3/D5/D7 specifications across every PDF in corpus/manifest.json:
  - Image measurements kept distinct:
      * image_block_count: type == 1 blocks from page.get_text("dict")["blocks"]
      * embedded_image_count: PDF image XObjects referenced by page.get_images()
  - Baseline D3 classification + fixed _emit_band() y0-based ambiguous insertion
    (preserving role='ambiguous' without silently assigning to columns)
  - Structured D3 parameter experiment varying:
      * Centerline spanning thresholds: (0.35, 0.65), (0.40, 0.60), (0.45, 0.55)
      * Column assignment strategies: baseline_deadzone_left, explicit_ambiguous, midpoint_tiebreak
      * Page-level gating: ungated, prose_pair_overlap_2, conservative_two_col
      * Footer handling: retain_ordinary, tag_footer_candidates
  - Font-size distributions from page.get_text("dict")
  - D5 document-level scanned-detection telemetry
  - D7 transparent Unicode-aware character/word/symbol telemetry (no fake tokenizer proxy)

Outputs:
  - results/measurements.json
  - results/summary.csv

Usage:
    python layout_probe.py
"""

from __future__ import annotations

import csv
import json
import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pymupdf

EXPERIMENT_DIR = Path(__file__).resolve().parent
CORPUS_DIR = EXPERIMENT_DIR / "corpus"
MANIFEST_PATH = CORPUS_DIR / "manifest.json"
RESULTS_DIR = EXPERIMENT_DIR / "results"
MEASUREMENTS_PATH = RESULTS_DIR / "measurements.json"
SUMMARY_CSV_PATH = RESULTS_DIR / "summary.csv"

# Baseline D3 Constants (from SYSTEM_ARCHITECTURE.md §2.1 & M1_ARCHITECTURE.md D3)
D3_SPAN_WIDTH_RATIO = 0.70
D3_CENTER_LEFT = 0.40
D3_CENTER_RIGHT = 0.60
D3_LEFT_MAX_X1 = 0.55
D3_RIGHT_MIN_X0 = 0.45

# Baseline D5 Constants
D5_SPARSE_PAGE_CHARS = 50
D5_SCANNED_PAGE_RATIO = 0.80
D5_MIN_CHAR_DENSITY = 100.0

_FOOTER_NUMERIC_RE = re.compile(r"^\d{1,4}$")


@dataclass(frozen=True)
class RawBlock:
    index: int
    x0: float
    y0: float
    x1: float
    y1: float
    nx0: float
    ny0: float
    nx1: float
    ny1: float
    nw: float
    text: str
    char_count: int
    line_count: int


def is_footer_candidate(b: RawBlock) -> bool:
    """Identify short numeric/isolated bottom-margin page-number candidates without discarding them."""
    if b.ny0 < 0.88 or b.char_count > 20:
        return False
    compact = b.text.strip()
    if _FOOTER_NUMERIC_RE.match(compact):
        return True
    # Short centered bottom page labels (e.g., "Page 3" or roman numerals)
    mid_x = 0.5 * (b.nx0 + b.nx1)
    if abs(mid_x - 0.5) <= 0.08 and len(compact) <= 10:
        return True
    return False


def classify_block_d3(
    b: RawBlock,
    span_w: float = D3_SPAN_WIDTH_RATIO,
    c_left: float = D3_CENTER_LEFT,
    c_right: float = D3_CENTER_RIGHT,
    left_max_x1: float = D3_LEFT_MAX_X1,
    right_min_x0: float = D3_RIGHT_MIN_X0,
    column_strategy: str = "baseline_deadzone_left",
    footer_mode: str = "retain_ordinary",
) -> tuple[str, str]:
    """Classify a block under configurable D3 spanning/column/footer rules.

    column_strategy:
      - 'baseline_deadzone_left': nx1 <= 0.55 -> left, nx0 >= 0.45 -> right, else ambiguous
      - 'explicit_ambiguous': strictly outside deadzone for left/right; blocks inside or
        straddling [0.45, 0.55] remain role='ambiguous'
      - 'midpoint_tiebreak': (nx0 + nx1) / 2 < 0.50 -> left, else right (0 ambiguous)
    """
    if footer_mode == "tag_footer_candidates" and is_footer_candidate(b):
        return "footer_candidate", "bottom_numeric_or_centered"

    by_width = b.nw > span_w
    by_center = (b.nx0 < c_left) and (b.nx1 > c_right)
    if by_width or by_center:
        reason = "both" if (by_width and by_center) else ("width" if by_width else "centerline")
        return "spanning", reason

    in_deadzone = (b.nx0 >= right_min_x0) and (b.nx1 <= left_max_x1)
    straddles_deadzone = (b.nx0 < right_min_x0) and (b.nx1 > left_max_x1)

    if column_strategy == "baseline_deadzone_left":
        if b.nx1 <= left_max_x1:
            return "left", ("deadzone_captured_by_left" if in_deadzone else "left_col")
        if b.nx0 >= right_min_x0:
            return "right", "right_col"
        return "ambiguous", "straddles_deadzone_not_spanning"

    if column_strategy == "explicit_ambiguous":
        if in_deadzone:
            return "ambiguous", "inside_deadzone"
        if straddles_deadzone:
            return "ambiguous", "straddles_deadzone_not_spanning"
        if b.nx1 <= left_max_x1:
            return "left", "left_col"
        if b.nx0 >= right_min_x0:
            return "right", "right_col"
        return "ambiguous", "unclassified_geometry"

    if column_strategy == "midpoint_tiebreak":
        mid_x = 0.5 * (b.nx0 + b.nx1)
        if mid_x < 0.50:
            return "left", ("deadzone_midpoint_left" if (in_deadzone or straddles_deadzone) else "left_col")
        return "right", ("deadzone_midpoint_right" if (in_deadzone or straddles_deadzone) else "right_col")

    raise ValueError(f"Unknown column_strategy: {column_strategy!r}")


def _emit_band(items: list[tuple[RawBlock, str, str]]) -> dict[str, Any]:
    """Emit a deterministic band ordering: lefts (by y0,x0,index) + rights (by y0,x0,index),
    with ambiguous blocks inserted monotonically by (y0, x0, index) WITHOUT reassigning role.

    Policy:
      - Ambiguous blocks keep role='ambiguous' (never silently promoted to left or right).
      - Left and right blocks form the base column sequence `lefts + rights`.
      - Each ambiguous block (sorted by (y0, x0, index)) is inserted before the first block
        in `band_ordered` whose (y0, x0, index) key is strictly greater, preserving stability
        on ties and preventing trailing append distortion.
    """
    lefts = sorted([x for x in items if x[1] == "left"], key=lambda t: (t[0].y0, t[0].x0, t[0].index))
    rights = sorted([x for x in items if x[1] == "right"], key=lambda t: (t[0].y0, t[0].x0, t[0].index))
    ambigs = sorted([x for x in items if x[1] == "ambiguous"], key=lambda t: (t[0].y0, t[0].x0, t[0].index))

    y_inversions = 0
    if lefts and rights and rights[0][0].y0 < lefts[-1][0].y0:
        y_inversions = 1

    band_ordered: list[tuple[RawBlock, str, str]] = list(lefts) + list(rights)
    for amb in ambigs:
        amb_key = (amb[0].y0, amb[0].x0, amb[0].index)
        insert_idx = len(band_ordered)
        for idx, cur in enumerate(band_ordered):
            cur_key = (cur[0].y0, cur[0].x0, cur[0].index)
            if cur_key > amb_key:
                insert_idx = idx
                break
        band_ordered.insert(insert_idx, amb)

    return {
        "left_count": len(lefts),
        "right_count": len(rights),
        "ambiguous_count": len(ambigs),
        "y_inversions_l_to_r": y_inversions,
        "ordered_items": band_ordered,
    }


def detect_two_column_evidence(
    classified: list[tuple[RawBlock, str, str]],
    gating_mode: str = "prose_pair_overlap_2",
) -> tuple[bool, int]:
    """Evaluate page-level two-column evidence under specified gating_mode."""
    if gating_mode == "ungated":
        return True, 0

    min_chars = 25 if gating_mode == "prose_pair_overlap_2" else 40
    min_overlap = 0.25 if gating_mode == "prose_pair_overlap_2" else 0.30

    if gating_mode == "conservative_two_col":
        left_prose = [
            b for b, role, _ in classified
            if role == "left" and b.char_count >= min_chars and b.nx1 <= 0.52
        ]
        right_prose = [
            b for b, role, _ in classified
            if role == "right" and b.char_count >= min_chars and b.nx0 >= 0.48
        ]
    else:
        left_prose = [b for b, role, _ in classified if role == "left" and b.char_count >= min_chars]
        right_prose = [b for b, role, _ in classified if role == "right" and b.char_count >= min_chars]

    paired_left_chars = 0
    paired_right_indices: set[int] = set()
    pairs = 0
    for lb in left_prose:
        for rb in right_prose:
            overlap = min(lb.y1, rb.y1) - max(lb.y0, rb.y0)
            min_h = max(min(lb.y1 - lb.y0, rb.y1 - rb.y0), 1.0)
            if overlap / min_h >= min_overlap:
                pairs += 1
                paired_left_chars += lb.char_count
                paired_right_indices.add(rb.index)
                break

    if gating_mode == "prose_pair_overlap_2":
        return pairs >= 2, pairs

    if gating_mode == "conservative_two_col":
        paired_right_chars = sum(rb.char_count for rb in right_prose if rb.index in paired_right_indices)
        total_non_span_chars = max(
            sum(b.char_count for b, role, _ in classified if role not in ("spanning", "footer_candidate")),
            1,
        )
        paired_char_share = (paired_left_chars + paired_right_chars) / total_non_span_chars
        return (pairs >= 3 and paired_char_share >= 0.20), pairs

    raise ValueError(f"Unknown gating_mode: {gating_mode!r}")


def simulate_page_d3(
    blocks: list[RawBlock],
    span_w: float = D3_SPAN_WIDTH_RATIO,
    c_left: float = D3_CENTER_LEFT,
    c_right: float = D3_CENTER_RIGHT,
    column_strategy: str = "baseline_deadzone_left",
    gating_mode: str = "ungated",
    footer_mode: str = "retain_ordinary",
) -> dict[str, Any]:
    """Run vertical-banding simulation with configurable classification, gating, and footer handling."""
    classified = [
        (
            b,
            *classify_block_d3(
                b,
                span_w=span_w,
                c_left=c_left,
                c_right=c_right,
                column_strategy=column_strategy,
                footer_mode=footer_mode,
            ),
        )
        for b in blocks
    ]

    roles = Counter(role for _, role, _ in classified)
    subreasons = Counter(reason for _, _, reason in classified)

    footer_items = sorted(
        [c for c in classified if c[1] == "footer_candidate"],
        key=lambda t: (t[0].y0, t[0].x0, t[0].index),
    )
    active_items = [c for c in classified if c[1] != "footer_candidate"]

    has_two_col_baseline_ev, baseline_pairs = detect_two_column_evidence(classified, "prose_pair_overlap_2")
    has_gate_ev, gate_pairs = detect_two_column_evidence(classified, gating_mode)

    ordered: list[tuple[RawBlock, str, str]] = []
    bands: list[dict[str, Any]] = []

    if gating_mode != "ungated" and not has_gate_ev:
        # Fallback to single-column pure vertical order when page lacks 2-column evidence
        ordered = sorted(active_items, key=lambda t: (t[0].y0, t[0].x0, t[0].index))
        y_inversions_in_bands = 0
    else:
        spanning_items = sorted(
            [c for c in active_items if c[1] == "spanning"],
            key=lambda t: (t[0].y0, t[0].x0, t[0].index),
        )
        remaining = [c for c in active_items if c[1] != "spanning"]
        for sp_b, sp_role, sp_reason in spanning_items:
            above: list[tuple[RawBlock, str, str]] = []
            below: list[tuple[RawBlock, str, str]] = []
            for item in remaining:
                blk_mid_y = 0.5 * (item[0].y0 + item[0].y1)
                if blk_mid_y < sp_b.y0:
                    above.append(item)
                else:
                    below.append(item)
            if above:
                bands.append(_emit_band(above))
                ordered.extend(bands[-1]["ordered_items"])
            ordered.append((sp_b, sp_role, sp_reason))
            remaining = below
        if remaining:
            bands.append(_emit_band(remaining))
            ordered.extend(bands[-1]["ordered_items"])
        y_inversions_in_bands = sum(b["y_inversions_l_to_r"] for b in bands)

    # Retain footer candidates cleanly at page tail in simulation (never discard)
    ordered.extend(footer_items)

    return {
        "band_count": len(bands),
        "ordered": ordered,
        "side_by_side_pairs": baseline_pairs,
        "has_two_column_evidence": has_two_col_baseline_ev,
        "gate_triggered": has_gate_ev,
        "gate_pairs": gate_pairs,
        "y_inversions_l_to_r": y_inversions_in_bands,
        "roles": roles,
        "subreasons": subreasons,
    }


def measure_text_composition(text: str) -> dict[str, Any]:
    """Compute transparent Unicode-aware character, word, and symbol telemetry (zero dropped chars).

    Replaces the previous regex token proxy. Partitions every non-whitespace character into
    exactly one of: ascii_alpha, non_ascii_alpha (Greek/Unicode letters), digit, underscore, or symbol_punct.
    """
    if not text:
        return {
            "chars_block_joined": 0,
            "non_ws_chars": 0,
            "ws_words": 0,
            "ascii_alpha_chars": 0,
            "non_ascii_alpha_chars": 0,
            "digit_chars": 0,
            "underscore_chars": 0,
            "symbol_punct_chars": 0,
            "chars_per_ws_word": 0.0,
        }

    ascii_alpha = 0
    non_ascii_alpha = 0
    digits = 0
    underscores = 0
    symbol_punct = 0

    for ch in text:
        if ch.isspace():
            continue
        if ch == "_":
            underscores += 1
        elif ch.isdigit():
            digits += 1
        elif ch.isalpha():
            if ch.isascii():
                ascii_alpha += 1
            else:
                non_ascii_alpha += 1
        else:
            symbol_punct += 1

    non_ws = ascii_alpha + non_ascii_alpha + digits + underscores + symbol_punct
    ws_words = len(text.split())
    return {
        "chars_block_joined": len(text),
        "non_ws_chars": non_ws,
        "ws_words": ws_words,
        "ascii_alpha_chars": ascii_alpha,
        "non_ascii_alpha_chars": non_ascii_alpha,
        "digit_chars": digits,
        "underscore_chars": underscores,
        "symbol_punct_chars": symbol_punct,
        "chars_per_ws_word": round(len(text) / ws_words, 3) if ws_words else 0.0,
    }


def measure_page_fonts_from_dict(page_dict: dict[str, Any]) -> dict[str, Any]:
    """Collect span font-size distribution from a pre-extracted page.get_text('dict')."""
    sizes: list[float] = []
    size_char_weights: Counter[float] = Counter()

    for blk in page_dict.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            for span in line.get("spans", []):
                txt = (span.get("text") or "").strip()
                sz = float(span.get("size", 0.0))
                if txt and math.isfinite(sz) and sz > 0.0:
                    rounded = round(sz, 1)
                    sizes.append(sz)
                    size_char_weights[rounded] += len(txt)

    if not sizes:
        return {"span_count": 0}

    sorted_sizes = sorted(sizes)
    body_font = size_char_weights.most_common(1)[0][0]
    heading_spans = sum(1 for s in sizes if s >= body_font * 1.15)
    return {
        "span_count": len(sizes),
        "min_size": round(sorted_sizes[0], 2),
        "median_size": round(statistics.median(sorted_sizes), 2),
        "body_mode_size": body_font,
        "max_size": round(sorted_sizes[-1], 2),
        "heading_candidate_spans": heading_spans,
    }


def probe_document(entry: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[list[RawBlock]]]:
    """Run full PyMuPDF layout & geometry probe on one manifest entry."""
    pdf_path = EXPERIMENT_DIR / entry["relative_pdf_path"]
    doc = pymupdf.open(pdf_path)

    page_measurements: list[dict[str, Any]] = []
    pages_raw_blocks: list[list[RawBlock]] = []
    all_norm_widths: list[float] = []
    all_text_parts: list[str] = []

    doc_roles: Counter[str] = Counter()
    doc_subreasons: Counter[str] = Counter()
    body_font_modes: Counter[float] = Counter()
    max_font_doc = 0.0
    min_font_doc = math.inf

    total_blocks = 0
    total_image_blocks = 0
    total_embedded_images = 0
    total_chars_raw = 0
    two_col_pages = 0
    single_col_inversion_pages = 0

    try:
        for page_idx, page in enumerate(doc, start=1):
            rect = page.rect
            W = float(rect.width) if rect.width > 0 else 1.0
            H = float(rect.height) if rect.height > 0 else 1.0

            # Structured extraction ONCE per page for image_block_count and fonts
            page_dict = page.get_text("dict")
            img_blocks_on_page = sum(
                1 for blk in page_dict.get("blocks", []) if blk.get("type") == 1
            )
            embedded_imgs_on_page = len(page.get_images())

            raw_items = page.get_text("blocks")
            raw_blocks: list[RawBlock] = []
            for b in raw_items:
                x0, y0, x1, y1, text_val, b_no, b_type = b[:7]
                if b_type != 0:
                    continue
                txt = str(text_val).strip()
                if not txt:
                    continue
                nx0 = max(0.0, min(1.0, float(x0) / W))
                ny0 = max(0.0, min(1.0, float(y0) / H))
                nx1 = max(0.0, min(1.0, float(x1) / W))
                ny1 = max(0.0, min(1.0, float(y1) / H))
                nw = max(0.0, nx1 - nx0)
                raw_blocks.append(
                    RawBlock(
                        index=int(b_no),
                        x0=float(x0),
                        y0=float(y0),
                        x1=float(x1),
                        y1=float(y1),
                        nx0=nx0,
                        ny0=ny0,
                        nx1=nx1,
                        ny1=ny1,
                        nw=nw,
                        text=txt,
                        char_count=len(txt),
                        line_count=txt.count("\n") + 1,
                    )
                )
                all_norm_widths.append(nw)
                all_text_parts.append(txt)

            pages_raw_blocks.append(raw_blocks)
            total_blocks += len(raw_blocks)
            total_image_blocks += img_blocks_on_page
            total_embedded_images += embedded_imgs_on_page

            # Baseline ungated D3 simulation (matches original baseline classification)
            band_res = simulate_page_d3(raw_blocks, gating_mode="ungated", footer_mode="retain_ordinary")
            doc_roles.update(band_res["roles"])
            doc_subreasons.update(band_res["subreasons"])

            if band_res["has_two_column_evidence"]:
                two_col_pages += 1
            elif band_res["y_inversions_l_to_r"] > 0:
                single_col_inversion_pages += 1

            raw_page_text = page.get_text("text") or ""
            stripped_page_text = raw_page_text.strip()
            total_chars_raw += len(raw_page_text)

            font_stats = measure_page_fonts_from_dict(page_dict)
            if font_stats.get("span_count", 0) > 0:
                body_font_modes[font_stats["body_mode_size"]] += 1
                max_font_doc = max(max_font_doc, font_stats["max_size"])
                min_font_doc = min(min_font_doc, font_stats["min_size"])

            page_measurements.append(
                {
                    "page_number": page_idx,
                    "width_pt": round(W, 2),
                    "height_pt": round(H, 2),
                    "text_block_count": len(raw_blocks),
                    "image_block_count": img_blocks_on_page,
                    "embedded_image_count": embedded_imgs_on_page,
                    "char_count": len(stripped_page_text),
                    "char_count_raw": len(raw_page_text),
                    "is_sparse_lt_50": len(stripped_page_text) < D5_SPARSE_PAGE_CHARS,
                    "band_count": band_res["band_count"],
                    "spanning_blocks": band_res["roles"]["spanning"],
                    "left_blocks": band_res["roles"]["left"],
                    "right_blocks": band_res["roles"]["right"],
                    "ambiguous_blocks": band_res["roles"]["ambiguous"],
                    "deadzone_captured_blocks": band_res["subreasons"]["deadzone_captured_by_left"],
                    "side_by_side_pairs": band_res["side_by_side_pairs"],
                    "has_two_column_evidence": band_res["has_two_column_evidence"],
                    "y_inversions_l_to_r": band_res["y_inversions_l_to_r"],
                    "fonts": font_stats,
                }
            )
    finally:
        doc.close()

    page_count = len(page_measurements)
    total_chars = sum(p["char_count"] for p in page_measurements)
    sparse_pages = sum(1 for p in page_measurements if p["is_sparse_lt_50"])
    sparse_ratio = sparse_pages / page_count if page_count else 0.0
    char_density = total_chars / page_count if page_count else 0.0
    d5_is_scanned = (sparse_ratio > D5_SCANNED_PAGE_RATIO) or (char_density < D5_MIN_CHAR_DENSITY)

    joined_text = "\n".join(all_text_parts)
    text_comp = measure_text_composition(joined_text)
    non_ws = max(text_comp["non_ws_chars"], 1)
    non_ascii_alpha_pct = round(100.0 * text_comp["non_ascii_alpha_chars"] / non_ws, 3) if text_comp["non_ws_chars"] else 0.0
    symbol_punct_pct = round(100.0 * text_comp["symbol_punct_chars"] / non_ws, 3) if text_comp["non_ws_chars"] else 0.0

    body_font_dominant = body_font_modes.most_common(1)[0][0] if body_font_modes else None

    width_dist = (
        {
            "min": round(min(all_norm_widths), 3),
            "p25": round(statistics.quantiles(all_norm_widths, n=4)[0], 3)
            if len(all_norm_widths) >= 4
            else round(statistics.median(all_norm_widths), 3),
            "median": round(statistics.median(all_norm_widths), 3),
            "p75": round(statistics.quantiles(all_norm_widths, n=4)[2], 3)
            if len(all_norm_widths) >= 4
            else round(statistics.median(all_norm_widths), 3),
            "max": round(max(all_norm_widths), 3),
        }
        if all_norm_widths
        else {}
    )

    block_counts_per_page = [p["text_block_count"] for p in page_measurements]
    page_block_dist = (
        {
            "min": min(block_counts_per_page),
            "median": round(statistics.median(block_counts_per_page), 2),
            "max": max(block_counts_per_page),
        }
        if block_counts_per_page
        else {}
    )

    spanning_frac = round(doc_roles["spanning"] / total_blocks, 4) if total_blocks else 0.0
    ambiguous_frac = round(doc_roles["ambiguous"] / total_blocks, 4) if total_blocks else 0.0
    left_frac = round(doc_roles["left"] / total_blocks, 4) if total_blocks else 0.0
    right_frac = round(doc_roles["right"] / total_blocks, 4) if total_blocks else 0.0

    p1 = page_measurements[0] if page_measurements else {}

    doc_summary = {
        "doc_id": entry["doc_id"],
        "category": entry["category"],
        "title": entry["title"],
        "page_count": page_count,
        "total_text_blocks": total_blocks,
        "total_image_blocks": total_image_blocks,
        "total_embedded_images": total_embedded_images,
        "total_chars": total_chars,
        "total_chars_raw": total_chars_raw,
        "char_density_per_page": round(char_density, 2),
        "sparse_pages_lt_50": sparse_pages,
        "sparse_page_ratio": round(sparse_ratio, 4),
        "d5_detected_scanned": d5_is_scanned,
        "spanning_blocks": doc_roles["spanning"],
        "left_blocks": doc_roles["left"],
        "right_blocks": doc_roles["right"],
        "ambiguous_blocks": doc_roles["ambiguous"],
        "deadzone_captured_blocks": doc_subreasons["deadzone_captured_by_left"],
        "spanning_fraction": spanning_frac,
        "left_fraction": left_frac,
        "right_fraction": right_frac,
        "ambiguous_fraction": ambiguous_frac,
        "two_col_evidence_pages": two_col_pages,
        "single_col_inversion_pages": single_col_inversion_pages,
        "p1_spanning_blocks": p1.get("spanning_blocks", 0),
        "p1_left_blocks": p1.get("left_blocks", 0),
        "p1_right_blocks": p1.get("right_blocks", 0),
        "p1_ambiguous_blocks": p1.get("ambiguous_blocks", 0),
        "body_font_pt": body_font_dominant,
        "min_font_pt": round(min_font_doc, 2) if math.isfinite(min_font_doc) else None,
        "max_font_pt": round(max_font_doc, 2) if max_font_doc > 0 else None,
        "ws_words": text_comp["ws_words"],
        "chars_per_ws_word": text_comp["chars_per_ws_word"],
        "non_ascii_alpha_pct": non_ascii_alpha_pct,
        "symbol_punct_pct": symbol_punct_pct,
    }

    doc_detail = {
        **doc_summary,
        "page_block_distribution": page_block_dist,
        "norm_width_distribution": width_dist,
        "text_composition": text_comp,
        "subreason_breakdown": dict(doc_subreasons),
        "pages": page_measurements,
    }
    return doc_summary, doc_detail, pages_raw_blocks


def run_d3_parameter_experiment(
    docs_pages: list[tuple[dict[str, Any], list[list[RawBlock]]]],
) -> dict[str, Any]:
    """Run meaningful multi-axis D3 parameter evaluation across all born-digital categories.

    Tests:
      1. Centerline spanning bounds: (0.35, 0.65), (0.40, 0.60), (0.45, 0.55)
      2. Column classification strategies: baseline_deadzone_left, explicit_ambiguous, midpoint_tiebreak
      3. Page-level layout gating: ungated, prose_pair_overlap_2, conservative_two_col
      4. Footer handling: retain_ordinary, tag_footer_candidates
    """
    born_digital_cats = ("two_column", "single_column", "mixed_layout")
    centerline_configs = ((0.35, 0.65), (0.40, 0.60), (0.45, 0.55))
    column_strategies = ("baseline_deadzone_left", "explicit_ambiguous", "midpoint_tiebreak")
    gating_modes = ("ungated", "prose_pair_overlap_2", "conservative_two_col")
    footer_modes = ("retain_ordinary", "tag_footer_candidates")

    # Axis 1 & 2: Centerline x Column Strategy (ungated, retain_ordinary)
    classification_grid: list[dict[str, Any]] = []
    for c_left, c_right in centerline_configs:
        for col_strat in column_strategies:
            cat_stats: dict[str, Any] = {}
            for cat in born_digital_cats:
                cat_items = [(d, pgs) for d, pgs in docs_pages if d["category"] == cat]
                role_c: Counter[str] = Counter()
                inv_events = 0
                for _, pgs in cat_items:
                    for pg_blocks in pgs:
                        res = simulate_page_d3(
                            pg_blocks,
                            c_left=c_left,
                            c_right=c_right,
                            column_strategy=col_strat,
                            gating_mode="ungated",
                            footer_mode="retain_ordinary",
                        )
                        role_c.update(res["roles"])
                        inv_events += res["y_inversions_l_to_r"]
                tot = max(sum(role_c.values()), 1)
                cat_stats[cat] = {
                    "spanning": role_c["spanning"],
                    "left": role_c["left"],
                    "right": role_c["right"],
                    "ambiguous": role_c["ambiguous"],
                    "spanning_pct_pooled": round(100.0 * role_c["spanning"] / tot, 2),
                    "ambiguous_pct_pooled": round(100.0 * role_c["ambiguous"] / tot, 2),
                    "band_y_inversions": inv_events,
                }
            classification_grid.append(
                {
                    "centerline": [c_left, c_right],
                    "column_strategy": col_strat,
                    "by_category": cat_stats,
                }
            )

    # Axis 3 & 4: Gating x Footer Handling (evaluating under baseline 0.40/0.60 + explicit_ambiguous and midpoint)
    gating_footer_grid: list[dict[str, Any]] = []
    for col_strat in ("baseline_deadzone_left", "explicit_ambiguous", "midpoint_tiebreak"):
        for gate in gating_modes:
            for fmode in footer_modes:
                cat_stats = {}
                for cat in born_digital_cats:
                    cat_items = [(d, pgs) for d, pgs in docs_pages if d["category"] == cat]
                    role_c = Counter()
                    gated_two_col_pages = 0
                    band_y_inversions = 0
                    candidate_fp_pages = 0  # single_column pages gated as 2-col (when gated) or having inversions (when ungated)
                    candidate_fn_pages = 0  # two_column/mixed_layout pages that had baseline prose_pair_overlap_2 evidence yet skipped by conservative gate
                    total_cat_pages = 0
                    for _, pgs in cat_items:
                        for pg_blocks in pgs:
                            total_cat_pages += 1
                            res = simulate_page_d3(
                                pg_blocks,
                                c_left=0.40,
                                c_right=0.60,
                                column_strategy=col_strat,
                                gating_mode=gate,
                                footer_mode=fmode,
                            )
                            role_c.update(res["roles"])
                            band_y_inversions += res["y_inversions_l_to_r"]
                            if res["gate_triggered"]:
                                gated_two_col_pages += 1
                            if cat == "single_column":
                                if gate == "ungated" and res["y_inversions_l_to_r"] > 0:
                                    candidate_fp_pages += 1
                                elif gate != "ungated" and res["gate_triggered"]:
                                    candidate_fp_pages += 1
                            else:
                                # Proxy false-negative indicator: page has >= 2 baseline side-by-side prose pairs
                                # under retain_ordinary, yet current gate skipped 2-col sorting
                                base_ev, _ = detect_two_column_evidence(
                                    [
                                        (b, *classify_block_d3(b, column_strategy="baseline_deadzone_left", footer_mode="retain_ordinary"))
                                        for b in pg_blocks
                                    ],
                                    "prose_pair_overlap_2",
                                )
                                if base_ev and not res["gate_triggered"]:
                                    candidate_fn_pages += 1

                    cat_stats[cat] = {
                        "total_pages": total_cat_pages,
                        "gated_two_col_pages": gated_two_col_pages,
                        "spanning_blocks": role_c["spanning"],
                        "left_blocks": role_c["left"],
                        "right_blocks": role_c["right"],
                        "ambiguous_blocks": role_c["ambiguous"],
                        "footer_candidate_blocks": role_c["footer_candidate"],
                        "band_y_inversions": band_y_inversions,
                        "candidate_false_positive_pages": candidate_fp_pages,
                        "candidate_false_negative_pages": candidate_fn_pages,
                    }
                gating_footer_grid.append(
                    {
                        "column_strategy": col_strat,
                        "gating_mode": gate,
                        "footer_mode": fmode,
                        "by_category": cat_stats,
                    }
                )

    return {
        "centerline_x_column_strategy": classification_grid,
        "gating_x_footer_handling": gating_footer_grid,
    }


def main() -> None:
    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(f"Manifest not found at {MANIFEST_PATH}. Run fetch_arxiv.py first.")

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    summaries: list[dict[str, Any]] = []
    details: list[dict[str, Any]] = []
    docs_pages: list[tuple[dict[str, Any], list[list[RawBlock]]]] = []

    for entry in manifest["documents"]:
        summary, detail, raw_pages = probe_document(entry)
        summaries.append(summary)
        details.append(detail)
        docs_pages.append((entry, raw_pages))
        print(
            f"{summary['doc_id']:30s} | cat={summary['category']:18s} | "
            f"pg={summary['page_count']:2d} | blk={summary['total_text_blocks']:4d} | "
            f"imgBlk={summary['total_image_blocks']:3d} embImg={summary['total_embedded_images']:3d} | "
            f"S={summary['spanning_fraction']:.2f} L={summary['left_fraction']:.2f} "
            f"R={summary['right_fraction']:.2f} A={summary['ambiguous_fraction']:.3f} | "
            f"invPg={summary['single_col_inversion_pages']:2d} | scanned={summary['d5_detected_scanned']}"
        )

    # Category rollups reporting BOTH unweighted document means and block-weighted pooled metrics
    category_rollups: dict[str, Any] = {}
    for cat in ("two_column", "single_column", "mixed_layout", "scanned_image_only"):
        items = [s for s in summaries if s["category"] == cat]
        if not items:
            continue
        tot_blk = sum(x["total_text_blocks"] for x in items)
        tot_pg = sum(x["page_count"] for x in items)
        tot_chars = sum(x["total_chars"] for x in items)
        tot_words = sum(x["ws_words"] for x in items)
        tot_span = sum(x["spanning_blocks"] for x in items)
        tot_amb = sum(x["ambiguous_blocks"] for x in items)
        category_rollups[cat] = {
            "doc_count": len(items),
            "total_pages": tot_pg,
            "total_text_blocks": tot_blk,
            "total_image_blocks": sum(x["total_image_blocks"] for x in items),
            "total_embedded_images": sum(x["total_embedded_images"] for x in items),
            "doc_weighted_mean_spanning_fraction": round(statistics.mean(x["spanning_fraction"] for x in items), 4),
            "block_weighted_spanning_fraction": round(tot_span / tot_blk, 4) if tot_blk else 0.0,
            "doc_weighted_mean_ambiguous_fraction": round(statistics.mean(x["ambiguous_fraction"] for x in items), 4),
            "block_weighted_ambiguous_fraction": round(tot_amb / tot_blk, 4) if tot_blk else 0.0,
            "total_ambiguous_blocks": tot_amb,
            "total_deadzone_captured_blocks": sum(x["deadzone_captured_blocks"] for x in items),
            "two_col_evidence_pages": sum(x["two_col_evidence_pages"] for x in items),
            "single_col_inversion_pages": sum(x["single_col_inversion_pages"] for x in items),
            "d5_scanned_true_count": sum(1 for x in items if x["d5_detected_scanned"]),
            "sparse_pages_tolerated_in_non_scanned": sum(
                x["sparse_pages_lt_50"] for x in items if not x["d5_detected_scanned"]
            ),
            "pooled_chars_per_ws_word": round(tot_chars / tot_words, 3) if tot_words else 0.0,
            "doc_weighted_mean_chars_per_ws_word": round(
                statistics.mean(x["chars_per_ws_word"] for x in items if x["chars_per_ws_word"] > 0), 3
            )
            if any(x["chars_per_ws_word"] > 0 for x in items)
            else 0.0,
        }

    d3_experiment = run_d3_parameter_experiment(docs_pages)

    payload = {
        "experiment_id": "EXP-M1.2",
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "pymupdf_version": pymupdf.__version__,
        "baseline_constants": {
            "D3_SPAN_WIDTH_RATIO": D3_SPAN_WIDTH_RATIO,
            "D3_CENTER_LEFT": D3_CENTER_LEFT,
            "D3_CENTER_RIGHT": D3_CENTER_RIGHT,
            "D3_LEFT_MAX_X1": D3_LEFT_MAX_X1,
            "D3_RIGHT_MIN_X0": D3_RIGHT_MIN_X0,
            "D5_SPARSE_PAGE_CHARS": D5_SPARSE_PAGE_CHARS,
            "D5_SCANNED_PAGE_RATIO": D5_SCANNED_PAGE_RATIO,
            "D5_MIN_CHAR_DENSITY": D5_MIN_CHAR_DENSITY,
        },
        "category_rollups": category_rollups,
        "d3_parameter_experiment": d3_experiment,
        "documents": details,
    }
    MEASUREMENTS_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    if summaries:
        fieldnames = list(summaries[0].keys())
        with SUMMARY_CSV_PATH.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(summaries)

    print(f"\nMeasurements saved to {MEASUREMENTS_PATH}")
    print(f"Summary CSV saved to {SUMMARY_CSV_PATH}")


if __name__ == "__main__":
    main()
