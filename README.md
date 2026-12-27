# MarkushReco

**English** | [中文](README_zh.md)

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![Dataset: Markush-RFG](https://img.shields.io/badge/HuggingFace-Markush--RFG-yellow.svg)](https://huggingface.co/datasets/yuanjier/MarkushRFG)
[![Dataset: MarkushElem-OBB](https://img.shields.io/badge/HuggingFace-MarkushElem--OBB-yellow.svg)](https://huggingface.co/datasets/yuanjier/MarkushElem-OBB)
[![Models: MarkushReco](https://img.shields.io/badge/HuggingFace-MarkushReco-orange.svg)](https://huggingface.co/yuanjier/MarkushReco)

Official implementation of **MarkushReco**, an optical chemical structure recognition (OCSR) framework for Markush structures in chemical patents and academic articles.

MarkushReco decouples coordinate-preserving 2D molecular graph perception from deterministic geometric and chemical-valence reconstruction. Instead of flattening 2D diagrams into coordinate-free 1D token sequences, the pipeline runs three perception modules (`MolScribe-Markush` 95.56M, `MarkushElem-OBB` based on `YOLOv11m-OBB` 20.95M, and `PP-OCRv6 Small Rec` 5.27M; 121.8M parameters in total) followed by planar ray-casting, valence-conservation checks, and cut-edge restricted graph search. It outputs standard ChemAxon **CXSMILES** covering substituent variations, cross-ring position variations (`m:`), and bracketed frequency variations (`Sg:n:`), while retaining atom-level 2D pixel coordinates for in-situ interactive verification (`tools/pipeline_annotator/`) and full-page document parsing workflows.

## Benchmark Results

Evaluated on a four-source benchmark of **5,637 real chemical figures** spanning USPTO-M ($N=74$), IP5-M ($N=878$), Journal-M ($N=49$), and MolRecBench-Wild ($N=4,636$; deterministic Markush subset `MRB-M` $N=1,141$ extracted via `tools/filter_mrb_markush.py`) using unified syntax adapters and micro-averaged pooled reporting:

| Model | All-Markush (2,142) Strict / InChI (%) | Pooled Full (5,637) Strict / InChI (%) | Substituent / Position / Freq-Scope / Freq-Overall $F_1$ (%) | Mean HED / $\le 2$ Edits (%) |
| :--- | :---: | :---: | :---: | :---: |
| MarkushGrapher-2 | 49.72 / 67.88 | 54.80 / 64.43 | 76.5 / 55.9 / 35.1 / 24.1 | 7.27 / 63.0 |
| MarkushGlyph | 48.97 / 69.09 | 52.21 / 65.94 | 79.3 / 48.2 / 33.9 / 26.1 | 6.94 / 61.4 |
| MolParser-Mobile V2 | 54.44 / 67.83 | 63.47 / 72.04 | 74.9 / 57.7 / 38.3 / 27.1 | 5.57 / 70.9 |
| **MarkushReco (Ours)** | **62.98 / 80.02** | **63.88 / 77.59** | **81.8 / 75.4 / 66.3 / 51.0** | **3.74 / 77.2** |

- MarkushReco ranks first across all 2,142 authentic Markush structures (**62.98%** Strict Match and **80.02%** Scaffold InChI on `All-Markush`, outperforming MarkushGrapher-2, MarkushGlyph, and MolParser-Mobile V2 by +13.26, +14.01, and +8.54 pp, exact two-sided McNemar $p < 10^{-14}$ against all three baselines), leads USPTO-M (78.38%), IP5-M (66.86%), and Journal-M (79.59%) by 20.27, 12.19, and 8.16 pp over the strongest competing baseline, respectively, and retains the highest accuracy on the full 5,637 pooled benchmark (**63.88%** vs. MolParser-Mobile V2 63.47%, $p = 0.512$; $p < 10^{-50}$ vs. MarkushGrapher-2 and MarkushGlyph), while leading all five fine-grained entity $F_1$ categories (including **58.6%** Frequency-Subscript $F_1$ and **51.0%** Frequency-Overall $F_1$, nearly $2\times$ the runner-up at 27.1%).
- Under stereochemistry-aware evaluation (`remove_stereo=False`), MarkushReco widens its full-benchmark lead to **53.72%** vs. MolParser-Mobile V2 **47.68%** (+6.04 pp) and outperforms all baselines on MolRecBench-Wild (**51.83%** vs. 48.40%).
- Median Human Edit Distance (HED) is **0.0 operations** across all 5,637 figures (mean **3.74** vs. 7.27, 6.94, and 5.57 for MarkushGrapher-2, MarkushGlyph, and MolParser-Mobile V2), with **77.2%** of predictions exact or within two edits and severe failures ($>5$ edits) reduced to **14.6%**.
- Controlled end-to-end inference on a single 24 GB NVIDIA GeForce RTX 3090 GPU (512-image MolRecBench-Wild subset, 3-repeat median) reaches **26.01 images/s** (single-stream p50 `0.494 s/image`), running **7.7×** faster than MarkushGlyph (`3.36 images/s`) and **49×** faster than MarkushGrapher-2 (`0.53 images/s`).
- All ground-truth tables (`data/benchmark/*/gt.csv`), zero-dependency split metadata (`data/benchmark/molrecbench_wild_4636/split_metadata.csv`), deterministic `MRB-M` filter (`tools/filter_mrb_markush.py`), MolParser E-SMILES adapter & audit scripts (`tools/convert_molparser_esmiles.py`, `tools/audit_esmiles_adapter.py`), per-model prediction CSVs (`experiments/eval/*.csv`), 6-group ablation predictions (`experiments/ablation/*.csv`), and the one-click table reproduction script (`tools/reproduce_paper_tables.py`) are included in this repository.

## Checkpoints and External Resources

### Fine-Tuned Weights

Fine-tuned weights for `MolScribe-Markush` (`molScribe_markush.pth`) and `MarkushElem-OBB` (`yolo_obb_v2.pt`) are hosted on Hugging Face at [yuanjier/MarkushReco](https://huggingface.co/yuanjier/MarkushReco):

```bash
huggingface-cli download yuanjier/MarkushReco molScribe_markush.pth yolo_obb_v2.pt --local-dir experiments/ckpts
```

### Companion Models and Datasets

| Component | Repository / Source | Role |
| :--- | :--- | :--- |
| Markush-RFG (118,539 graphs) | [yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG) | Coordinate-aligned fine-tuning corpus |
| MarkushElem-OBB (20k synth + 750 real + 999 extra) | [yuanjier/MarkushElem-OBB](https://huggingface.co/datasets/yuanjier/MarkushElem-OBB) | 6-class OBB pre-training, fine-tuning, and training records |
| MolScribe (base architecture & 1m680k init) | [thomas0809/MolScribe](https://github.com/thomas0809/MolScribe) | Molecular graph perception backbone |
| Ultralytics YOLOv11m-OBB | [ultralytics/ultralytics](https://github.com/ultralytics/ultralytics) | Oriented Markush-element detector |
| PP-OCRv6 Small Rec (ONNX) | [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | Localized short-text OCR (5.27M) |
| MolDetv2 (optional Tier 2) | [dptech-corp/MolParser](https://github.com/dptech-corp/MolParser) | Full-page molecular region detection |
| SoMarkAI/OXR (optional Tier 2) | [SoMarkAI/OXR](https://github.com/SoMarkAI/OXR) | D-FINE document layout analysis |
| OPSIN (optional Tier 2) | [dan2097/opsin](https://github.com/dan2097/opsin) | IUPAC name-to-SMILES fallback |
| Evaluation Benchmarks | [MarkushGrapher](https://huggingface.co/datasets/ds4sd/MarkushGrapher), [MolRecBench-Wild](https://github.com/opendatalab/MinerU.Chem) | Public patent and literature test splits |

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
| `markush-ui` | [tools/pipeline_annotator/run.py](tools/pipeline_annotator/run.py) | Web-based in-situ interactive verification workbench (`--port 8788`) |
| `markush-eval` | [tools/evaluate.py](tools/evaluate.py) | Unified four-source benchmark evaluation (`--gt`, `--pred`) |

### Reproducing Benchmark Results

To reproduce **all manuscript and Supporting Information tables** (Table 1, Table S3 with Wilson 95% CIs & McNemar $p$-values, Table S4, Table S5 stereochemistry-aware, Fig. 8 progressive ablation, Fig. 9 HED, and SI Section S2.2 318 pattern-based R-groups) in one command from the archived repository CSVs:

```bash
python tools/reproduce_paper_tables.py --out-dir experiments/reproduced_tables --workers 2
```

For quick per-dataset evaluation with `tools/evaluate.py` (pass `--include-mg2` for Subgraph Score and bidirectional-expanded Scaffold InChI, and `--stereo` for stereochemistry-aware Table S5 scoring):

```bash
python tools/evaluate.py --gt data/benchmark/uspto_markush/gt.csv --pred experiments/eval/uspto_markush_markushreco.csv --include-mg2
python tools/evaluate.py --gt data/benchmark/ip5/gt.csv --pred experiments/eval/ip5_markushreco.csv --include-mg2
python tools/evaluate.py --gt data/benchmark/journal/gt.csv --pred experiments/eval/journal_markushreco.csv --include-mg2
python tools/evaluate.py --gt data/benchmark/molrecbench_markush/gt.csv --pred experiments/eval/molrecbench_markushreco.csv --include-mg2
python tools/evaluate.py --gt data/benchmark/molrecbench_wild_4636/gt.csv --pred experiments/eval/molrecbench_markushreco.csv --include-mg2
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
├── tools/                       # Standalone evaluation CLI, one-click table reproduction, MRB-M filter, and workbench
│   ├── evaluate.py              # Four-source benchmark evaluator (--include-mg2, --stereo)
│   ├── reproduce_paper_tables.py # One-click reproduction of all manuscript & SI tables
│   ├── filter_mrb_markush.py    # Deterministic MRB-M (N=1,141) subset extractor
│   └── pipeline_annotator/      # FastAPI + HTML5 Canvas in-situ verification interface
├── tutorials/                   # Jupyter walkthroughs
├── data/benchmark/              # Four-source ground-truth CSVs (gt.csv) and MRB split_metadata.csv
├── experiments/eval/            # Per-model prediction CSVs across 5,637 figures
└── experiments/ablation/        # 6-group progressive ablation prediction CSVs across 5,637 figures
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
- **Fine-tuned checkpoints & curated datasets**: Hosted on Hugging Face ([MarkushReco](https://huggingface.co/yuanjier/MarkushReco), [Markush-RFG](https://huggingface.co/datasets/yuanjier/MarkushRFG), and [MarkushElem-OBB](https://huggingface.co/datasets/yuanjier/MarkushElem-OBB)) under **CC BY-NC-SA 4.0**.

## Citation

The associated manuscript is currently under review. Citation details will be updated here upon publication.
