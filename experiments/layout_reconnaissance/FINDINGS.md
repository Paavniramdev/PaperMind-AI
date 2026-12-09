# Layout Reconnaissance Findings Report (EXP-M1.2)

**Experiment ID:** EXP-M1.2 (Post-Audit Corrective Pass)  
**PyMuPDF Version Measured:** `1.28.2`  
**Corpus Size:** 17 PDFs across 4 categories (251 total pages, 8,015 extracted text blocks)  
**Artifacts:** [EXPERIMENT_PLAN.md](EXPERIMENT_PLAN.md), [manifest.json](corpus/manifest.json), [measurements.json](results/measurements.json), [summary.csv](results/summary.csv), [manual_reading_order_annotations.json](results/manual_reading_order_annotations.json)

---

## Epistemic Labeling Legend

To preserve strict technical accuracy, claims in this report are categorized as:
- **[Measured Fact]**: Observed directly from deterministic code execution over the 17 PDFs.
- **[Derived Statistic]**: Calculated from measured counts (always specifying **doc-weighted** vs **block-weighted** denominator).
- **[Manual Observation]**: Verified by inspecting actual block coordinates and rendered page structure (in the 16-page annotation sample or targeted dumps).
- **[Hypothesis / Trade-off]**: Engineering explanation inferred from evidence, requiring validation during M1.3/M2.
- **[Recommendation]**: Proposed M1.3 / M2 action (note: `docs/M1_ARCHITECTURE.md` D3/D7 constants remain **unchanged** by M1.2).
- **[Limitation]**: Boundary on what M1.2 does not prove.

---

## 1. Executive Answer to the Engineering Question

> **Question:** *Can we reliably reconstruct scientific-paper reading order using PyMuPDF's block coordinates, vertical bands, and centerline-based spanning detection?*

**[Hypothesis / Engineering Conclusion]:** **Conditionally YES on predominant two-column and mixed-layout body pages, provided column splitting is gated at the page level and bottom centered footers are handled separately — NO when baseline D3 banding runs ungated on single-column papers.**

Key verified takeaways:
1. **[Measured Fact]** Across the 17-PDF corpus (251 pages, 8,015 text blocks), unguarded baseline D3 produced geometric `L->R` vertical (`y0`) inversions on **39 of 91** `single_column` pages, **2 of 58** `two_column` pages, and **3 of 94** `mixed_layout` pages (**44 pages total**).
2. **[Manual Observation]** Manual inspection of 16 stratified pages (`results/manual_reading_order_annotations.json`) demonstrates that geometric `y0` inversions are **not** equivalent to semantic reading-order corruption: only **2 of 16** sampled pages (`arxiv_1412_6980` p. 3, `arxiv_1312_6114` p. 2) had semantic prose/heading ordering errors under baseline D3, whereas **4 of 16** exhibited centered footer (`'1'`, `'4'`) movement (`batchnorm p. 1`, `resnet p. 4`, `densenet p. 1`, `attention p. 4`) and others involved diagram labels (`attention p. 14`), table cells (`squad2 p. 3`), or equation fragments (`ddpm p. 2`).
3. **[Derived Statistic / Mathematical Proof]** On normalized `[0, 1]` coordinates with $0 \le nx_0 < nx_1 \le 1$, any block with `nw > 0.70` automatically satisfies `nx0 < 0.40 and nx1 > 0.60`. Thus `nw > 0.70` is strictly redundant dead logic whenever the `(0.40, 0.60)` centerline rule is active.
4. **[Measured Fact / Limitation]** D5 achieved **17/17 benchmark separation** on this corpus (15 text-based arXiv PDFs vs 2 image-only/partial-artifact PDFs); however, this is benchmark separation on $N=2$ scanned fixtures, **not** general 100% scanned-detection accuracy.
5. **[Limitation / M2 Boundary]** Transparent Unicode character/word/symbol telemetry confirms elevated non-ASCII Greek letter (`1.54%–1.59%` of non-whitespace chars) and symbol (`8.40%–8.93%`) density in math-heavy papers, **but M1.2 cannot measure `BAAI/bge-small-en-v1.5` WordPiece tokens without violating M1's zero-ML dependency boundary**. Therefore, D7's `1,600`-character budget remains **provisional** pending M2 tokenizer validation; the earlier uncalibrated `1,400`-character recommendation is **withdrawn**.

---

## 2. Final Corpus Composition, Licensing & Reproducibility

- **License-Aware Storage Policy:** Binary PDFs reside locally under `corpus/pdfs/` and are excluded from Git via `.gitignore` (`experiments/layout_reconnaissance/corpus/pdfs/*.pdf`), so copyrighted `nonexclusive-distrib/1.0` arXiv papers are never redistributed in the repository while remaining 100% reproducible via [fetch_arxiv.py](fetch_arxiv.py) and SHA-256 verification in [manifest.json](corpus/manifest.json).
- **License Audit Outcomes:**
  - **15 Born-Digital arXiv Papers (`5 two_column`, `5 single_column`, `5 mixed_layout`):** Verified against official arXiv `/abs/<id>` metadata as `http://arxiv.org/licenses/nonexclusive-distrib/1.0/` (hosting license; copyright remains with authors).
  - **`scanned_aws_sample_statement` (`2` pages):** Explicitly licensed `MIT-0` inside `aws-samples/amazon-textract-large-scale-selectable-pdf` (`LICENSE` verified). *Physical provenance note:* Internal PDF metadata (`Word`, `macOS Quartz PDFContext`, `2` raw whitespace chars/page, `1` font entry/page, two `690x533` embedded screenshots) shows this is a non-selectable **screenshot-in-Word PDF export**, not an optical physical scan.
  - **`scanned_ocrmypdf_multipage_pd` (`6` pages):** Replaced the earlier unverified Fujitsu fixture (`sha256=5d3d...72c`, removed only after replacement verification) with `tests/resources/multipage.pdf` from `ocrmypdf/OCRmyPDF`. Verified per-file **`SPDX-License-Identifier: public-domain`** (`SPDX-FileCopyrightText: Public domain`) in `REUSE.toml`. Contains 0 characters on 5/6 pages (`83.33%`) and a 111-stripped-char (`122` raw) partial OCR fragment on Page 4, with 1 raster image block per page (`6` total).

---

## 3. Corrected Measurement Results (Document-Weighted vs Block-Weighted)

### 3.1 Category Rollup Metrics (`[Measured Fact]` & `[Derived Statistic]`)

Both **doc-weighted** (unweighted arithmetic mean across documents in category) and **block-weighted** (pooled across all blocks in category) statistics are reported explicitly to eliminate denominator ambiguity:

| Category | Docs | Pages | Text Blocks | Dict Image Blocks | Embedded Images | Spanning Frac (Doc-Mean / Pooled) | Ambig Frac (Doc-Mean / Pooled) | Deadzone Captured `[0.45,0.55]` | 2-Col Evidence Pages | Single-Col Inversion Pgs | D5 Scanned Flagged | Chars/Word (Doc-Mean / Pooled) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `two_column` | 5 | 58 | 1,705 | 292 | 16 | 0.0597 / 0.0540 | 0.0147 / 0.0111 | 93 | 49 / 58 | 2 | 0 / 5 | 6.196 / 6.205 |
| `single_column` | 5 | 91 | 2,992 | 331 | 331 | 0.3198 / 0.3132 | 0.0258 / 0.0254 | 306 | 11 / 91 | **39** | 0 / 5 | 6.253 / 6.257 |
| `mixed_layout` | 5 | 94 | 3,313 | 190 | 128 | 0.0588 / 0.0552 | 0.0010 / 0.0012 | 137 | 86 / 94 | 3 | 0 / 5 | 6.366 / 6.319 |
| `scanned_image_only` | 2 | 8 | 5 | 8 | 8 | 0.3000 / 0.6000 | 0.0000 / 0.0000 | 0 | 0 / 8 | 0 | **2 / 2** | 4.952 / 5.286 |
| **Total Corpus** | **17** | **251** | **8,015** | **821** | **483** | — | — | **536** | **146 / 251** | **44** | **2 / 17** | — |

### 3.2 Image-Block Metric Definitions & Key Observation

- **`image_block_count`:** Count of `type == 1` blocks returned by `page.get_text("dict")["blocks"]` (raster regions surfaced during structured text/layout extraction).
- **`embedded_image_count`:** Count of unique image XObjects referenced on the page via `page.get_images()`.
- **`[Measured Fact]` Why These Differ:** In `arxiv_1502_03167` (`276` dict image blocks vs `0` page XObjects) and `arxiv_1907_11692` (`54` vs `0`), PDF plots/Form XObjects expose inline/rasterized regions in `get_text("dict")` without appearing in top-level `page.get_images()`, whereas `arxiv_1810_04805` (`38` vs `34`) and `arxiv_1704_04861` (`13` vs `9`) crop or reuse XObjects across multiple layout blocks. For `scanned_aws_sample_statement` (`2` vs `2`) and `scanned_ocrmypdf_multipage_pd` (`6` vs `6`), both metrics match 1 raster image per page.

### 3.3 Per-Document Geometry, Block Counts, Width Distributions & Fonts (`[Measured Fact]`)

| `doc_id` | Cat | Pgs | Blocks/Pg (`min/med/max`) | Total Blk | `norm_w` (`min/p25/med/p75/max`) | `imgBlk` / `embImg` | Chars/Pg (Stripped) | S / L / R / A Frac | Fonts (`body/min/max pt`) | Chars/Word | Non-ASCII Alpha % | Sym/Punct % |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `arxiv_1502_03167` | `2-col` | 11 | 6 / 28 / 74 | 328 | .004/.061/.344/.374/.813 | 276 / 0 | 4,136.3 | .021/.509/.470/.000 | 10.0 / 4.33 / 20.0 | 6.094 | 0.53% | 6.39% |
| `arxiv_1512_03385` | `2-col` | 12 | 16 / 26 / 126 | 535 | .004/.025/.045/.386/.809 | 0 / 0 | 4,951.1 | .026/.619/.350/.006 | 10.0 / 3.34 / 20.0 | 6.057 | 0.23% | 7.95% |
| `arxiv_1608_06993` | `2-col` | 9 | 9 / 40 / 85 | 359 | .003/.015/.069/.386/.809 | 6 / 6 | 4,910.1 | .033/.435/.513/.020 | 10.0 / 3.34 / 20.0 | 6.106 | 0.38% | 7.05% |
| `arxiv_2004_10934` | `2-col` | 17 | 7 / 21 / 31 | 330 | .008/.358/.379/.386/.809 | 8 / 8 | 4,096.1 | .146/.464/.382/.009 | 10.0 / 5.98 / 20.0 | 6.458 | 0.25% | 8.93% |
| `arxiv_1806_03822` | `2-col` | 9 | 1 / 15 / 47 | 153 | .021/.302/.367/.367/.762 | 2 / 2 | 2,934.3 | .072/.490/.399/.039 | 10.9 / 5.98 / 20.0 | 6.267 | 0.12% | 6.04% |
| `arxiv_1706_03762` | `1-col` | 15 | 8 / 21 / 110 | 539 | .008/.020/.020/.580/.652 | 3 / 3 | 2,632.2 | .325/.406/.258/.011 | 10.0 / 4.98 / 20.0 | 6.480 | 0.06% | 5.72% |
| `arxiv_1412_6980` | `1-col` | 15 | 13 / 34 / 149 | 766 | .005/.021/.047/.233/.647 | 0 / 0 | 2,792.6 | .179/.518/.273/.030 | 9.7 / 2.92 / 20.0 | 5.871 | 1.54% | 8.86% |
| `arxiv_2006_11239` | `1-col` | 25 | 2 / 13 / 65 | 605 | .006/.027/.173/.616/.651 | 22 / 22 | 2,159.7 | .395/.398/.177/.030 | 10.0 / 4.98 / 20.0 | 6.358 | 0.78% | 7.40% |
| `arxiv_2010_11929` | `1-col` | 22 | 11 / 24.5 / 83 | 632 | .004/.016/.188/.631/.647 | 300 / 300 | 3,050.5 | .389/.459/.136/.016 | 10.0 / 3.04 / 20.0 | 6.337 | 0.23% | 6.48% |
| `arxiv_1312_6114` | `1-col` | 14 | 11 / 35.5 / 54 | 450 | .007/.018/.108/.581/.647 | 6 / 6 | 2,959.4 | .311/.447/.200/.042 | 10.0 / 3.09 / 20.0 | 6.219 | 1.59% | 8.40% |
| `arxiv_1810_04805` | `mixed` | 16 | 11 / 23 / 49 | 437 | .004/.232/.348/.367/.762 | 38 / 34 | 4,006.3 | .037/.515/.449/.000 | 10.9 / 3.05 / 20.0 | 6.314 | 0.30% | 6.41% |
| `arxiv_1907_11692` | `mixed` | 13 | 12 / 20 / 44 | 287 | .045/.349/.367/.367/.763 | 54 / 0 | 3,746.3 | .115/.481/.401/.004 | 10.9 / 5.58 / 20.0 | 6.443 | 0.27% | 6.14% |
| `arxiv_1910_03771` | `mixed` | 8 | 11 / 14.5 / 49 | 185 | .045/.349/.367/.370/.765 | 6 / 6 | 3,896.5 | .060/.481/.460/.000 | 11.0 / 5.98 / 20.0 | 6.711 | 0.28% | 5.85% |
| `arxiv_1704_04861` | `mixed` | 9 | 13 / 22 / 38 | 200 | .008/.230/.386/.386/.718 | 13 / 9 | 3,956.3 | .030/.520/.450/.000 | 10.0 / 5.27 / 22.45 | 6.076 | 0.40% | 6.41% |
| `arxiv_2103_00020` | `mixed` | 48 | 6 / 30.5 / 318 | 2,204 | .004/.015/.092/.382/.798 | 79 / 79 | 4,671.0 | .053/.554/.391/.001 | 10.1 / 0.98 / 20.0 | 6.286 | 0.27% | 7.18% |
| `scanned_aws_sample_statement` | `scan` | 2 | 0 / 0 / 0 | 0 | — | 2 / 2 | 0.0 (raw 4) | — | — | — | — | — |
| `scanned_ocrmypdf_multipage_pd` | `scan` | 6 | 0 / 0 / 5 | 5 | .034/.075/.805/.935/.965 | 6 / 6 | 18.5 (raw 122) | .600/.200/.200/.000 | 11.0 / 10.0 / 28.0 | 5.286 | — | 21.79% |

---

## 4. D3 Multi-Axis Parameter Experiment Results (`[Measured Fact]`)

Replacing the algebraically redundant width sweep (`nw > 0.70` vs centerline `(0.40, 0.60)`), `layout_probe.py` evaluated centerline bounds, column strategies, page-level gating, and footer handling directly:

### 4.1 Centerline Spanning Bounds × Column Classification Strategy (Ungated, Retain Ordinary)

| Centerline Bounds | Column Strategy | `two_column` (`S / L / R / A / inv`) | `single_column` (`S / L / R / A / inv`) | `mixed_layout` (`S / L / R / A / inv`) |
| :--- | :--- | :---: | :---: | :---: |
| `(0.35, 0.65)` | `baseline_deadzone_left` | 86 / 882 / 712 / 25 / 59 | 882 / 1,348 / 631 / 131 / 85 | 179 / 1,778 / 1,348 / 8 / 103 |
| `(0.35, 0.65)` | `explicit_ambiguous` | 86 / 789 / 712 / **118** / 59 | 882 / 1,042 / 631 / **437** / 80 | 179 / 1,641 / 1,348 / **145** / 103 |
| `(0.35, 0.65)` | `midpoint_tiebreak` | 86 / 867 / 752 / 0 / 60 | 882 / 1,253 / 857 / 0 / 91 | 179 / 1,670 / 1,464 / 0 / 104 |
| `(0.40, 0.60)` | `baseline_deadzone_left` | 92 / 882 / 712 / 19 / 63 | 937 / 1,348 / 631 / 76 / 90 | 183 / 1,778 / 1,348 / 4 / 103 |
| `(0.40, 0.60)` | `explicit_ambiguous` | 92 / 789 / 712 / **112** / 63 | 937 / 1,042 / 631 / **382** / 85 | 183 / 1,641 / 1,348 / **141** / 103 |
| `(0.40, 0.60)` | `midpoint_tiebreak` | 92 / 863 / 750 / 0 / 63 | 937 / 1,218 / 837 / 0 / 93 | 183 / 1,668 / 1,462 / 0 / 103 |
| `(0.45, 0.55)` | `baseline_deadzone_left` | 111 / 882 / 712 / 0 / 64 | 1,013 / 1,348 / 631 / 0 / 107 | 187 / 1,778 / 1,348 / 0 / 103 |
| `(0.45, 0.55)` | `explicit_ambiguous` | 111 / 789 / 712 / 93 / 64 | 1,013 / 1,042 / 631 / 306 / 102 | 187 / 1,641 / 1,348 / 137 / 103 |
| `(0.45, 0.55)` | `midpoint_tiebreak` | 111 / 855 / 739 / 0 / 65 | 1,013 / 1,165 / 814 / 0 / 105 | 187 / 1,665 / 1,461 / 0 / 103 |

### 4.2 Page-Level Gating × Footer Handling (`(0.40, 0.60)`, Selected Combinations)

| Column Strategy | Gating Mode | Footer Mode | `single_col` Gated / FP Pgs / Inv | `two_col` Gated / FN Proxy Pgs / Inv | `mixed` Gated / FN Proxy Pgs / Inv | Footers Tagged (`2col/1col/mix`) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `baseline_deadzone_left` | `ungated` | `retain_ordinary` | 91/91 / 50 / 90 | 58/58 / 0 / 63 | 94/94 / 0 / 103 | 0 / 0 / 0 |
| `baseline_deadzone_left` | `ungated` | `tag_footer_candidates` | 91/91 / 49 / 87 | 58/58 / 0 / 63 | 94/94 / 0 / 103 | 41 / 93 / 1 |
| `explicit_ambiguous` | `prose_pair_overlap_2` | `retain_ordinary` | **11/91 / 11 / 22** | 49/58 / 0 / 61 | 86/94 / 0 / 99 | 0 / 0 / 0 |
| `explicit_ambiguous` | `prose_pair_overlap_2` | `tag_footer_candidates` | **11/91 / 11 / 22** | 49/58 / 0 / 61 | 86/94 / 0 / 99 | 41 / 93 / 1 |
| `explicit_ambiguous` | `conservative_two_col` | `tag_footer_candidates` | **0/91 / 0 / 0** | 46/58 / **3** / 58 | 83/94 / **3** / 96 | 41 / 93 / 1 |
| `midpoint_tiebreak` | `prose_pair_overlap_2` | `retain_ordinary` | 13/91 / 13 / 24 | 49/58 / 0 / 61 | 86/94 / 0 / 99 | 0 / 0 / 0 |
| `midpoint_tiebreak` | `conservative_two_col` | `tag_footer_candidates` | **0/91 / 0 / 0** | 46/58 / **3** / 58 | 83/94 / **3** / 96 | 41 / 93 / 1 |

### 4.3 Critical Trade-Off Analysis (`[Manual Observation]` & `[Hypothesis]`)

- **Do NOT blindly minimize inversions:** Tightening `prose_pair_overlap_2` $\to$ `conservative_two_col` drives `single_column` false positives from `11/91` to **`0/91`**, **but introduces `3` candidate false-negative pages in `two_column` (`resnet p. 4`, etc.) and `3` in `mixed_layout` (`hf_transformers p. 3`, etc.)**.
- **Concrete False-Negative Example (`arxiv_1512_03385` p. 4):** The Left half contains Figure 3 (`109` short `<40`-char diagram layer blocks), while the Right column contains full paragraphs (`#110–#118`). Under `conservative_two_col`, requiring `>=40`-char prose blocks on *both* sides misses Figure 3 vs Right-column prose, causing top-to-bottom fallback to **interleave Right-column paragraphs into the middle of Figure 3** (`semantic_prose_error = 1`).
- **Footer Tagging Benefit:** Without discarding blocks, `tag_footer_candidates` cleanly isolates `41` bottom-centered numbers in `two_column` and `93` in `single_column`, eliminating the centered `'1'` footer insertion between Left and Right columns (`arxiv_1502_03167` p. 1, `arxiv_1512_03385` p. 4, `arxiv_1608_06993` p. 1) and fixing `arxiv_1706_03762` p. 4's footer jump.
- **`_emit_band()` Fix Verified:** Fixing `_emit_band()` (`layout_probe.py`) to insert `ambiguous` blocks monotonically by `(y0, x0, index)` while retaining `role='ambiguous'` fixed trailing-append distortion (e.g., `densenet p. 1` author `#10..12`, `attention p. 1` header `#1`).

---

## 5. Manual Reading-Order Validation Summary (16 Stratified Pages)

Full per-page block mappings, simulated sequences, and separated discrepancy taxonomies are recorded in [manual_reading_order_annotations.json](results/manual_reading_order_annotations.json):

- **Sample Breakdown (`16` pages):** `two_column` (`5` pages), `single_column` (`6` pages: `4` heuristic-flagged, `2` non-flagged), `mixed_layout` (`5` pages).
- **Baseline (`ungated, retain_ordinary`) Discrepancy Separation:**
  - `semantic_prose_error`: **2 / 16 pages** (`arxiv_1412_6980` p. 3 heading `#5` jumping ahead of math `#2,#4`; `arxiv_1312_6114` p. 2 sentence tail `#7` preceding prefix `#6` due to vertical-midpoint band split).
  - `footer_page_number_movement`: **4 / 16 pages** (`batchnorm p. 1`, `resnet p. 4`, `densenet p. 1`, `attention p. 4`).
  - `table_cell_reordering`: **3 / 16 pages** (`batchnorm p. 11`, `squad2 p. 3`, `hf_transformers p. 3`).
  - `author_affiliation_reordering`: **3 / 16 pages** (`batchnorm p. 1`, `densenet p. 1`, `attention p. 1`).
  - `figure_label_movement` / `equation_fragment_reordering` / `margin_watermark_movement`: Present on diagram/math/arXiv-stamp pages without breaking continuous prose flow.
- **Gated + Footer-Tagged (`conservative_two_col, tag_footer_candidates`) Effect:** Eliminated both baseline `semantic_prose_error` cases (`adam p. 3`, `vae p. 2`) and all `4` footer movements, while introducing **1** false-negative prose-interleaving regression on `resnet p. 4` (left diagram vs right prose).

---

## 6. Corrected D5 Scanned-Detection Observations

- **`[Measured Fact]` Benchmark Separation (`17 / 17` on Corpus):**
  - `scanned_aws_sample_statement` (`2` pages): `0` stripped chars (`4` raw whitespace chars), `0.0` chars/page, `1.0` sparse ratio $\to$ **`d5_detected_scanned = True`**.
  - `scanned_ocrmypdf_multipage_pd` (`6` pages): `0` chars on 5/6 pages (`sparse_page_ratio = 0.8333 > 0.80`), `111` stripped (`122` raw) residual artifact chars on Page 4 (`18.5` stripped chars/page `< 100`) $\to$ **`d5_detected_scanned = True`**.
  - All `15` born-digital arXiv PDFs (`243` pages): `2,159.7 – 4,951.1` stripped chars/page (`0` sparse pages `< 50` chars; lowest page = `51` chars on `arxiv_2006_11239` pp. 17 & 25) $\to$ **`d5_detected_scanned = False`**.
- **`[Limitation]` Explicit D5 Boundaries:**
  1. Small scanned sample ($N=2$ documents, $8$ pages); does **not** prove general 100% accuracy across unseen wild scans.
  2. One fixture (`SampleStatement.pdf`) is a non-selectable screenshot export inside Word containing `4` whitespace characters rather than an optical scan.
  3. Scanned documents with full-page OCR text layers or running headers exceeding `50` chars on $> 20\%$ of pages and `>= 100` chars/page overall can evade D5 detection (documented trade-off in M1 D5).

---

## 7. Corrected D7 Text Composition & Budget Status

- **`[Measured Fact]` Zero-Drop Unicode Telemetry:** `measure_text_composition()` (`layout_probe.py`) partitions every non-whitespace character across the `15` born-digital PDFs with zero dropped Greek/Unicode letters or underscores (`ascii_alpha + non_ascii_alpha + digits + underscores + symbol_punct == non_ws_chars`):
  - `chars_per_ws_word`: `5.871` (`arxiv_1412_6980` Adam) to `6.711` (`arxiv_1910_03771` HF Transformers); category pooled ratios: `two_column = 6.205`, `single_column = 6.257`, `mixed_layout = 6.319`.
  - Math-heavy documents carry `0.78%–1.59%` non-ASCII alphabetic characters (Greek `α, β, θ, μ, σ, ζ`, etc.) and `7.40%–8.93%` symbol/punctuation characters (`Adam`, `VAE`, `DDPM`, `YOLOv4`).
- **`[Limitation & Status]`:** Per M1 boundary rules, M1.2 adds zero ML/tokenizer libraries (`transformers`, `tiktoken`, `torch`). **The earlier `1,400`-character revision recommendation based on a buggy regex heuristic is withdrawn.** D7's `1,600`-character target (~400 tokens nominal, `200`-char overlap) remains **provisional** in `docs/M1_ARCHITECTURE.md` and must be benchmarked against the actual `BAAI/bge-small-en-v1.5` (`BertTokenizerFast`) tokenizer in **Milestone 2**.

---

## 8. Actionable Recommendations for M1.3 / M2 (Non-Binding Until M1.3 Design Review)

1. **`[Recommendation]` M1.3 Page-Level Gating Refinement:** Combine vertical column-pair gating with non-prose column-extent awareness (counting bounding-box vertical span coverage of *any* narrow blocks across `x=0.50`, not solely `>=40`-char prose paragraphs) so `resnet p. 4` (left diagram vs right prose) stays protected while `single_column` papers (`0/91` FP) fall back to `(y0, x0)`.
2. **`[Recommendation]` M1.3 Deadzone & Footer Handling:** In two-column pages, handle centered bottom numeric footers (`ny0 >= 0.88`, matching `^\d{1,4}$` or narrow centered `[0.45, 0.55]`) outside the Left-column stream so page numbers never split Left and Right body columns, and break interior deadzone ties explicitly rather than absorbing `[0.45, 0.55]` blindly into `left`.
3. **`[Recommendation]` Keep `docs/M1_ARCHITECTURE.md` D3/D7 Unchanged in M1.2:** Apply M1.3 parser refinements when implementing M1.3 and run exact BGE WordPiece chunk-token verification in M2 before finalizing D7.
