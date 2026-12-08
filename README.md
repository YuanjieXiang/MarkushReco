# MarkushReco: Optical Markush Structure Recognition via Decoupled Molecular Graph Perception and Deterministic Geometric-Chemical Reconstruction

**English** | [中文说明](README_zh.md)

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![HF Dataset](https://img.shields.io/badge/🤗%20Dataset-Markush--RFG-yellow.svg)](https://huggingface.co/datasets/yuanjier/MarkushRFG)
[![HF Checkpoints](https://img.shields.io/badge/🤗%20Models-MarkushReco-orange.svg)](https://huggingface.co/yuanjier/MarkushReco)

**MarkushReco** is an open-source Optical Chemical Structure Recognition (OCSR) framework designed for complex **Markush structures** in chemical patents and medicinal chemistry literature. Rather than flattening 2D chemical diagrams into coordinate-free 1D token sequences, MarkushReco decouples **coordinate-preserving 2D visual perception** from **deterministic geometric and chemical-valence reconstruction**, natively recovering substituent variations, cross-ring position variations (`m:`), and bracketed frequency variations (`Sg:n:`) in standard ChemAxon **CXSMILES** while preserving atom-level 2D pixel coordinates for 1:1 in-situ verification.

### Core Capabilities
1. **Decoupled Markush OCSR Engine**: Combines `MolScribe-Markush` (~88M), `BracketText-OBB` (`YOLOv11n-OBB`, ~2.7M), and `PP-OCRv6` (~10M) (~100M total parameters) with planar ray-casting, valence-conservation guards, and cut-edge restricted graph search (`0.286 s/image` on a single 12 GB RTX 3060).
2. **Coordinate-Aligned Dataset & Fine-Tuned Weights**: Backed by **Markush-RFG** (118,539 aligned real literature/patent graphs on [Hugging Face](https://huggingface.co/datasets/yuanjier/MarkushRFG)) and public fine-tuned checkpoints on [Hugging Face](https://huggingface.co/yuanjier/MarkushReco).
3. **1:1 In-Situ Verification Workbench & Document Extension**: Includes a lightweight web-based verification interface ([tools/pipeline_annotator/](tools/pipeline_annotator/)) for 1:1 overlay editing on source scans and a prototype six-stage full-page document extraction workflow.

---

## 📊 Benchmark Results (Unified Four-Source 5,637-Image Benchmark)

Evaluated across **5,637 authentic chemical figures** spanning **IP5 patents** ($N=878$), **USPTO patents** ($N=74$), **Chemical Journal blind split** ($N=49$), and **MolRecBench-Wild** ($N=4,636$; stratified into MRB-A $1,917$, MRB-B $1,798$, MRB-C $921$) using unified syntax adapters and shared evaluation scripts:

| Model | Six-Subset Macro<br>Strict Match (%) ↑ | Pooled Full (5,637)<br>Strict Match (%) ↑ | Pooled Scaffold<br>InChI (%) ↑ | Substituent / Position / Freq-Scope / Freq-Overall<br>$F_1$ (%) ↑ | Mean HED ↓ / $\le 2$ Edits (%) ↑ |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **MarkushGrapher-2** | 44.57 | 47.95 | 59.82 | 62.6 / 31.0 / 32.1 / 21.6 | 7.74 / 58.6 |
| **MarkushGlyph** | 45.74 | 44.90 | 62.32 | 72.3 / 29.5 / 26.4 / 21.0 | 7.55 / 56.3 |
| **MolParser-Mobile V2** | 50.34 | 53.47 | 61.88 | 50.4 / 35.4 / 36.2 / 25.8 | 7.46 / 61.7 |
| **MarkushReco (Ours)** | **65.70** | **63.31** | **77.47** | **80.3 / 70.5 / 66.7 / 47.4** | **3.77 / 77.0** |

* MarkushReco achieves a **0.0-operation median Human Edit Distance (HED)** across all 5,637 figures, with **77.0%** of predictions requiring at most 2 minor edits and severe failures ($>5$ edits) reduced to **14.8%**.
* Evaluation ground-truth tables (`data/benchmark/*/gt.csv`) and per-model prediction CSVs (`experiments/eval/*.csv`) are included in this repository for reproducible auditing.

---

## 📦 Pre-Trained Checkpoints & External Resources

### 1. MarkushReco Fine-Tuned Weights (Hugging Face)
Download our fine-tuned checkpoints from [yuanjier/MarkushReco](https://huggingface.co/yuanjier/MarkushReco) into `experiments/ckpts/`:

```bash
huggingface-cli download yuanjier/MarkushReco molScribe_markush.pth yolo_obb_v2.pt --local-dir experiments/ckpts
```

### 2. Companion Open-Source Models & Datasets Used

| Component | Source Repository / Hub | License | Role |
| :--- | :--- | :--- | :--- |
| **Markush-RFG** (118,539 graphs) | [yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG) | CC BY-NC-SA 4.0 | Coordinate-aligned fine-tuning dataset |
| **MolScribe** (Base architecture & 1m680k init) | [thomas0809/MolScribe](https://github.com/thomas0809/MolScribe) | MIT | Image-to-graph perception backbone |
| **Ultralytics YOLOv11n-OBB** | [ultralytics/ultralytics](https://github.com/ultralytics/ultralytics) | AGPL-3.0 | Oriented non-covalent symbol detector |
| **PP-OCRv6 (ONNX)** | [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | Apache-2.0 | Lightweight localized short-text OCR |
| **MolDetv2** (Optional Tier 2) | [dptech-corp/MolParser](https://github.com/dptech-corp/MolParser) | Apache-2.0 | Full-page molecular region localization |
| **SoMarkAI / OXR** (Optional Tier 2) | [SoMarkAI/OXR](https://github.com/SoMarkAI/OXR) | OXR License | D-FINE document layout analysis |
| **OPSIN** (Optional Tier 2) | [dan2097/opsin](https://github.com/dan2097/opsin) | MIT | IUPAC nomenclature-to-SMILES fallback |
| **Evaluation Benchmarks** | [MarkushGrapher-2 IP5](https://huggingface.co/datasets/ds4sd/MarkushGrapher), [MolRecBench-Wild](https://github.com/opendatalab/MinerU.Chem) | Upstream | Public patent and wild literature splits |

---

## 🚀 Quick Start

### 1. Environment Setup (Two-Tier Modular Architecture)

Python 3.10+ (Conda recommended):

#### Tier 1: Core Single-Image Markush OCSR & Page Molecule Extraction (Default)
```bash
# 1. Install core Python dependencies
pip install -r requirements.txt -c constraints.txt

# 2. Download open-source Tier 1 runtime assets (PP-OCRv6 ONNX + MolDetv2)
python -m markushreco.cli assets doctor
python -m markushreco.cli assets install

# 3. Download MarkushReco fine-tuned weights from Hugging Face
huggingface-cli download yuanjier/MarkushReco molScribe_markush.pth yolo_obb_v2.pt --local-dir experiments/ckpts
```

#### Tier 2: Full-Page Document Extraction Prototype (Optional)
```bash
pip install -r requirements-doc.txt -c constraints.txt
git clone https://github.com/SoMarkAI/OXR.git external/OXR
python -m markushreco.cli assets install --tier doc
```

Set `PYTHONPATH` to your local clone directory (or install editable via `pip install -e .`):
```bash
# Linux / macOS
export PYTHONPATH="/path/to/MarkushReco"

# Windows PowerShell
$env:PYTHONPATH="/path/to/MarkushReco"
```

### 2. Python SDK (`MarkushRecognizer`)
```python
from markushreco import MarkushRecognizer

with MarkushRecognizer() as recognizer:
    mol = recognizer.recognize("path/to/markush_image.png")
    print(f"CXSMILES: {mol.cxsmiles}")
    print(f"Is Markush: {mol.is_markush()}, Atoms: {len(mol.atoms)}, Bonds: {len(mol.bonds)}")
    svg_data = mol.draw_svg(size=(400, 300))
    rdkit_mol = mol.to_rdkit(sanitize=False)
```

### 3. CLI Entrypoints
| Command | Target Script | Description |
| :--- | :--- | :--- |
| `markush-reco` | [pipeline_run.py](pipeline_run.py) | Single & batch Markush OCSR inference (`--save_vis`, `--batch_size`) |
| `markush-doc` | [run_document_pipeline.py](run_document_pipeline.py) | Prototype six-stage full-page extraction (`-i page.png -o out/`) |
| `markush-ui` | [tools/pipeline_annotator/run.py](tools/pipeline_annotator/run.py) | Interactive 1:1 overlay verification workbench (`--port 8788`) |
| `markush-eval` | [tools/evaluate.py](tools/evaluate.py) | Four-source benchmark evaluation (`--gt`, `--pred`) |

### 4. Reproducing Paper Evaluation Results
Use `tools/evaluate.py` against the archived ground-truth files in `data/benchmark/` and model predictions in `experiments/eval/`:
```bash
# Example: Evaluate MarkushReco on IP5 (N=878), USPTO (N=74), Journal (N=49), or MolRecBench-Wild (N=4,636)
python tools/evaluate.py --gt data/benchmark/ip5/gt.csv --pred experiments/eval/ip5_markushreco.csv
python tools/evaluate.py --gt data/benchmark/uspto_markush/gt.csv --pred experiments/eval/uspto_markush_markushreco.csv
python tools/evaluate.py --gt data/benchmark/journal/gt.csv --pred experiments/eval/journal_markushreco.csv
python tools/evaluate.py --gt data/benchmark/molrecbench_wild_4636/gt.csv --pred experiments/eval/molrecbench_markushreco.csv
```
Interactive step-by-step walkthroughs are also available in [tutorials/](tutorials/).

---

## 📂 Repository Structure

```text
MarkushReco/
├── README.md                    # Documentation (English)
├── README_zh.md                 # Documentation (Chinese)
├── LICENSE                      # Apache-2.0 License
├── CITATION.cff                 # Machine-readable citation metadata
├── requirements.txt             # Core Tier 1 dependencies
├── requirements-doc.txt         # Optional Tier 2 document dependencies
├── pipeline_run.py              # Single/batch Markush OCSR CLI
├── run_document_pipeline.py     # Prototype full-page document extraction CLI
├── configs/                     # Pipeline & model YAML configurations
├── markushreco/                 # Core algorithmic package
│   ├── api/                     # Public MarkushRecognizer facade & builders
│   ├── chemistry/               # Cheminformatics core, variations, OPSIN bridge, visualization
│   ├── core/                    # Geometry, contracts, asset manager
│   ├── eval/                    # Strict Graph Match, Subgraph Score, Entity F1 & HED evaluators
│   ├── pipeline/                # Post-processing modules & document prototype stages
│   └── vision/                  # Model wrappers (MolScribe-Markush, BracketText-OBB, PP-OCRv6)
├── tools/                       # Standalone CLI tools & 1:1 verification workbench
│   ├── evaluate.py              # Unified benchmark evaluator
│   └── pipeline_annotator/      # FastAPI + HTML5 Canvas 1:1 review workbench
├── tutorials/                   # Interactive Jupyter tutorials
├── data/benchmark/              # Four-source ground-truth CSVs (gt.csv)
└── experiments/eval/            # Model prediction CSVs across the 5,637-image benchmark
```

---

## 🙏 Acknowledgements

MarkushReco builds upon the generous open-source contributions of the cheminformatics and computer vision communities. We gratefully acknowledge the authors and maintainers of **MolScribe** (Qian et al.), **MolParser / MolParser-Real** (Fang et al.), **MarkushGrapher & MarkushGrapher-2** (Morin & Strohmeyer et al.), **MarkushGlyph** (Andonian et al.), **MolRecBench-Wild / MinerU.Chem** (Yang et al.), **RDKit**, **OPSIN** (Lowe et al.), **PaddleOCR**, **Ultralytics YOLO**, and **SoMarkAI/OXR**.

---

## 📄 License & Third-Party Notices

* **MarkushReco Source Code**: Licensed under the **Apache License, Version 2.0** ([LICENSE](LICENSE)), consistent with our sister project [RGReco](https://github.com/YuanjieXiang/RGReco).
* **Markush-RFG Dataset**: Hosted on Hugging Face ([yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG)) under **CC BY-NC-SA 4.0** (inherited from the upstream `MolParser-Real` corpus).
* **Third-Party Components**: Adapted utilities in `external/molscribe/` and `external/opsin/` remain under their original **MIT License** notices; `PP-OCR` remains under **Apache-2.0**. Separately installed runtime packages (`ultralytics`, `PyMuPDF`, `mineru` under **AGPL-3.0**) and user-cloned optional extensions (`OXR` under the **OXR License**) are **not** bundled or re-licensed under Apache-2.0 and remain governed by their upstream licenses.

---

## 📖 Citation

If you find **MarkushReco** or **Markush-RFG** useful in your research, please cite:

```bibtex
@article{xiang2026markushreco,
  title   = {{MarkushReco}: Optical Markush Structure Recognition via Decoupled Molecular Graph Perception and Deterministic Geometric-Chemical Reconstruction},
  author  = {Xiang, Yuanjie and He, Jinwen and Liu, Wei},
  journal = {Manuscript submitted to Journal of Cheminformatics},
  year    = {2026},
  url     = {https://github.com/YuanjieXiang/MarkushReco}
}
```
