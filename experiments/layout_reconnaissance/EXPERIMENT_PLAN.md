# Experiment Plan: Layout Reconnaissance & Empirical Calibration (M1.2)

**Experiment ID:** EXP-M1.2  
**Status:** Executed & Audited (Corrective Pass Complete)  
**Target Environment:** Python 3.11.x, PyMuPDF (`pymupdf >= 1.24.0, < 2.0.0`)  
**Related Specifications:** [SYSTEM_ARCHITECTURE.md](../../SYSTEM_ARCHITECTURE.md) (§2.1–2.2), [M1_ARCHITECTURE.md](../../docs/M1_ARCHITECTURE.md) (D1–D7)

---

## 1. Core Engineering Question

> **Can we reliably reconstruct scientific-paper reading order using PyMuPDF's block coordinates (`page.get_text("blocks")`), vertical bands, and centerline-based spanning detection?**

Sub-questions evaluated empirically across real documents:
1. **D3 Spanning Thresholds (`width > 0.70 * W` or `x0 < 0.40 * W and x1 > 0.60 * W`)**:
   - Is `width > 0.70 * W` algebraically shadowed by `(x0 < 0.40 * W and x1 > 0.60 * W)` in normalized `[0, 1]` coordinates?
   - How do centerline bounds `(0.35, 0.65)`, `(0.40, 0.60)`, and `(0.45, 0.55)` alter spanning capture and non-spanning assignments?
2. **D3 Column Strategies & Reading-Order Reconstruction**:
   - How do `baseline_deadzone_left` (`x1 <= 0.55`), `explicit_ambiguous`, and `midpoint_tiebreak` (`(nx0+nx1)/2 < 0.50`) affect deadzone/gutter blocks?
   - What happens when vertical banding runs ungated on single-column pages versus gated (`prose_pair_overlap_2` vs `conservative_two_col`) and with `tag_footer_candidates` vs `retain_ordinary`?
   - Across a manual inspection sample (`16` pages), which discrepancies are real `semantic_prose_error` vs `footer_page_number_movement`, `figure_label_movement`, `equation_fragment_reordering`, `table_cell_reordering`, `author_affiliation_reordering`, or `margin_watermark_movement`?
3. **Image Block vs Embedded Image Measurement**:
   - Keeping `image_block_count` (`page.get_text("dict")["blocks"]` where `type == 1`) distinct from `embedded_image_count` (`page.get_images()`).
4. **D5 Document-Level Scanned Detection (`> 80%` pages `< 50` chars OR total density `< 100` chars/page)**:
   - Does D5 separate verified scanned/image-only fixtures from born-digital scientific papers (including papers with visual-heavy appendix pages)?
5. **D7 Text Composition & Provisional Budget (~4.0 chars/token assumption; `1,600` chars)**:
   - Measure transparent Unicode-aware character, word, non-ASCII letter (Greek/math), underscore, and symbol densities without adding ML tokenizers (actual BGE WordPiece tokenizer validation belongs to M2).

---

## 2. Corpus Design, Licensing & Reproducibility Policy

### 2.1 Final Corpus Size & Distribution: **17 PDFs**
Selected intentionally (not randomly) within the 12–20 PDF benchmark band:

| Category ID | Count | Purpose & Structural Features Tested |
| :--- | :---: | :--- |
| `two_column` | **5** | IEEE/CVPR/ICML/ACL 2-column scientific papers with dense equations, tables, figure captions, and bibliography columns. |
| `single_column` | **5** | ICLR/NeurIPS single-column papers (`1706.03762`, `1412.6980`, `2006.11239`, `2010.11929`, `1312.6114`) with equations, diagrams, author grids, and sparse appendix galleries. |
| `mixed_layout` | **5** | Papers with multi-block full-width Page-1 headers or wide tables/diagrams bisecting two-column body text. |
| `scanned_image_only` | **2** | Separately sourced, license-verified image-only / scanned PDFs (`MIT-0` 2-page non-selectable fixture + `Public Domain` 6-page scanned fixture). |

### 2.2 License-Aware Reproducibility Policy
1. **Do Not Redistribute Restricted arXiv Binaries in Git**: The 15 arXiv PDFs carry `http://arxiv.org/licenses/nonexclusive-distrib/1.0/`, which grants arXiv hosting rights while leaving copyright with authors. Downloaded binaries in `corpus/pdfs/*.pdf` are **gitignored** via `.gitignore`.
2. **Permissively Licensed / Public-Domain Scanned Fixtures**: Both `scanned_image_only` documents carry explicit per-repository or per-file license verification (`MIT-0` `LICENSE` for `SampleStatement.pdf`; `SPDX: public-domain` in `ocrmypdf/OCRmyPDF` `REUSE.toml` for `multipage.pdf`). All binary PDFs remain gitignored under the uniform `corpus/pdfs/*.pdf` rule and are reproduced identically via `fetch_arxiv.py` + SHA-256 verification against `corpus/manifest.json`.
3. **Commit Reproducible Provenance & Telemetry**: `fetch_arxiv.py`, `corpus/manifest.json` (with `source_url`, `pdf_url`, `license`, `license_evidence_url`, `retrieved_at`, `sha256`, `redistribution_policy`), `layout_probe.py`, `test_layout_probe.py`, `results/measurements.json`, `results/summary.csv`, `results/manual_reading_order_annotations.json`, and `FINDINGS.md` are retained in Git.

---

## 3. Experimental Pipeline & Tooling

1. **`fetch_arxiv.py`**: Reproducibly fetches all 17 PDFs, extracts official arXiv Atom/abstract licenses and verified non-arXiv license evidence, validates `%PDF-` magic headers, page/char/image counts, SHA-256 digests, and writes `corpus/manifest.json`.
2. **`layout_probe.py`**: Extracts structured text/image blocks (`get_text("blocks")` + `get_text("dict")`), runs the fixed `_emit_band()` y0-based ambiguous insertion, evaluates the 4-axis D3 parameter matrix, computes zero-drop Unicode text composition, and writes `results/measurements.json` and `results/summary.csv`.
3. **`test_layout_probe.py`**: Focused `pytest` suite covering `_emit_band()` edge cases, column strategies, footer retention, zero-drop Unicode/Greek/math partitioning, and `dict` image block detection.
4. **`results/manual_reading_order_annotations.json` & `FINDINGS.md`**: Manual 16-page inspection separating semantic prose errors from footer/figure/equation/table/author/watermark artifacts, plus calibrated findings distinguishing measured facts, derived statistics, manually inspected observations, hypotheses, recommendations, and limitations.
