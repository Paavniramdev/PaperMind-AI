"""Focused unit tests for M1.2 layout reconnaissance probe (experiments/layout_reconnaissance).

Covers:
  - _emit_band() ambiguous-block ordering (vertical insertion, equal y0 ties, shuffling determinism, empty categories)
  - classify_block_d3() across column strategies, centerline thresholds, and non-destructive footer tagging
  - measure_text_composition() zero-drop Unicode/Greek/math/underscore/citation invariance
  - Image block extraction from page.get_text("dict")["blocks"] vs page.get_images()
"""

from __future__ import annotations

import itertools
import sys
from pathlib import Path

import pymupdf
import pytest

EXPERIMENT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EXPERIMENT_DIR))

import layout_probe as lp  # noqa: E402


def _make_block(
    idx: int,
    nx0: float,
    ny0: float,
    nx1: float,
    ny1: float,
    text: str = "sample block text",
    W: float = 1000.0,
    H: float = 1000.0,
) -> lp.RawBlock:
    return lp.RawBlock(
        index=idx,
        x0=nx0 * W,
        y0=ny0 * H,
        x1=nx1 * W,
        y1=ny1 * H,
        nx0=nx0,
        ny0=ny0,
        nx1=nx1,
        ny1=ny1,
        nw=nx1 - nx0,
        text=text,
        char_count=len(text),
        line_count=text.count("\n") + 1,
    )


def test_emit_band_left_right_and_ambiguous_preserves_role() -> None:
    l1 = (_make_block(1, 0.10, 0.10, 0.45, 0.20, "L1"), "left", "left_col")
    l2 = (_make_block(2, 0.10, 0.30, 0.45, 0.40, "L2"), "left", "left_col")
    amb = (_make_block(3, 0.40, 0.22, 0.58, 0.28, "AMB"), "ambiguous", "straddles_deadzone_not_spanning")
    r1 = (_make_block(4, 0.52, 0.15, 0.88, 0.35, "R1"), "right", "right_col")

    res = lp._emit_band([r1, l2, amb, l1])
    ordered = res["ordered_items"]

    assert [item[0].text for item in ordered] == ["L1", "AMB", "L2", "R1"]
    assert ordered[1][1] == "ambiguous"


def test_emit_band_ambiguous_between_vertically_separated_blocks() -> None:
    # Single side (left-only) + ambiguous strictly in the vertical middle
    l_top = (_make_block(0, 0.12, 0.10, 0.48, 0.18, "TOP"), "left", "left_col")
    amb_mid = (_make_block(1, 0.42, 0.35, 0.57, 0.42, "MID"), "ambiguous", "straddles")
    l_bot = (_make_block(2, 0.12, 0.60, 0.48, 0.70, "BOT"), "left", "left_col")

    res = lp._emit_band([l_bot, amb_mid, l_top])
    assert [t[0].text for t in res["ordered_items"]] == ["TOP", "MID", "BOT"]

    # Right-only + ambiguous strictly in the vertical middle
    r_top = (_make_block(3, 0.52, 0.10, 0.88, 0.18, "R_TOP"), "right", "right_col")
    r_bot = (_make_block(4, 0.52, 0.60, 0.88, 0.70, "R_BOT"), "right", "right_col")
    res_r = lp._emit_band([r_bot, amb_mid, r_top])
    assert [t[0].text for t in res_r["ordered_items"]] == ["R_TOP", "MID", "R_BOT"]


def test_emit_band_equal_y0_tie_breaking() -> None:
    b_left = (_make_block(5, 0.10, 0.25, 0.42, 0.30, "L_EQ"), "left", "left_col")
    b_amb = (_make_block(2, 0.42, 0.25, 0.57, 0.30, "AMB_EQ"), "ambiguous", "straddles")
    b_right = (_make_block(1, 0.60, 0.25, 0.88, 0.30, "R_EQ"), "right", "right_col")

    res = lp._emit_band([b_right, b_amb, b_left])
    # Equal y0 breaks ties strictly by x0: 0.10 < 0.42 < 0.60
    assert [t[0].text for t in res["ordered_items"]] == ["L_EQ", "AMB_EQ", "R_EQ"]

    # Equal y0 AND equal x0 breaks ties by PyMuPDF block index
    a1 = (_make_block(9, 0.42, 0.25, 0.57, 0.30, "IDX_9"), "ambiguous", "straddles")
    a2 = (_make_block(3, 0.42, 0.25, 0.57, 0.30, "IDX_3"), "ambiguous", "straddles")
    res_tie = lp._emit_band([a1, a2])
    assert [t[0].text for t in res_tie["ordered_items"]] == ["IDX_3", "IDX_9"]


def test_emit_band_deterministic_across_input_permutations() -> None:
    items = [
        (_make_block(1, 0.10, 0.10, 0.45, 0.18, "L1"), "left", "left_col"),
        (_make_block(2, 0.10, 0.40, 0.45, 0.50, "L2"), "left", "left_col"),
        (_make_block(3, 0.55, 0.12, 0.88, 0.25, "R1"), "right", "right_col"),
        (_make_block(4, 0.41, 0.28, 0.58, 0.34, "A1"), "ambiguous", "straddles"),
    ]
    baseline = [t[0].index for t in lp._emit_band(items)["ordered_items"]]
    for perm in itertools.permutations(items):
        assert [t[0].index for t in lp._emit_band(list(perm))["ordered_items"]] == baseline


def test_emit_band_empty_categories() -> None:
    assert lp._emit_band([])["ordered_items"] == []

    amb_only = [(_make_block(1, 0.42, 0.20, 0.58, 0.30, "ONLY_AMB"), "ambiguous", "straddles")]
    res_amb = lp._emit_band(amb_only)
    assert [t[0].text for t in res_amb["ordered_items"]] == ["ONLY_AMB"]
    assert res_amb["left_count"] == 0 and res_amb["right_count"] == 0 and res_amb["ambiguous_count"] == 1


def test_column_strategies_deadzone_handling_and_footer_retention() -> None:
    centered_abstract = _make_block(1, 0.46, 0.28, 0.54, 0.30, "Abstract")
    footer_num = _make_block(2, 0.495, 0.92, 0.505, 0.94, "12")

    assert lp.classify_block_d3(centered_abstract, column_strategy="baseline_deadzone_left")[0] == "left"
    assert lp.classify_block_d3(centered_abstract, column_strategy="explicit_ambiguous") == ("ambiguous", "inside_deadzone")
    assert lp.classify_block_d3(centered_abstract, column_strategy="midpoint_tiebreak")[0] in ("left", "right")

    # Under c_left=0.45, c_right=0.55, a slightly wider centered block [0.44, 0.56] is spanning
    wider_header = _make_block(3, 0.44, 0.20, 0.56, 0.24, "Author Header")
    assert lp.classify_block_d3(wider_header, c_left=0.40, c_right=0.60, column_strategy="explicit_ambiguous")[0] == "ambiguous"
    assert lp.classify_block_d3(wider_header, c_left=0.45, c_right=0.55, column_strategy="explicit_ambiguous")[0] == "spanning"

    # Footer candidate is tagged cleanly and retained in simulation output (never discarded)
    sim = lp.simulate_page_d3([centered_abstract, footer_num], footer_mode="tag_footer_candidates")
    assert sim["roles"]["footer_candidate"] == 1
    assert any(b.text == "12" for b, _, _ in sim["ordered"])


def test_measure_text_composition_zero_drop_unicode_and_math() -> None:
    cases = [
        "α β θ μ σ ζ",
        "self_attn_layer_norm_01",
        "∀ θ ∈ ℝ^d: E[v_t] = (1 − β_2) ∑_{i=1}^t β_2^{t-i} g_i^2 ≈ 0",
        "Résumé naïve café — citation [14], pp. 770–778.",
    ]
    for sample in cases:
        res = lp.measure_text_composition(sample)
        partition_sum = (
            res["ascii_alpha_chars"]
            + res["non_ascii_alpha_chars"]
            + res["digit_chars"]
            + res["underscore_chars"]
            + res["symbol_punct_chars"]
        )
        assert partition_sum == res["non_ws_chars"], f"Dropped characters in {sample!r}"

    greek_res = lp.measure_text_composition("α β θ μ σ ζ _ ∈ ∑")
    assert greek_res["non_ascii_alpha_chars"] == 6
    assert greek_res["underscore_chars"] == 1
    assert greek_res["symbol_punct_chars"] == 2
    assert greek_res["non_ws_chars"] == 9


def test_dict_image_block_extraction_vs_embedded_images(tmp_path: Path) -> None:
    # Build a synthetic single-page PDF containing one raster image so test stays self-contained
    pdf_path = tmp_path / "synthetic_img.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=200)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 10, 10), False)
    pix.clear_with(128)
    page.insert_image(pymupdf.Rect(20, 20, 100, 100), pixmap=pix)
    doc.save(pdf_path)
    doc.close()

    reopened = pymupdf.open(pdf_path)
    pg = reopened[0]
    dict_img_count = sum(1 for blk in pg.get_text("dict").get("blocks", []) if blk.get("type") == 1)
    emb_img_count = len(pg.get_images())
    reopened.close()

    assert dict_img_count == 1
    assert emb_img_count == 1
