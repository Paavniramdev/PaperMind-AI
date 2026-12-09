"""Fetch curated benchmark corpus for M1.2 Layout Reconnaissance (EXP-M1.2).

Downloads a deterministic, curated set of 17 PDFs across four layout categories:
  - two_column (5 arXiv papers)
  - single_column (5 arXiv papers)
  - mixed_layout (5 arXiv papers)
  - scanned_image_only (2 separately sourced, openly licensed image-only PDFs)

Records full provenance, exact arXiv/repository licenses, retrieval timestamps,
SHA-256 digests, and basic PyMuPDF sanity telemetry in corpus/manifest.json.

Usage:
    python fetch_arxiv.py
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pymupdf

EXPERIMENT_DIR = Path(__file__).resolve().parent
CORPUS_DIR = EXPERIMENT_DIR / "corpus"
PDF_DIR = CORPUS_DIR / "pdfs"
MANIFEST_PATH = CORPUS_DIR / "manifest.json"

USER_AGENT = "PaperMind-AI-LayoutRecon/1.0 (EXP-M1.2; educational/research benchmark)"
ARXIV_POLITE_DELAY_SEC = 0.6


@dataclass(frozen=True)
class CorpusTarget:
    doc_id: str
    category: str
    source_type: str  # "arxiv" | "github_raw"
    filename: str
    rationale: str
    arxiv_id: str | None = None
    pdf_url: str | None = None
    abs_url: str | None = None
    fallback_license: str | None = None
    license_evidence_url: str | None = None
    title_override: str | None = None
    authors_override: tuple[str, ...] = ()


CORPUS_TARGETS: tuple[CorpusTarget, ...] = (
    # ------------------------------------------------------------------
    # Category 1: two_column (5 papers)
    # Predominant 2-column scientific papers with dense math, figures, refs
    # ------------------------------------------------------------------
    CorpusTarget(
        doc_id="arxiv_1502_03167",
        category="two_column",
        source_type="arxiv",
        arxiv_id="1502.03167",
        filename="two_column__1502_03167_batchnorm.pdf",
        rationale="ICML 2-column template with dense normalization equations, algorithm boxes, and plots.",
    ),
    CorpusTarget(
        doc_id="arxiv_1512_03385",
        category="two_column",
        source_type="arxiv",
        arxiv_id="1512.03385",
        filename="two_column__1512_03385_resnet.pdf",
        rationale="CVPR 2-column computer vision paper with multi-column tables, architecture diagrams, and dense references.",
    ),
    CorpusTarget(
        doc_id="arxiv_1608_06993",
        category="two_column",
        source_type="arxiv",
        arxiv_id="1608.06993",
        filename="two_column__1608_06993_densenet.pdf",
        rationale="CVPR 2-column template testing column gutter stability across math and results tables.",
    ),
    CorpusTarget(
        doc_id="arxiv_2004_10934",
        category="two_column",
        source_type="arxiv",
        arxiv_id="2004.10934",
        filename="two_column__2004_10934_yolov4.pdf",
        rationale="2-column CV paper with heavy figures, bullet lists, and benchmark comparison tables.",
    ),
    CorpusTarget(
        doc_id="arxiv_1806_03822",
        category="two_column",
        source_type="arxiv",
        arxiv_id="1806.03822",
        filename="two_column__1806_03822_squad2.pdf",
        rationale="ACL 2-column NLP paper with linguistic examples, tables, and dense bibliography.",
    ),
    # ------------------------------------------------------------------
    # Category 2: single_column (5 papers)
    # Single-column templates testing top-to-bottom ordering & false L/R split resistance
    # ------------------------------------------------------------------
    CorpusTarget(
        doc_id="arxiv_1706_03762",
        category="single_column",
        source_type="arxiv",
        arxiv_id="1706.03762",
        filename="single_column__1706_03762_attention.pdf",
        rationale="NeurIPS single-column template with scaled dot-product equations, architecture figures, and attention visualizations.",
    ),
    CorpusTarget(
        doc_id="arxiv_1412_6980",
        category="single_column",
        source_type="arxiv",
        arxiv_id="1412.6980",
        filename="single_column__1412_6980_adam.pdf",
        rationale="ICLR single-column optimization paper with theorems, proofs, and pseudocode blocks.",
    ),
    CorpusTarget(
        doc_id="arxiv_2006_11239",
        category="single_column",
        source_type="arxiv",
        arxiv_id="2006.11239",
        filename="single_column__2006_11239_ddpm.pdf",
        rationale="NeurIPS single-column generative diffusion paper with very dense equation lines and sample grids.",
    ),
    CorpusTarget(
        doc_id="arxiv_2010_11929",
        category="single_column",
        source_type="arxiv",
        arxiv_id="2010.11929",
        filename="single_column__2010_11929_vit.pdf",
        rationale="ICLR single-column vision transformer paper with figures, appendix tables, and sparse visual pages.",
    ),
    CorpusTarget(
        doc_id="arxiv_1312_6114",
        category="single_column",
        source_type="arxiv",
        arxiv_id="1312.6114",
        filename="single_column__1312_6114_vae.pdf",
        rationale="ICLR single-column variational inference paper with multi-line derivations and appendices.",
    ),
    # ------------------------------------------------------------------
    # Category 3: mixed_layout (5 papers)
    # Full-width title/author/abstract headers & wide tables bisecting 2-column body text
    # ------------------------------------------------------------------
    CorpusTarget(
        doc_id="arxiv_1810_04805",
        category="mixed_layout",
        source_type="arxiv",
        arxiv_id="1810.04805",
        filename="mixed_layout__1810_04805_bert.pdf",
        rationale="NAACL template with Page-1 spanning header + wide pre-training diagrams/tables over 2-column prose.",
    ),
    CorpusTarget(
        doc_id="arxiv_1907_11692",
        category="mixed_layout",
        source_type="arxiv",
        arxiv_id="1907.11692",
        filename="mixed_layout__1907_11692_roberta.pdf",
        rationale="Mixed full-width Page-1 metadata/abstract header transitioning into 2-column body with full-width tables.",
    ),
    CorpusTarget(
        doc_id="arxiv_1910_03771",
        category="mixed_layout",
        source_type="arxiv",
        arxiv_id="1910.03771",
        filename="mixed_layout__1910_03771_hf_transformers.pdf",
        rationale="EMNLP template mixing multiple mid-page spanning tables/listings across 2-column text.",
    ),
    CorpusTarget(
        doc_id="arxiv_1704_04861",
        category="mixed_layout",
        source_type="arxiv",
        arxiv_id="1704.04861",
        filename="mixed_layout__1704_04861_mobilenets.pdf",
        rationale="2-column CV paper repeatedly bisected by full-width benchmark tables across multiple pages.",
    ),
    CorpusTarget(
        doc_id="arxiv_2103_00020",
        category="mixed_layout",
        source_type="arxiv",
        arxiv_id="2103.00020",
        filename="mixed_layout__2103_00020_clip.pdf",
        rationale="ICML 48-page paper mixing wide architecture diagrams, prompt tables, and 2-column analysis/appendices.",
    ),
    # ------------------------------------------------------------------
    # Category 4: scanned_image_only (2 separately sourced PDFs)
    # Explicitly sourced outside arXiv with recorded open licenses & verified 0 text layer
    # ------------------------------------------------------------------
    CorpusTarget(
        doc_id="scanned_aws_sample_statement",
        category="scanned_image_only",
        source_type="github_raw",
        pdf_url="https://raw.githubusercontent.com/aws-samples/amazon-textract-large-scale-selectable-pdf/main/selectable_pdf_infra/selectable_pdf_infra/lambda_layer/textracttools/tests/data/SampleStatement.pdf",
        abs_url="https://github.com/aws-samples/amazon-textract-large-scale-selectable-pdf",
        filename="scanned__aws_textract_sample_statement.pdf",
        fallback_license="MIT-0",
        license_evidence_url="https://raw.githubusercontent.com/aws-samples/amazon-textract-large-scale-selectable-pdf/main/LICENSE",
        title_override="Amazon Textract Selectable PDF — Sample Statement (Image-Only 2-Page Screenshot Export)",
        authors_override=("AWS Samples",),
        rationale="Multi-page (2 pages) image-only non-selectable PDF fixture authored inside AWS Samples (MIT-0).",
    ),
    CorpusTarget(
        doc_id="scanned_ocrmypdf_multipage_pd",
        category="scanned_image_only",
        source_type="github_raw",
        pdf_url="https://raw.githubusercontent.com/ocrmypdf/OCRmyPDF/main/tests/resources/multipage.pdf",
        abs_url="https://github.com/ocrmypdf/OCRmyPDF/blob/main/REUSE.toml",
        filename="scanned__ocrmypdf_multipage_pd.pdf",
        fallback_license="Public Domain (SPDX: public-domain)",
        license_evidence_url="https://raw.githubusercontent.com/ocrmypdf/OCRmyPDF/main/REUSE.toml",
        title_override="OCRmyPDF Public-Domain Multi-Page Scanned Test Fixture (6 Pages)",
        authors_override=("Public Domain (curated in ocrmypdf/OCRmyPDF REUSE.toml)",),
        rationale="Multi-page (6 pages) scanned raster PDF explicitly annotated Public Domain in REUSE.toml; 5/6 pages have 0 text and 1 page has a 111-char partial artifact.",
    ),
)


def fetch_arxiv_metadata(client: httpx.Client, arxiv_id: str) -> dict[str, Any]:
    """Query arXiv Atom API and abstract page for canonical title, authors, and license."""
    api_url = f"https://export.arxiv.org/api/query?id_list={arxiv_id}"
    resp = client.get(api_url)
    resp.raise_for_status()

    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(resp.text)
    entry = root.find("atom:entry", ns)
    if entry is None:
        raise RuntimeError(f"No Atom entry returned for arXiv ID {arxiv_id}")

    title_el = entry.find("atom:title", ns)
    published_el = entry.find("atom:published", ns)
    comment_el = entry.find("arxiv:comment", ns)
    title = re.sub(r"\s+", " ", (title_el.text or "").strip()) if title_el is not None else arxiv_id
    authors = [
        (a.find("atom:name", ns).text or "").strip()
        for a in entry.findall("atom:author", ns)
        if a.find("atom:name", ns) is not None
    ]
    categories = [c.attrib.get("term", "") for c in entry.findall("atom:category", ns)]

    # Scrape license link directly from official arXiv /abs page
    abs_url = f"https://arxiv.org/abs/{arxiv_id}"
    abs_resp = client.get(abs_url)
    abs_resp.raise_for_status()
    lic_match = re.search(
        r'class="abs-license".*?<a[^>]+href="([^"]+)"[^>]*>([^<]*)</a>',
        abs_resp.text,
        re.S | re.I,
    )
    if lic_match:
        license_url = lic_match.group(1).strip()
        license_label = re.sub(r"\s+", " ", lic_match.group(2).strip())
        if license_label.lower() == "view license":
            license_str = license_url
        else:
            license_str = f"{license_label} ({license_url})" if license_label else license_url
    else:
        lic_href = re.search(r'class="abs-license".*?href="([^"]+)"', abs_resp.text, re.S | re.I)
        license_str = lic_href.group(1).strip() if lic_href else "http://arxiv.org/licenses/nonexclusive-distrib/1.0/"

    return {
        "title": title,
        "authors": authors,
        "published": (published_el.text or "").strip() if published_el is not None else None,
        "arxiv_comment": re.sub(r"\s+", " ", (comment_el.text or "").strip()) if comment_el is not None else None,
        "arxiv_categories": categories,
        "abs_url": abs_url,
        "pdf_url": f"https://arxiv.org/pdf/{arxiv_id}",
        "license": license_str,
    }


def quick_pdf_sanity(pdf_path: Path) -> dict[str, Any]:
    """Validate PDF signature, page count, character count, and embedded raster image count."""
    data = pdf_path.read_bytes()
    if not data.startswith(b"%PDF-"):
        raise ValueError(f"Invalid PDF magic bytes in {pdf_path}")

    doc = pymupdf.open(pdf_path)
    try:
        page_count = len(doc)
        total_chars_stripped = sum(len((p.get_text("text") or "").strip()) for p in doc)
        total_chars_raw = sum(len(p.get_text("text") or "") for p in doc)
        sparse_pages = sum(1 for p in doc if len((p.get_text("text") or "").strip()) < 50)
        total_images = sum(len(p.get_images()) for p in doc)
    finally:
        doc.close()

    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "file_size_bytes": len(data),
        "page_count": page_count,
        "total_extracted_chars": total_chars_stripped,
        "total_extracted_chars_raw": total_chars_raw,
        "sparse_pages_lt_50": sparse_pages,
        "total_embedded_images": total_images,
    }


def main() -> None:
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": USER_AGENT}
    records: list[dict[str, Any]] = []

    with httpx.Client(headers=headers, timeout=45.0, follow_redirects=True) as client:
        for idx, target in enumerate(CORPUS_TARGETS, start=1):
            pdf_path = PDF_DIR / target.filename
            print(f"[{idx:02d}/{len(CORPUS_TARGETS)}] Processing {target.doc_id} ({target.category})...")

            if target.source_type == "arxiv":
                assert target.arxiv_id is not None
                meta = fetch_arxiv_metadata(client, target.arxiv_id)
                download_url = meta["pdf_url"]
                source_url = meta["abs_url"]
                title = meta["title"]
                authors = meta["authors"]
                license_info = meta["license"]
                license_evidence_url = meta["abs_url"]
                redistribution_note = (
                    "arXiv hosting license (nonexclusive-distrib/1.0): copyright remains with authors; "
                    "PDF binaries are gitignored and reproduced via fetch_arxiv.py rather than redistributed in git."
                    if "nonexclusive-distrib" in license_info
                    else "Verify arXiv open-access redistribution terms."
                )
                extra = {
                    "arxiv_id": target.arxiv_id,
                    "published": meta["published"],
                    "arxiv_comment": meta["arxiv_comment"],
                    "arxiv_categories": meta["arxiv_categories"],
                    "license_evidence_url": license_evidence_url,
                    "redistribution_policy": redistribution_note,
                }
                time.sleep(ARXIV_POLITE_DELAY_SEC)
            else:
                assert target.pdf_url is not None
                download_url = target.pdf_url
                source_url = target.abs_url or target.pdf_url
                title = target.title_override or target.doc_id
                authors = list(target.authors_override)
                license_info = target.fallback_license or "unspecified"
                extra = {
                    "license_evidence_url": target.license_evidence_url or source_url,
                    "redistribution_policy": "Permissively licensed / Public Domain source; kept gitignored under unified corpus/pdfs/*.pdf rule and reproducible via fetch_arxiv.py.",
                }

            if not pdf_path.exists() or pdf_path.stat().st_size == 0:
                resp = client.get(download_url)
                resp.raise_for_status()
                if not resp.content.startswith(b"%PDF-"):
                    raise RuntimeError(f"Downloaded content from {download_url} is not a valid PDF")
                pdf_path.write_bytes(resp.content)
                retrieved_at = datetime.now(timezone.utc).isoformat()
                if target.source_type == "arxiv":
                    time.sleep(ARXIV_POLITE_DELAY_SEC)
            else:
                retrieved_at = datetime.fromtimestamp(
                    pdf_path.stat().st_mtime, tz=timezone.utc
                ).isoformat()

            sanity = quick_pdf_sanity(pdf_path)

            if target.category == "scanned_image_only":
                density = sanity["total_extracted_chars"] / max(sanity["page_count"], 1)
                sparse_ratio = sanity["sparse_pages_lt_50"] / max(sanity["page_count"], 1)
                if density >= 50.0 and sparse_ratio <= 0.80:
                    raise RuntimeError(
                        f"Scanned PDF target {target.doc_id} unexpectedly contains dense text "
                        f"(density={density:.1f} chars/pg, sparse_ratio={sparse_ratio:.2f})!"
                    )

            record: dict[str, Any] = {
                "doc_id": target.doc_id,
                "category": target.category,
                "source_type": target.source_type,
                "title": title,
                "authors": authors,
                "source_url": source_url,
                "pdf_url": download_url,
                "license": license_info,
                "retrieved_at": retrieved_at,
                "relative_pdf_path": f"corpus/pdfs/{target.filename}",
                "selection_rationale": target.rationale,
                **extra,
                **sanity,
            }
            records.append(record)
            print(
                f"    -> pages={sanity['page_count']}, chars={sanity['total_extracted_chars']}, "
                f"images={sanity['total_embedded_images']}, license={license_info[:50]}"
            )

    manifest = {
        "experiment_id": "EXP-M1.2",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_documents": len(records),
        "category_counts": {
            cat: sum(1 for r in records if r["category"] == cat)
            for cat in ("two_column", "single_column", "mixed_layout", "scanned_image_only")
        },
        "documents": records,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nManifest written successfully to {MANIFEST_PATH} ({len(records)} documents).")


if __name__ == "__main__":
    main()
