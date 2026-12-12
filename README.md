# MarkushReco

**English** | [中文](README_zh.md)

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![Dataset: Markush-RFG](https://img.shields.io/badge/HuggingFace-Markush--RFG-yellow.svg)](https://huggingface.co/datasets/yuanjier/MarkushRFG)
[![Models: MarkushReco](https://img.shields.io/badge/HuggingFace-MarkushReco-orange.svg)](https://huggingface.co/yuanjier/MarkushReco)

Official implementation of **MarkushReco**, an optical chemical structure recognition (OCSR) framework for Markush structures in chemical patents and medicinal chemistry literature.

MarkushReco decouples coordinate-preserving 2D molecular graph perception from deterministic geometric and chemical-valence reconstruction. Instead of flattening 2D diagrams into coordinate-free 1D token sequences, the pipeline runs three perception modules (`MolScribe-Markush` ~88M, `MarkushElem-OBB` based on `YOLOv11m-OBB` ~20.9M, and `PP-OCRv6 Small Rec` ~5.2M; ~114M parameters in total) followed by planar ray-casting, valence-conservation checks, and cut-edge restricted graph search. It outputs standard ChemAxon **CXSMILES** covering substituent variations, cross-ring position variations (`m:`), and bracketed frequency variations (`Sg:n:`), while retaining atom-level 2D pixel coordinates for 1:1 overlay verification (`tools/pipeline_annotator/`) and full-page document parsing workflows.

## Benchmark Results

Evaluated on a four-source benchmark of **5,637 real chemical figures** spanning IP5 patents ($N=878$), USPTO patents ($N=74$), a chemical journal split ($N=49$), and MolRecBench-Wild ($N=4,636$; stratified into MRB-A $1,917$, MRB-B $1,798$, and MRB-C $921$) using unified syntax adapters and shared evaluation scripts:

| Model | Six-Subset Macro Strict Match (%) | Pooled Full (5,637) Strict Match (%) | Pooled Scaffold InChI (%) | Substituent / Position / Freq-Scope / Freq-Overall $F_1$ (%) | Mean HED / $\le 2$ Edits (%) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| MarkushGrapher-2 | 44.57 | 47.95 | 59.82 | 62.6 / 31.0 / 32.1 / 21.6 | 7.74 / 58.6 |
| MarkushGlyph | 45.74 | 44.90 | 62.32 | 72.3 / 29.5 / 26.4 / 21.0 | 7.55 / 56.3 |
| MolParser-Mobile V2 | 50.34 | 53.47 | 61.88 | 50.4 / 35.4 / 36.2 / 25.8 | 7.46 / 61.7 |
| **MarkushReco (Ours)** | **66.47** | **63.38** | **77.42** | **80.2 / 69.5 / 66.3 / 51.0** | **3.77 / 77.0** |

- MarkushReco ranks first on all six evaluation subsets under both Strict Graph Match and Subgraph Score, with exact two-sided paired McNemar's tests confirming $p < 10^{-51}$ against all three baselines on the pooled 5,637 benchmark ($p < 10^{-26}$ on the 1,001-sample Markush-Dense union); differentiated margin-padded and constrained-vocabulary subscript decoding achieves **58.6%** Frequency-Subscript $F_1$ and **51.0%** Frequency-Overall $F_1$ (nearly $2\times$ the runner-up at 25.8%).
- Median Human Edit Distance (HED) is **0.0 operations** across all 5,637 figures, with **77.0%** of predictions requiring at most two edits and severe failures ($>5$ edits) reduced to **14.8%**.
- End-to-end inference on the 5,024 MolRecBench-Wild figures takes **1,436.86 s** (`0.286 s/image`, `3.50 images/s`) on a single 12 GB NVIDIA GeForce RTX 3060 GPU.
- Ground-truth tables (`data/benchmark/*/gt.csv`) and per-model prediction files (`experiments/eval/*.csv`) are included for reproduction.

## Checkpoints and External Resources

### Fine-Tuned Weights

Fine-tuned weights for `MolScribe-Markush` (`molScribe_markush.pth`) and `MarkushElem-OBB` (`yolo_obb_v2.pt`) are hosted on Hugging Face at [yuanjier/MarkushReco](https://huggingface.co/yuanjier/MarkushReco):

```bash
huggingface-cli download yuanjier/MarkushReco molScribe_markush.pth yolo_obb_v2.pt --local-dir experiments/ckpts
```

### Companion Models and Datasets

| Component | Repository / Source | License | Role |
| :--- | :--- | :--- | :--- |
| Markush-RFG (118,539 graphs) | [yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG) | CC BY-NC-SA 4.0 | Coordinate-aligned fine-tuning corpus |
| MolScribe (base architecture & 1m680k init) | [thomas0809/MolScribe](https://github.com/thomas0809/MolScribe) | MIT | Molecular graph perception backbone |
| Ultralytics YOLOv11m-OBB | [ultralytics/ultralytics](https://github.com/ultralytics/ultralytics) | AGPL-3.0 | Oriented Markush-element detector |
| PP-OCRv6 Small Rec (ONNX) | [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | Apache-2.0 | Localized short-text OCR (~5.2M) |
| MolDetv2 (optional Tier 2) | [dptech-corp/MolParser](https://github.com/dptech-corp/MolParser) | Apache-2.0 | Full-page molecular region detection |
| SoMarkAI/OXR (optional Tier 2) | [SoMarkAI/OXR](https://github.com/SoMarkAI/OXR) | OXR License | D-FINE document layout analysis |
| OPSIN (optional Tier 2) | [dan2097/opsin](https://github.com/dan2097/opsin) | MIT | IUPAC name-to-SMILES fallback |
| Evaluation Benchmarks | [MarkushGrapher](https://huggingface.co/datasets/ds4sd/MarkushGrapher), [MolRecBench-Wild](https://github.com/opendatalab/MinerU.Chem) | Upstream | Public patent and literature test splits |

## Installation

Python 3.10+ (Conda recommended). Dependencies are split into two tiers:

### Tier 1: Core Single-Image Markush OCSR (Default)

```bash
# 1. Install core dependencies
pip install -r requirements.txt -c constraints.txt

# 2. Download public Tier 1 runtime assets (PP-OCRv6 ONNX and MolDetv2)
python -m markushreco.cli assets doctor
python -m markushreco.cli assets install

# 3. Download MarkushReco fine-tuned weights from Hugging Face
huggingface-cli download yuanjier/MarkushReco molScribe_markush.pth yolo_obb_v2.pt --local-dir experiments/ckpts
```

### Tier 2: Full-Page Document Parsing Workflow (Optional)

```bash
pip install -r requirements-doc.txt -c constraints.txt
git clone https://github.com/SoMarkAI/OXR.git external/OXR
python -m markushreco.cli assets install --tier doc
```

Add the repository root to `PYTHONPATH` (or install in editable mode via `pip install -e .`):

```bash
# Linux / macOS
export PYTHONPATH="/path/to/MarkushReco"

# Windows PowerShell
$env:PYTHONPATH="/path/to/MarkushReco"
```

## Usage

### Python API

```python
from markushreco import MarkushRecognizer

with MarkushRecognizer() as recognizer:
    mol = recognizer.recognize("path/to/markush_image.png")
    print(f"CXSMILES: {mol.cxsmiles}")
    print(f"Is Markush: {mol.is_markush()}, Atoms: {len(mol.atoms)}, Bonds: {len(mol.bonds)}")
    svg_data = mol.draw_svg(size=(400, 300))
    rdkit_mol = mol.to_rdkit(sanitize=False)
```

### Command-Line Entrypoints

| Command | Script | Function |
| :--- | :--- | :--- |
| `markush-reco` | [pipeline_run.py](pipeline_run.py) | Single and batch Markush OCSR inference (`--save_vis`, `--batch_size`) |
| `markush-doc` | [run_document_pipeline.py](run_document_pipeline.py) | Six-stage full-page document parsing workflow (`-i page.png -o out/`) |
| `markush-ui` | [tools/pipeline_annotator/run.py](tools/pipeline_annotator/run.py) | Web-based 1:1 overlay verification workbench (`--port 8788`) |
| `markush-eval` | [tools/evaluate.py](tools/evaluate.py) | Unified four-source benchmark evaluation (`--gt`, `--pred`) |

### Reproducing Benchmark Results

Run `tools/evaluate.py` on the archived ground-truth tables (`data/benchmark/`) and model predictions (`experiments/eval/`):

```bash
python tools/evaluate.py --gt data/benchmark/ip5/gt.csv --pred experiments/eval/ip5_markushreco.csv
python tools/evaluate.py --gt data/benchmark/uspto_markush/gt.csv --pred experiments/eval/uspto_markush_markushreco.csv
python tools/evaluate.py --gt data/benchmark/journal/gt.csv --pred experiments/eval/journal_markushreco.csv
python tools/evaluate.py --gt data/benchmark/molrecbench_wild_4636/gt.csv --pred experiments/eval/molrecbench_markushreco.csv
```

Additional walkthrough notebooks are provided in [tutorials/](tutorials/).

## Repository Structure

```text
MarkushReco/
├── README.md                    # Documentation (English)
├── README_zh.md                 # Documentation (Chinese)
├── LICENSE                      # Apache-2.0 License
├── requirements.txt             # Core Tier 1 dependencies
├── requirements-doc.txt         # Optional Tier 2 document dependencies
├── pipeline_run.py              # Single/batch Markush OCSR CLI
├── run_document_pipeline.py     # Full-page document parsing workflow CLI
├── configs/                     # Pipeline and asset YAML configurations
├── markushreco/                 # Core package
│   ├── api/                     # MarkushRecognizer facade and builders
│   ├── chemistry/               # Cheminformatics core, variations, OPSIN bridge, rendering
│   ├── core/                    # Geometry utilities, contracts, asset manager
│   ├── eval/                    # Strict Graph Match, Scaffold InChI, Entity F1, and HED evaluators
│   ├── pipeline/                # Post-processing modules and document workflow stages
│   └── vision/                  # Model wrappers (MolScribe-Markush, MarkushElem-OBB, PP-OCRv6)
├── tools/                       # Standalone evaluation CLI and 1:1 verification workbench
│   ├── evaluate.py              # Unified benchmark evaluator
│   └── pipeline_annotator/      # FastAPI + HTML5 Canvas 1:1 review interface
├── tutorials/                   # Jupyter walkthroughs
├── data/benchmark/              # Four-source ground-truth CSVs (gt.csv)
└── experiments/eval/            # Per-model prediction CSVs across 5,637 figures
```

## Acknowledgements

This work builds on open-source software and public benchmarks developed by the cheminformatics and computer vision communities. We gratefully acknowledge the authors and maintainers of:

- [MolScribe](https://github.com/thomas0809/MolScribe) (Qian et al.)
- [MolParser / MolParser-Real](https://github.com/dptech-corp/MolParser) (Fang et al.)
- [MarkushGrapher / MarkushGrapher-2](https://github.com/DS4SD/MarkushGrapher) (Morin, Strohmeyer et al.)
- [MarkushGlyph](https://doi.org/10.48550/arXiv.2607.28532) (Andonian et al.)
- [MolRecBench-Wild / MinerU.Chem](https://github.com/opendatalab/MinerU.Chem) (Yang et al.)
- [RDKit](https://github.com/rdkit/rdkit)
- [OPSIN](https://github.com/dan2097/opsin) (Lowe et al.)
- [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)
- [Ultralytics YOLO](https://github.com/ultralytics/ultralytics)
- [SoMarkAI/OXR](https://github.com/SoMarkAI/OXR)

## License

- **MarkushReco source code**: Released under the [Apache License 2.0](LICENSE).
- **Markush-RFG dataset**: Hosted at [yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG) under **CC BY-NC-SA 4.0**, inherited from the upstream `MolParser-Real` dataset.
- **Third-party components**: Adapted code under `external/molscribe/` and `external/opsin/` retains its original **MIT License** notices; `PP-OCR` remains under **Apache-2.0**. Separately installed runtime packages (`ultralytics`, `PyMuPDF`, `mineru` under **AGPL-3.0**) and user-cloned optional modules (`OXR` under the **OXR License**) are not bundled or re-licensed under Apache-2.0 and remain subject to their respective upstream licenses.

## Citation

The associated manuscript is currently under review. Citation details will be updated here upon publication.
