# MarkushReco: High-Precision End-to-End Markush Optical Chemical Structure Recognition and Document Extraction System

**English** | [中文说明](README_zh.md)

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![Tests Passing](https://img.shields.io/badge/tests-174%20passed-brightgreen.svg)](tests/)
[![FastAPI](https://img.shields.io/badge/workbench-FastAPI%20%2B%20Canvas-orange.svg)](tools/pipeline_annotator/)

**MarkushReco** is a production-grade, state-of-the-art Optical Chemical Structure Recognition (OCSR) and multi-modal document extraction system specifically engineered for complex **Markush chemical structures** found in chemical patents and scientific publications.

The system delivers three core capabilities:
1. **Low-Level Markush OCSR Engine**: Natively recognizes position variation connection points, repeating polymer units, and multi-attachment substituents, outputting industry-standard ChemAxon CXSMILES;
2. **Top-Level End-to-End Document-to-Markush Pipeline**: Integrates layout analysis, dual-track extraction, multi-modal text classification, topological coreference matching, and LLM-assisted substituent parsing for automated chemical product assembly and enumeration;
3. **Full-Stack Interactive Workbench & Triage Platform**: Lightweight FastAPI backend with a native Canvas frontend, featuring real-time valence checking, multi-user concurrency control, and dual-stage document/molecule review.

---

## 📖 Background & Scientific Significance

In chemical and pharmaceutical patent protection, inventors routinely utilize **Markush structures** to encompass extensive chemical spaces derived from common molecular scaffolds. Real-world documents typically feature complex multi-modal layouts combining text, tables, and chemical diagrams:
1. **Scaffold Core**: Markush core skeleton with variable attachment positions ($R_1, R_2$, wavy bonds, dashed bonds);
2. **Frequency Variations**: Polymer repeating units or variable-frequency groups enclosed in brackets (e.g., $-(CH_2)_n-$);
3. **Position Variations**: Delocalized connection bonds attached to aromatic ring centers or spanning multiple candidate atoms;
4. **Compound Identifiers & Coreference Links**: Labels such as `1a-f` or `Compound 3` positioned adjacent to chemical diagrams;
5. **Multi-Column Substituent Tables**: Multi-row, multi-column definitions specifying combinations of variable groups.

### Limitations of Prior Systems
Conventional OCSR models (such as DECIMER, baseline MolScribe, or OSRA) are engineered strictly for deterministic, single-molecule depictions. When encountering Markush structures, they frequently misinterpret brackets, wildcard variables, and delocalized bonds as spurious aliphatic chains or visual artifacts. Furthermore, previous work often relied on destructive image masking or binarization, disrupting stereocenters and failing to bridge document-level relationships.

### The MarkushReco Solution
* **MolScribe-Markush Backbone**: Specialized chemical topology transformer checkpoint (`experiments/ckpts/swin_base_transformer_best_v3.pth`) that natively identifies connection points `[*]` and numbered wildcards `[1*]`...`[8*]` without destructive image masking;
* **BracketText-OBB Detector**: Unified multi-task oriented bounding box detector (`experiments/ckpts/yolo_obb_v2.pt`), resolving brackets, connection points, and text in a single forward pass;
* **Resident JVM OPSIN Bridge**: In-memory Java virtual machine integration (`OPSIN`) paired with rule-based formula parsers, ensuring sub-millisecond chemical nomenclature translation and spatial superatom expansion;
* **Six-Stage Document Pipeline**: 36-dimensional multimodal text classification coupled with 50-dimensional topological spatial coreference matching via the Hungarian algorithm (achieving 99.07% label matching on the RxnScribe benchmark);
* **Industrial Standardization**: Outputs standard **CXSMILES** (with `|Sg:...|` and `m:...` tags), standard **MolRecBench** evaluation formats, and structured compound knowledge graphs.

---

## 🏗️ Architecture & Pipeline Flow

### Document-to-Markush End-to-End Architecture

```mermaid
flowchart TD
    subgraph S1 ["Stage 1: Document Layout Parsing"]
        In["Input Document Page / Patent Image"] --> DocParser["Document Layout Engine (DocParsing / YOLO / MinerU)"]
        DocParser --> RegMol["Molecule / Chemical Figure Regions"]
        DocParser --> RegTbl["Substituent Table Regions"]
        DocParser --> RegTxt["Text Paragraphs / Footnotes"]
    end

    subgraph S2 ["Stage 2: Dual-Track Decoupled Extraction"]
        RegMol --> MolDet["Molecule Detector (MolExtraction)"]
        MolDet --> MolCrops["Cropped Molecule Images"]
        MolCrops --> OCSR["Markush OCSR Engine (BracketText-OBB + MolScribe-Markush)"]
        OCSR --> ScaffoldCXSMILES["Scaffold Topology & Attachment Points (CXSMILES)"]

        RegMol & RegTxt --> TextDet["Text Detection & OCR (PP-OCRv6 ONNX)"]
        RegTbl --> TblParser["Structured Table Parser (AdaptiveTableDetector)"]
        TextDet --> AllTextBoxes["Candidate Text Entities"]
        TblParser --> StructuredTableData["Structured Table Grid (2D Matrix)"]
    end

    subgraph S3 ["Stage 3: Text Entity Semantic Classification"]
        AllTextBoxes --> Feat36D["Extract 36D Multimodal & Geometric Features"]
        Feat36D --> TextClassifier["Gradient Boosted Classifier (HistGradientBoosting)"]
        TextClassifier --> IDBoxes["Compound Identifier Labels (1a, 2b, Compd 3)"]
        TextClassifier --> CondBoxes["Filtered Metadata (Reaction conditions, solvents)"]
    end

    subgraph S4 ["Stage 4: Topological Coreference Matching"]
        MolCrops & IDBoxes --> EdgePairs["Candidate Coreference Edges (Mol_i, Label_j)"]
        EdgePairs --> Feat50D["Extract 50D Spatial Topological Features"]
        Feat50D --> RelModel["Edge Compatibility Prediction Model"]
        RelModel --> Hungarian["Global Hungarian Bipartite Matching"]
        Hungarian --> CorefLinks["Matched Pairs: Molecule Scaffold <---> Identifier"]
    end

    subgraph S5 ["Stage 5: Substituent Structuring & Normalization"]
        StructuredTableData & CondBoxes & ScaffoldCXSMILES --> LLMExtractor["Dual-Track LLM & Regex Extraction Engine"]
        LLMExtractor --> SubMap["Standardized Substituent Dictionary: {ID: {R1: 'Me', R2: '4-F-Ph'}}"]
    end

    subgraph S6 ["Stage 6: Global Markush Assembly & Enumeration"]
        ScaffoldCXSMILES & CorefLinks & SubMap --> MolAssembler["RDKit Topological Substitution Assembler"]
        MolAssembler --> FinalOutput["Deliverables: Scaffold + Substituent Table + Assembled SMILES Set"]
    end
```

---

## 📊 Benchmark & Performance Comparison

We evaluated **MarkushReco** against leading state-of-the-art chemical structure recognition models on a comprehensive benchmark suite of **1,001 diverse Markush samples** (spanning the [IP5 Patent Benchmark](data/benchmark/ip5/gt.csv) [878], [USPTO-Markush](data/benchmark/uspto_markush/gt.csv) [74], and [Journal Articles](data/benchmark/journal/gt.csv) [49]):

| Model | Source Repository | Glyph Strict (Exact Match) ↑ | MG2 Official (Subgraph Tol.) ↑ | Core InChI ↑ | Mean HED (Edits) ↓ |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **MarkushReco (Ours)** | *Ours* | **67.43% (675/1001)** | **70.63% (707/1001)** | **86.81%** | **4.13** |
| **MarkushReco (w/o Post-Repair)** | *Ours (Ablation)* | 49.35% (494/1001) | 50.65% (507/1001) | 66.73% | 7.20 |
| **MarkushGlyph** | [EdisonScientific/glyph](https://github.com/EdisonScientific/glyph) | 47.25% (473/1001) | 59.74% (598/1001) | 74.03% | 7.26 |
| **MolParser-Mobile V2** | [dptech-corp/MolParser](https://github.com/dptech-corp/MolParser) | 44.26% (443/1001) | 45.65% (457/1001) | 65.43% | 9.06 |
| **MarkushGrapher-2** | [DS4SD/MarkushGrapher](https://github.com/DS4SD/MarkushGrapher) | 44.26% (443/1001) | 46.05% (461/1001) | 60.84% | 9.75 |

> [!NOTE]
> **Understanding the Evaluation Protocols**:
> - **Glyph Strict Isomorphism**: Requires 100% bijective topological equivalence of the core scaffold graph, exact attachment points, position variation sets ($m:$), and repeat unit subscripts ($Sg:n$). Any chemical hallucination, broken ring closure, or incorrect R-group index results in zero credit.
> - **MG2 Official Protocol**: IBM MarkushGrapher-2's official metric based on Maximum Common Subgraph (MCS) matching with `sanitize=False`. It permits partial subgraph overlaps and scores $m:$ / $Sg:$ blocks using asymmetric recall (ignoring false positive hallucinations), which allows models with aromaticity or valence defects to gain up to $+12.49\%$ tolerance.
>
> 📖 **Comprehensive Fine-Grained Evaluation**:
> For dataset-level breakdowns (`journal`, `uspto_markush`, `ip5`), 3-way structural entity diagnostics ($P/R/F_1$ for substituents, position variations, repeat units), and the full curator **Human Edit Distance (HED) Step Distribution Ladder**, see the interactive tutorial:
> 👉 **[tutorials/04_evaluation_benchmarks.ipynb](tutorials/04_evaluation_benchmarks.ipynb)**

---

## 🚀 Quick Start

### 1. Environment Setup (Two-Tier Modular Architecture)

MarkushReco uses a **Two-Tier Modular Architecture** so you only need to install and download what your workflow requires (Python 3.10+, Anaconda / Miniconda recommended):

#### Tier 1: Core Molecule OCSR & Page Molecule Detection (Default, Recommended)
Supports `markush-reco` CLI, `MarkushRecognizer` SDK, `/demo` Space, and Workbench **Mode 1 (`mol_only`) & Mode 2 (`mol_extract`)** without installing heavy document parsing dependencies (~20 MB open-source weights):
```bash
# 1. Install Core Tier Python dependencies (with locked CUDA/RDKit constraints)
pip install -r requirements.txt -c constraints.txt

# 2. Inspect environment & auto-download Tier 1 Core open-source weights (PP-OCRv6 Small Rec ONNX + MolDet YOLO11n)
python -m markushreco.cli assets doctor
python -m markushreco.cli assets install
```

#### Tier 2: Full-Page Document & Patent Extraction Extension (Optional)
Required only if you run full-page layout & table extraction (`markush-doc` CLI or Workbench **Mode 3 (`full`)**):
```bash
# 1. Install optional Document Tier dependencies (MinerU 4.0 ONNX) and clone OXR layout source
pip install -r requirements-doc.txt -c constraints.txt
git clone https://github.com/SoMarkAI/OXR.git external/OXR

# 2. Download Tier 2 Document weights (OXR D-FINE Layout + MinerU ONNX Pack)
python -m markushreco.cli assets install --tier doc
```

> [!NOTE]
> * Proprietary fine-tuned weights (`experiments/ckpts/molScribe_markush.pth`, `experiments/ckpts/yolo_obb_v2.pt`) must be placed manually in `experiments/ckpts/` (or pointed to via `MOLSCRIBE_CKPT_PATH` / `YOLO_OBB_PATH`).
> * `OXR` is governed by its own [OXR License](https://github.com/SoMarkAI/OXR/blob/main/LICENSE) and kept outside this repository's git tree under `external/OXR/`.

Set system environment variables (an automatic dependency resolver is built-in to detect `external/molscribe`, `external/OXR`, and standard package locations):
```powershell
# Windows PowerShell (Recommended for standard usage)
$env:PYTHONPATH="e:\Desktop\MarkushReco"

# Optional: Specify custom paths if MolScribe or OXR is outside external/
$env:MOLSCRIBE_PATH="D:\projects\molscribe"
$env:OXR_REPO_PATH="D:\projects\OXR\services\layout_analyze"
```
```bash
# Linux / macOS
export PYTHONPATH="/path/to/MarkushReco"
export MOLSCRIBE_PATH="/path/to/molscribe"
export OXR_REPO_PATH="/path/to/OXR/services/layout_analyze"
```

### 2. Pythonic SDK (`MarkushRecognizer`)
The unified high-level facade [MarkushRecognizer](markushreco/recognizer.py) provides safe context management, automatic GPU cleanup, and rich domain entities:

```python
from markushreco import MarkushRecognizer

with MarkushRecognizer() as recognizer:
    # Single or batch chemical recognition
    mol = recognizer.recognize("data/benchmark/ip5/0004919566_39_6.png")
    print(f"CXSMILES: {mol.cxsmiles}")
    print(f"Is Markush: {mol.is_markush()}, Atoms: {len(mol.atoms)}, Bonds: {len(mol.bonds)}")
    
    # 2D vector depiction and RDKit conversion
    svg_data = mol.draw_svg(size=(400, 300))
    rdkit_mol = mol.to_rdkit(sanitize=False)
```

### 3. Global CLI Entrypoints
MarkushReco provides 4 standalone global CLI commands (as well as the unified `markush <cmd>` router):

| Command | Target Script | Description |
|---|---|---|
| `markush-reco` | [pipeline_run.py](pipeline_run.py) | Single & batch molecule OCSR inference (`--save_vis`, `--batch_size`) |
| `markush-doc` | [run_document_pipeline.py](run_document_pipeline.py) | Full-page literature & patent extraction pipeline (`-i doc.png -o out/`) |
| `markush-ui` | [tools/pipeline_annotator/run.py](tools/pipeline_annotator/run.py) | Interactive web review workbench (`--port 8788`) |
| `markush-eval` | [tools/evaluate.py](tools/evaluate.py) | Glyph Strict & MG2 standard benchmark evaluation (`--gt`, `--pred`) |

```bash
# Examples of global CLI usage
markush-reco -i data/benchmark/ip5/0004919566_39_6.png --save_vis
markush-doc  -i data/benchmark/jmc_annotated/sample.png -o experiments/runs/doc_pipeline/ --save_vis
markush-ui   --port 8788
markush-eval --gt data/benchmark/ip5/gt.csv --pred experiments/runs/predict/predictions.csv
```

### 4. Domain Models & Quality Guards
- **`PatentDocument`**: Rich domain aggregate root produced by `recognizer.extract_document(image)`. Provides Pandas conversion (`doc.to_dataframe()`), industrial chemical file export (`doc.export_sdf("compounds.sdf")`), and research audit reporting (`doc.to_markdown()`).
- **`ChemicalInvariantGuard`**: Real-time validation guarding against AI chemical hallucinations (pentavalent carbon, unkekulizable aromaticity, isolated noise artifacts). Enables automatic heuristic repair via `mol.repair_invariants()` or `MarkushRecognizer(auto_repair=True)`.

### 5. 🎓 Interactive Jupyter Tutorials
Explore step-by-step interactive walkthroughs in [tutorials/](tutorials/):
- **[01_quickstart_recognition.ipynb](tutorials/01_quickstart_recognition.ipynb)**: Single/batch molecular OCSR, `MarkushMolecule` exploration, 2D vector visualization, and context lifecycle.
- **[02_patent_document_pipeline.ipynb](tutorials/02_patent_document_pipeline.ipynb)**: 6-stage patent extraction pipeline, `PatentDocument` domain aggregate, Pandas analysis, and SDF export.
- **[03_chemical_invariant_guards.ipynb](tutorials/03_chemical_invariant_guards.ipynb)**: Chemical invariant guard architecture, pentavalent carbon detection, and heuristic auto-repair.
- **[04_evaluation_benchmarks.ipynb](tutorials/04_evaluation_benchmarks.ipynb)**: Glyph Strict vs MG2 protocols, multi-metric breakdown (MCS Tanimoto, HED), and parallel benchmarking.

---

## 📂 Repository Structure

The codebase strictly adheres to modular architecture with a hard limit of $\le 500$ lines per file:

```text
MarkushReco/
├── AGENTS.md                    # Agent engineering laws and architecture contracts
├── README.md                    # Primary technical documentation (English)
├── README_zh.md                 # Mirrored technical documentation (Chinese)
├── requirements.txt             # Production dependency specifications
├── pipeline_run.py              # End-to-end single/batch OCSR inference CLI
├── run_document_pipeline.py     # Full-page literature/patent extraction CLI
├── configs/                     # Centralized configuration (pipeline.yaml, models.yaml, base.yaml)
├── docs/                        # In-depth architectural & evaluation documentation
│   ├── FULL_PIPELINE_ARCHITECTURE.md # 6-stage literature extraction architecture
│   ├── architecture.md          #   Single-image OCSR data flow documentation
│   ├── models.md                #   Model checkpoints, specifications, and loading guides
│   ├── substituent_parsing.md   #   Substituent text formula algorithms
│   └── evaluation.md            #   Standard Markush graph isomorphism metrics
├── markushreco/                 # Core algorithmic package (English, <= 500 lines per file)
│   ├── api/                     # Public decoupled API facade
│   ├── chemistry/               # Cheminformatics core (substituents, stereochemistry, OPSIN bridge)
│   ├── config/                  # Configuration management (Pydantic V2 schemas)
│   ├── core/                    # Foundations (geometry, contracts, limits, visualizers)
│   ├── eval/                    # Decoupled standard Glyph Markush evaluation suite
│   ├── markush/                 # Markush topological semantics (variations, repeat units)
│   ├── models/                  # Deep learning wrappers (MolScribe-Markush, BracketText-OBB)
│   ├── pipeline/                # Pipeline orchestrators and batch OCR schedulers
│   ├── resources/               # Static dictionaries and abbreviations
│   ├── substituent_extraction/  # Rule-based and pattern substituent extraction
│   ├── substituent_text/        # Substituent text syntax parsing
│   ├── utils/                   # System utilities and converters
│   └── vision/                  # Vision models and document preprocessors
├── tools/                       # Standalone tools and interactive workbench
│   ├── pipeline_annotator/      # Full-stack Canvas + FastAPI review workbench
│   └── evaluate.py              # Glyph evaluation CLI entry point
├── external/                    # External packages (external/molscribe, external/opsin, external/OXR)
├── research/                    # Manuscripts and literature survey materials
├── scripts/                     # Data processing and batch benchmark scripts
├── tests/                       # Automated regression test suite (228+ golden tests)
├── tutorials/                   # Interactive Jupyter tutorial notebooks (4 comprehensive guides)
├── work/                        # Temporary scratch workspace (git ignored)
├── data/                        # Datasets (benchmark, datasets, samples)
├── experiments/                 # Checkpoints, prediction caches, and run outputs
└── _archive/                    # Archived legacy models and code
```

---

## 🧪 Testing & Continuous Verification

MarkushReco maintains a comprehensive regression and contract test suite. All tests must pass before deployment:

```powershell
# 1. Run core automated test suite (228+ tests, ~35s execution time)
$env:PYTHONPATH="e:\Desktop\MarkushReco"; pytest tests/ -v

# 2. Run tutorial notebook syntax & structural contract test
$env:PYTHONPATH="e:\Desktop\MarkushReco"; pytest tests/test_tutorials.py -v

# 3. Run workbench backend contract tests (14 tests)
$env:PYTHONPATH="e:\Desktop\MarkushReco"; pytest tools/pipeline_annotator/tests/test_backend_contract.py -v

# 4. Verify architectural line-limit constraints (hard limit <= 500 lines per file)
$env:PYTHONPATH="e:\Desktop\MarkushReco"; pytest tools/pipeline_annotator/tests/test_file_line_limits.py -v
```

---

## ⚙️ Environment Variables Reference

| Variable | Description | Example |
|---|---|---|
| `PYTHONPATH` | Project root path (ensures `markushreco` is resolvable) | `e:\Desktop\MarkushReco` |
| `MOLSCRIBE_PATH` | Path to MolScribe repository directory | `D:\projects\molscribe` |
| `OXR_REPO_PATH` | Path to OXR `services/layout_analyze` directory | `external/OXR/services/layout_analyze` |
| `OXR_DFINE_PATH` | Path to OXR D-FINE layout checkpoint (`last.pth`) | `experiments/ckpts/last.pth` |
| `EXTERNAL_PROJECTS_DIR` | Directory containing external dependencies | `D:\projects\external` |
| `ANNOTATOR_PASSWORD` | Access password for pipeline annotator web service | `markush2026` |
| `MARKUSHRECO_ONNX_DEVICE` | Force ONNX runtime device (`cuda` or `cpu`) | `cuda` |
| `MINERU_TABLE_DEVICE` | MinerU table extraction device (`cuda` or `cpu`) | `cuda` |

---

## 📄 License & Third-Party Notices

* **MarkushReco Source Code**: Licensed under the **Apache License, Version 2.0** ([LICENSE](LICENSE)), consistent with our sister project [RGReco](https://github.com/YuanjieXiang/RGReco).
* **Markush-RFG Dataset**: Hosted on Hugging Face ([yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG)) under **CC BY-NC-SA 4.0** (inherited from the upstream `MolParser-Real` corpus).
* **Third-Party Components & Dependencies**:
  * Adapted utilities in `external/molscribe/` (MolScribe) and `external/opsin/` (OPSIN) remain governed by their original **MIT License** notices; `external/MolRecBench-Wild/` and `PP-OCR` remain under **Apache-2.0**.
  * Separately installed runtime packages (`ultralytics`, `PyMuPDF`, `mineru` under **AGPL-3.0**) and user-cloned optional extensions (`OXR` under the **OXR License**) are **not** bundled or re-licensed under Apache-2.0 and remain strictly governed by their respective upstream licenses.
