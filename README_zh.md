# MarkushReco：基于分子图感知与确定性几何化学重构解耦的马库什结构光学识别框架

[English](README.md) | **中文说明**

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![HF Dataset](https://img.shields.io/badge/🤗%20Dataset-Markush--RFG-yellow.svg)](https://huggingface.co/datasets/yuanjier/MarkushRFG)
[![HF Checkpoints](https://img.shields.io/badge/🤗%20Models-MarkushReco-orange.svg)](https://huggingface.co/yuanjier/MarkushReco)

**MarkushReco** 是一款面向化学专利与药物化学文献复杂**马库什结构**的开源光学化学结构识别（OCSR）框架。区别于将二维化学图压平为无坐标一维字符序列的端到端模型，MarkushReco 将**保留二维像素坐标的视觉感知**与**确定性几何化学重构**解耦，在完整保留原子级原图像素坐标的前提下，原生恢复取代基变异、跨环位置变异（`m:`）与括号频率变异（`Sg:n:`），输出标准 ChemAxon **CXSMILES**，并直接支持 1:1 原位交互核验。

### 核心能力
1. **解耦式马库什识别引擎**：融合 `MolScribe-Markush`（~88M）、`BracketText-OBB`（`YOLOv11n-OBB`，~2.7M）与 `PP-OCRv6`（~10M），总参数约 100M，后端通过平面射线求交、化合价守恒约束与割边受限图搜索确定性重构三类变异（单张 12 GB RTX 3060 实测均速 `0.286 s/图`）。
2. **坐标对齐数据集与公开权重**：配套 **Markush-RFG**（118,539 例跨专利与文献像素对齐真实样本，托管于 [Hugging Face](https://huggingface.co/datasets/yuanjier/MarkushRFG)）及公开微调模型权重（托管于 [Hugging Face](https://huggingface.co/yuanjier/MarkushReco)）。
3. **1:1 原位交互核验工作台与文档扩展原型**：内置基于二维像素坐标的网页端交互核验界面（[tools/pipeline_annotator/](tools/pipeline_annotator/)）及六阶段整页文献多模态抽取原型流水线。

---

## 📊 评测结果（四源 5,637 例统一基准）

在涵盖 **IP5 五局专利**（$N=878$）、**USPTO 美国专利**（$N=74$）、**化学期刊盲测集**（$N=49$）与 **MolRecBench-Wild**（$N=4,636$，含 MRB-A 1,917、MRB-B 1,798、MRB-C 921）的 **5,637 例**统一基准上，采用统一语法适配器与评测脚本的横向对比结果如下：

| 模型 | 六子集宏平均<br>严格匹配率 (%) ↑ | 5,637 全集池化<br>严格匹配率 (%) ↑ | 全集母核<br>InChI (%) ↑ | 取代基 / 位置 / 频率范围 / 频率综合<br>$F_1$ (%) ↑ | 平均 HED ↓ / $\le 2$ 步 (%) ↑ |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **MarkushGrapher-2** | 44.57 | 47.95 | 59.82 | 62.6 / 31.0 / 32.1 / 21.6 | 7.74 / 58.6 |
| **MarkushGlyph** | 45.74 | 44.90 | 62.32 | 72.3 / 29.5 / 26.4 / 21.0 | 7.55 / 56.3 |
| **MolParser-Mobile V2** | 50.34 | 53.47 | 61.88 | 50.4 / 35.4 / 36.2 / 25.8 | 7.46 / 61.7 |
| **MarkushReco（Ours）** | **65.70** | **63.31** | **77.47** | **80.3 / 70.5 / 66.7 / 47.4** | **3.77 / 77.0** |

* MarkushReco 在 5,637 例全集上的**中位人工编辑步数（HED）为 0.0 步**，累计 **77.0%** 的预测至多微调 2 步即可完全修正，重度重绘比例（$>5$ 步）压缩至 **14.8%**。
* 四源基准真值表（`data/benchmark/*/gt.csv`）及各模型预测文件（`experiments/eval/*.csv`）均随本仓库公开以便独立复核。

---

## 📦 预训练权重与外部开源资源索引

### 1. MarkushReco 微调权重（Hugging Face）
从 [yuanjier/MarkushReco](https://huggingface.co/yuanjier/MarkushReco) 下载两个核心微调权重至 `experiments/ckpts/`：

```bash
huggingface-cli download yuanjier/MarkushReco molScribe_markush.pth yolo_obb_v2.pt --local-dir experiments/ckpts
```

### 2. 所用第三方开源模型与数据集

| 组件 | 开源仓库 / 托管地址 | 开源协议 | 用途 |
| :--- | :--- | :--- | :--- |
| **Markush-RFG**（118,539 例） | [yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG) | CC BY-NC-SA 4.0 | 二维像素坐标对齐微调数据集 |
| **MolScribe**（基础架构与初始化权重） | [thomas0809/MolScribe](https://github.com/thomas0809/MolScribe) | MIT | 分子图感知底座 |
| **Ultralytics YOLOv11n-OBB** | [ultralytics/ultralytics](https://github.com/ultralytics/ultralytics) | AGPL-3.0 | 旋转非共价排版图元检测器 |
| **PP-OCRv6（ONNX）** | [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | Apache-2.0 | 轻量级局部化学短文本识别 |
| **MolDetv2**（可选 Tier 2） | [dptech-corp/MolParser](https://github.com/dptech-corp/MolParser) | Apache-2.0 | 整页分子区域检测 |
| **SoMarkAI / OXR**（可选 Tier 2） | [SoMarkAI/OXR](https://github.com/SoMarkAI/OXR) | OXR License | D-FINE 文档版面分析 |
| **OPSIN**（可选 Tier 2） | [dan2097/opsin](https://github.com/dan2097/opsin) | MIT | IUPAC 系统命名转 SMILES 回退 |
| **公开评测基准** | [MarkushGrapher-2 IP5](https://huggingface.co/datasets/ds4sd/MarkushGrapher)、[MolRecBench-Wild](https://github.com/opendatalab/MinerU.Chem) | 遵循上游协议 | 专利与野生文献评测集 |

---

## 🚀 快速开始

### 1. 环境安装（两层模块化架构）

推荐使用 Python 3.10+（Conda 环境）：

#### Tier 1：单图马库什识别与页面分子抽取核心（默认推荐）
```bash
# 1. 安装核心 Python 依赖
pip install -r requirements.txt -c constraints.txt

# 2. 自动下载 Tier 1 开源运行时权重（PP-OCRv6 ONNX + MolDetv2）
python -m markushreco.cli assets doctor
python -m markushreco.cli assets install

# 3. 从 Hugging Face 下载 MarkushReco 微调权重
huggingface-cli download yuanjier/MarkushReco molScribe_markush.pth yolo_obb_v2.pt --local-dir experiments/ckpts
```

#### Tier 2：整页文档抽取原型扩展（可选）
```bash
pip install -r requirements-doc.txt -c constraints.txt
git clone https://github.com/SoMarkAI/OXR.git external/OXR
python -m markushreco.cli assets install --tier doc
```

配置 `PYTHONPATH` 指向本地仓库目录（或运行 `pip install -e .`）：
```bash
# Linux / macOS
export PYTHONPATH="/path/to/MarkushReco"

# Windows PowerShell
$env:PYTHONPATH="/path/to/MarkushReco"
```

### 2. Python SDK（`MarkushRecognizer`）
```python
from markushreco import MarkushRecognizer

with MarkushRecognizer() as recognizer:
    mol = recognizer.recognize("path/to/markush_image.png")
    print(f"CXSMILES: {mol.cxsmiles}")
    print(f"Is Markush: {mol.is_markush()}, Atoms: {len(mol.atoms)}, Bonds: {len(mol.bonds)}")
    svg_data = mol.draw_svg(size=(400, 300))
    rdkit_mol = mol.to_rdkit(sanitize=False)
```

### 3. 命令行工具与论文评测复现
| 命令 | 对应脚本 | 说明 |
| :--- | :--- | :--- |
| `markush-reco` | [pipeline_run.py](pipeline_run.py) | 单图与批量马库什识别推理（`--save_vis`, `--batch_size`） |
| `markush-doc` | [run_document_pipeline.py](run_document_pipeline.py) | 整页文献六阶段抽取原型（`-i page.png -o out/`） |
| `markush-ui` | [tools/pipeline_annotator/run.py](tools/pipeline_annotator/run.py) | 1:1 原位交互核验工作台（`--port 8788`） |
| `markush-eval` | [tools/evaluate.py](tools/evaluate.py) | 四源基准统一评测脚本（`--gt`, `--pred`） |

复现论文四源基准评测指标：
```bash
python tools/evaluate.py --gt data/benchmark/ip5/gt.csv --pred experiments/eval/ip5_markushreco.csv
python tools/evaluate.py --gt data/benchmark/uspto_markush/gt.csv --pred experiments/eval/uspto_markush_markushreco.csv
python tools/evaluate.py --gt data/benchmark/journal/gt.csv --pred experiments/eval/journal_markushreco.csv
python tools/evaluate.py --gt data/benchmark/molrecbench_wild_4636/gt.csv --pred experiments/eval/molrecbench_markushreco.csv
```
交互式使用教程见 [tutorials/](tutorials/)。

---

## 🙏 致谢（Acknowledgements）

本项目的实现得益于化学信息学与计算机视觉开源社区的卓越贡献。谨向 **MolScribe**、**MolParser / MolParser-Real**、**MarkushGrapher & MarkushGrapher-2**、**MarkushGlyph**、**MolRecBench-Wild / MinerU.Chem**、**RDKit**、**OPSIN**、**PaddleOCR**、**Ultralytics YOLO** 及 **SoMarkAI/OXR** 的作者与维护者致以诚挚谢意。

---

## 📄 开源协议与第三方声明

* **MarkushReco 源代码**：采用 **Apache License 2.0** 协议（[LICENSE](LICENSE)），与姊妹项目 [RGReco](https://github.com/YuanjieXiang/RGReco) 保持一致。
* **Markush-RFG 数据集**：托管于 Hugging Face（[yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG)），沿用上游 `MolParser-Real` 许可条款，采用 **CC BY-NC-SA 4.0** 协议。
* **第三方组件**：`external/molscribe/` 与 `external/opsin/` 中的适配代码沿用原 **MIT** 协议，`PP-OCR` 沿用 **Apache-2.0** 协议；用户另行安装的运行时依赖（`ultralytics`、`PyMuPDF`、`mineru` 等 **AGPL-3.0** 依赖）及可选克隆扩展（`OXR` 遵循 **OXR License**）均独立受各自上游协议约束。

---

## 📖 引用（Citation）

如果 **MarkushReco** 或 **Markush-RFG** 对您的研究有所帮助，请引用：

```bibtex
@article{xiang2026markushreco,
  title   = {{MarkushReco}: Optical Markush Structure Recognition via Decoupled Molecular Graph Perception and Deterministic Geometric-Chemical Reconstruction},
  author  = {Xiang, Yuanjie and He, Jinwen and Liu, Wei},
  journal = {Manuscript submitted to Journal of Cheminformatics},
  year    = {2026},
  url     = {https://github.com/YuanjieXiang/MarkushReco}
}
```
