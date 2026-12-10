# 🧠 PaperMind AI

### Research is complex. Understanding it shouldn't be.

**An AI-powered research paper understanding and semantic retrieval engine.**

PaperMind AI is an evolving research intelligence system designed to transform scientific PDFs into structured, searchable knowledge. Its goal is to help researchers discover relevant information, explore connections between ideas, and trace answers back to their original sources.

<p align="center">
  <img src="https://img.shields.io/badge/Domain-AI%20%7C%20NLP-8B5CF6?style=for-the-badge" alt="AI and NLP" />
  <img src="https://img.shields.io/badge/Focus-Research%20Intelligence-EC4899?style=for-the-badge" alt="Research Intelligence" />
  <img src="https://img.shields.io/badge/Status-Active%20Development-0EA5E9?style=for-the-badge" alt="Active Development" />
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+" />
</p>

<p align="center">
  <strong>Search beyond keywords. Discover the knowledge within research.</strong>
</p>

---

## 🔍 The Problem

Scientific knowledge is growing faster than researchers can manually explore it.

Finding useful information across research papers often means:

- Searching with exact keywords and missing conceptually related papers.
- Reading lengthy PDFs to locate a single relevant passage.
- Comparing methodologies and findings across multiple studies.
- Losing context when extracting text from complex, multi-column documents.
- Struggling to verify where an answer originated.

Traditional document search is often not enough.

**PaperMind AI aims to bridge the gap between finding a research paper and understanding the knowledge inside it.**

## ✨ What PaperMind AI Is Building

| Capability               | Intended functionality                             |
| ------------------------ | -------------------------------------------------- |
| 📄 Document intelligence | Validate and process scientific PDFs               |
| 🧩 Layout understanding  | Preserve columns, reading order and page structure |
| 🧠 Semantic search       | Retrieve passages based on meaning                 |
| 🔎 Hybrid retrieval      | Combine vector and keyword search                  |
| 🎯 Reranking             | Improve the relevance of retrieved passages        |
| 💬 Research assistance   | Generate answers grounded in retrieved evidence    |
| 📍 Source traceability   | Link answers to their originating pages            |

*These represent the target capabilities. Implementation is progressing milestone by milestone.*

---

## 🏛️ System Architecture

The target architecture follows a document-processing and retrieval pipeline.

```mermaid
flowchart TD
    A["📄 Scientific PDFs"] --> B["Document Ingestion"]
    B --> C["Layout Analysis"]
    C --> D["Structure Extraction"]
    D --> E["Structure-Aware Chunking"]

    E --> F["Semantic Embeddings"]
    E --> G["BM25 Keyword Index"]

    F --> H["FAISS Vector Index"]
    G --> I["Keyword Retrieval"]

    H --> J["Hybrid Retrieval"]
    I --> J

    J --> K["Cross-Encoder Reranking"]
    K --> L["LLM Context Assembly"]
    L --> M["Evidence-Grounded Answers"]
    M --> N["📍 Page-Level Citations"]

    classDef input fill:#EDE9FE,stroke:#7C3AED,color:#312E81
    classDef processing fill:#DBEAFE,stroke:#2563EB,color:#1E3A8A
    classDef retrieval fill:#FCE7F3,stroke:#DB2777,color:#831843
    classDef output fill:#DCFCE7,stroke:#16A34A,color:#14532D

    class A input
    class B,C,D,E processing
    class F,G,H,I,J,K retrieval
    class L,M,N output
```

\<sub>Target system design — not every component is implemented yet.\</sub>

### The engineering pipeline

1. **Ingest:** Validate scientific PDFs and extract document content.
2. **Understand:** Analyze page geometry, columns and reading order.
3. **Structure:** Identify meaningful document elements.
4. **Chunk:** Create context-preserving passages.
5. **Represent:** Generate semantic embeddings.
6. **Retrieve:** Combine semantic and lexical search.
7. **Rank:** Reorder results using relevance scoring.
8. **Explain:** Generate evidence-grounded answers with source references.

---

## 🔬 Engineering Beyond a Basic PDF Chatbot

PaperMind AI is built around one principle:

> Every important engineering decision should be measurable.

### 01. Layout-aware document intelligence

Scientific PDFs are not ordinary text documents. They contain:

- Single-column and multi-column layouts.
- Equations, tables and figures.
- Section headings and spanning blocks.
- Footers, page numbers and references.
- Complex reading-order relationships.

The ingestion pipeline is being designed to preserve text, geometry, page boundaries and meaningful reading order rather than treating the PDF as an unstructured string.

### 02. Semantic understanding

The planned embedding pipeline will represent research passages as numerical vectors, enabling retrieval based on conceptual similarity rather than exact keyword overlap.

### 03. Hybrid information retrieval

The target retrieval system combines:

- Dense vector retrieval using FAISS.
- Lexical retrieval using BM25.
- Reciprocal Rank Fusion (RRF).
- Cross-encoder reranking.

This approach aims to balance semantic relevance with exact technical terminology.

### 04. Evidence-grounded generation

Retrieved passages will provide the context for answer generation. Page-level source information is intended to make answers easier to inspect and verify.

### 05. Retrieval evaluation

Retrieval quality will be assessed using established information-retrieval metrics.

| Metric       | What it measures                                      |
| ------------ | ----------------------------------------------------- |
| Precision\@K | How many retrieved results are relevant               |
| Recall\@K    | How many relevant results were retrieved              |
| NDCG\@K      | Quality of ranking, accounting for relevance position |
| MRR          | Rank of the first relevant result                     |

---

## 🧪 Research & Experiments

PaperMind AI uses experiments to guide implementation decisions instead of relying on assumptions.

### Initial PDF layout reconnaissance

The first layout reconnaissance experiment examined a corpus of scientific PDF documents.

| Measurement                |    Result |
| -------------------------- | --------: |
| PDF documents              |    **17** |
| Total pages                |   **251** |
| Extracted text blocks      | **8,015** |
| Image blocks               |   **821** |
| Embedded PDF image objects |   **483** |
| Manually inspected pages   |    **16** |

### What was investigated?

- Single-column versus multi-column layouts.
- Reading-order behavior.
- Spanning and ambiguous text blocks.
- Image-only and scanned-document detection.
- Layout-classification parameter trade-offs.
- Preservation of extracted text and page geometry.

### Experimental principle

The measurements describe this specific experimental corpus. They are not claims of general parsing accuracy.

The project follows a repeatable development cycle:

```mermaid
flowchart LR
    A["Understand"] --> B["Experiment"]
    B --> C["Measure"]
    C --> D["Improve"]
    D --> E["Explain"]
    E --> A

    classDef step fill:#FCE7F3,stroke:#DB2777,color:#831843
    class A,B,C,D,E step
```

---

## 🛠️ Technology Stack

| Area                   | Technology             |
| ---------------------- | ---------------------- |
| Programming language   | Python                 |
| PDF processing         | PyMuPDF                |
| Backend framework      | FastAPI                |
| Embedding models       | Sentence Transformers  |
| Vector indexing        | FAISS                  |
| Lexical retrieval      | BM25                   |
| Hybrid retrieval       | Reciprocal Rank Fusion |
| Reranking              | Cross-Encoder          |
| LLM orchestration      | LangChain              |
| Frontend               | React                  |
| Testing                | Pytest                 |
| Formatting and linting | Ruff                   |
| Static type checking   | Mypy                   |
| Version control        | Git and GitHub         |

\<sub>The stack includes planned technologies that will be integrated in later milestones. It should not be interpreted as a list of currently completed integrations.\</sub>

---

## 🗺️ Development Roadmap

The project is being developed incrementally, with a focus on correctness, testing and measurable progress.

```mermaid
flowchart TD
    M0["M0 · Project Foundation<br/>Completed"]
    M11["M1.1 · PDF Ingestion Foundation<br/>Implemented"]
    M12["M1.2 · Layout Reconnaissance<br/>Completed"]
    M13["M1.3 · Layout Parser<br/>Next"]
    M14["M1.4 · Metadata & Structure<br/>Planned"]
    M15["M1.5 · Structure-Aware Chunking<br/>Planned"]
    M16["M1.6 · Hardening & Integration<br/>Planned"]
    M2["M2 · Embeddings & Vector Indexing<br/>Planned"]
    M3["M3 · Backend API<br/>Planned"]
    M4["M4 · Retrieval-Augmented Generation<br/>Planned"]

    M0 --> M11 --> M12 --> M13 --> M14 --> M15 --> M16 --> M2 --> M3 --> M4

    classDef done fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef next fill:#FEF3C7,stroke:#D97706,color:#78350F
    classDef planned fill:#E5E7EB,stroke:#6B7280,color:#374151

    class M0,M11,M12 done
    class M13 next
    class M14,M15,M16,M2,M3,M4 planned
```

| Milestone | Scope                               | Status        |
| --------- | ----------------------------------- | ------------- |
| M0        | Project foundation and tooling      | ✅ Completed   |
| M1.1      | PDF ingestion foundation            | ✅ Implemented |
| M1.2      | Layout reconnaissance experiments   | ✅ Completed   |
| M1.3      | Layout parser and reading order     | 🔄 Next       |
| M1.4      | Metadata and document structure     | 📋 Planned    |
| M1.5      | Structure-aware chunking            | 📋 Planned    |
| M1.6      | Ingestion hardening and integration | 📋 Planned    |
| M2        | Embeddings and vector indexing      | 📋 Planned    |
| M3        | Backend API                         | 📋 Planned    |
| M4        | Retrieval-augmented generation      | 📋 Planned    |

---

## 📂 Repository Structure

```text
PaperMind-AI/
│
├── backend/
│   ├── app/
│   │   └── core/
│   │       └── ingestion/
│   │
│   └── tests/
│
├── experiments/
│   └── layout_reconnaissance/
│       ├── fetch_arxiv.py
│       ├── layout_probe.py
│       ├── EXPERIMENT_PLAN.md
│       ├── FINDINGS.md
│       ├── manual_reading_order_annotations.json
│       └── results/
│
├── docs/
│   └── M1_ARCHITECTURE.md
│
└── README.md
```

---

## 🚀 Getting Started

### Prerequisites

- Python 3.11+
- Git
- Windows PowerShell (commands below use PowerShell syntax)

### 1. Clone the repository

```powershell
git clone https://github.com/Paavniramdev/PaperMind-AI.git
cd PaperMind-AI
```

### 2. Create a virtual environment

```powershell
cd backend
python -m venv .venv
```

### 3. Activate the environment

```powershell
.\.venv\Scripts\Activate.ps1
```

### 4. Install development dependencies

```powershell
pip install -e ".[dev]"
```

### 5. Run the test suite

```powershell
pytest -q
```

*PaperMind AI is under active development. Full application usage instructions will be added as the API and user interface become available.*

---

## 🆚 PaperMind AI's Direction

| Traditional PDF Search      | PaperMind AI's Direction       |
| --------------------------- | ------------------------------ |
| Exact keyword matching      | Semantic understanding         |
| PDFs treated as plain text  | Layout-aware processing        |
| Isolated search results     | Hybrid retrieval and reranking |
| Manual source navigation    | Page-level evidence references |
| Limited quality measurement | Experiment-driven evaluation   |

---

## 🔮 Long-Term Vision

The goal is to build more than another PDF search tool.

PaperMind AI aims to become an intelligent research companion — a system that helps people navigate scientific literature, discover connections between ideas, compare findings and understand the evidence behind research.

**Finding information is useful. Understanding it is powerful.**

---

## 👩‍💻 About the Author

**Paavni Ramdev**
Computer Science Engineering — Artificial Intelligence & Machine Learning

Interested in Artificial Intelligence, Machine Learning, NLP, information retrieval and building intelligent software systems.

- GitHub: [@Paavniramdev](https://github.com/Paavniramdev)
- Project: [PaperMind AI](https://github.com/Paavniramdev/PaperMind-AI)

---

\<p align="center">
&#x20; \<strong>⭐ If you find PaperMind AI interesting, consider giving the repository a star.\</strong>
\</p>
