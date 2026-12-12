# MarkushReco

[English](README.md) | **中文**

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![Dataset: Markush-RFG](https://img.shields.io/badge/HuggingFace-Markush--RFG-yellow.svg)](https://huggingface.co/datasets/yuanjier/MarkushRFG)
[![Models: MarkushReco](https://img.shields.io/badge/HuggingFace-MarkushReco-orange.svg)](https://huggingface.co/yuanjier/MarkushReco)

**MarkushReco** 是面向化学专利与药物化学文献中复杂马库什结构的光学化学结构识别（OCSR）框架。

系统将保留二维原子坐标的分子图像感知与确定性几何-化学重构解耦，避免将二维分子图压平为一维无坐标字符序列。感知前端由三个模块组成：`MolScribe-Markush`（约 88M）、基于 `YOLOv11m-OBB` 的 `MarkushElem-OBB`（约 20.9M）以及 `PP-OCRv6 Small Rec`（约 5.2M），合计约 114M 参数；后端结合平面射线求交、价态守恒校验与割边受限图搜索，直接输出标准 ChemAxon **CXSMILES**（覆盖取代基变异、跨环位置变异 `m:` 与括号频率变异 `Sg:n:`），同时完整保留原子级二维像素坐标，用于 1:1 原位交互核验工作台（`tools/pipeline_annotator/`）及整页文档解析工作流。

## 基准评测结果

在包含 **5,637 幅真实化学结构图像**的四源统一评测基准上——涵盖 IP5 专利（$N=878$）、USPTO 专利（$N=74$）、化学期刊测试集（$N=49$）及 MolRecBench-Wild（$N=4,636$，细分为 MRB-A $1,917$、MRB-B $1,798$、MRB-C $921$）——使用统一语法适配器与评测脚本的对比结果如下：

| 模型 | 六子集宏平均严格匹配 (%) | 全量汇总 (5,637) 严格匹配 (%) | 全量母核 InChI (%) | 取代基 / 位置 / 频率范围 / 频率整体 $F_1$ (%) | 平均 HED / $\le 2$ 步占比 (%) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| MarkushGrapher-2 | 44.57 | 47.95 | 59.82 | 62.6 / 31.0 / 32.1 / 21.6 | 7.74 / 58.6 |
| MarkushGlyph | 45.74 | 44.90 | 62.32 | 72.3 / 29.5 / 26.4 / 21.0 | 7.55 / 56.3 |
| MolParser-Mobile V2 | 50.34 | 53.47 | 61.88 | 50.4 / 35.4 / 36.2 / 25.8 | 7.46 / 61.7 |
| **MarkushReco（本文）** | **66.47** | **63.38** | **77.42** | **80.2 / 69.5 / 66.3 / 51.0** | **3.77 / 77.0** |

- MarkushReco 在全部六个评测子集的严格图同构与子图重叠两项协议上均位列第一，精确双侧 McNemar 配对检验在 5,637 全集上相对三款基线均达到 $p < 10^{-51}$（1,001 例马库什密集子集均 $p < 10^{-26}$）；结合针对极小角标的留白预处理与受限字符集解码，频率角标 $F_1$ 达到 **58.6%**、频率综合 $F_1$ 达到 **51.0%**（接近次优基线 25.8% 的两倍）。
- 在 5,637 幅测试图像上，人工编辑距离（HED）中位数为 **0.0 步**，**77.0%** 的结果最多需 2 步微调即可完全修正，重度错误（$>5$ 步）比例降至 **14.8%**。
- 在单张 12 GB NVIDIA GeForce RTX 3060 上，端到端处理 5,024 幅 MolRecBench-Wild 图像耗时 **1,436.86 s**（平均 `0.286 s/图`，吞吐 `3.50 图/秒`）。
- 仓库内置四源真值表（`data/benchmark/*/gt.csv`）与各模型预测结果（`experiments/eval/*.csv`），可直接复现评测指标。

## 模型权重与外部资源

### 微调模型权重

`MolScribe-Markush`（`molScribe_markush.pth`）与 `MarkushElem-OBB`（`yolo_obb_v2.pt`）微调权重托管于 Hugging Face [yuanjier/MarkushReco](https://huggingface.co/yuanjier/MarkushReco)：

```bash
huggingface-cli download yuanjier/MarkushReco molScribe_markush.pth yolo_obb_v2.pt --local-dir experiments/ckpts
```

### 配套开源模型与数据集

| 组件 | 开源仓库 / 托管地址 | 开源协议 | 用途 |
| :--- | :--- | :--- | :--- |
| Markush-RFG（118,539 图） | [yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG) | CC BY-NC-SA 4.0 | 坐标对齐的真实分子微调语料 |
| MolScribe（基础架构与 1m680k 权重） | [thomas0809/MolScribe](https://github.com/thomas0809/MolScribe) | MIT | 分子图感知主干网络 |
| Ultralytics YOLOv11m-OBB | [ultralytics/ultralytics](https://github.com/ultralytics/ultralytics) | AGPL-3.0 | 定向马库什图元检测器 |
| PP-OCRv6 Small Rec（ONNX） | [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | Apache-2.0 | 局部短文本识别（约 5.2M） |
| MolDetv2（可选 Tier 2） | [dptech-corp/MolParser](https://github.com/dptech-corp/MolParser) | Apache-2.0 | 整页分子区域检测 |
| SoMarkAI/OXR（可选 Tier 2） | [SoMarkAI/OXR](https://github.com/SoMarkAI/OXR) | OXR License | D-FINE 文档版面分析 |
| OPSIN（可选 Tier 2） | [dan2097/opsin](https://github.com/dan2097/opsin) | MIT | IUPAC 命名转 SMILES 回退 |
| 公开评测基准 | [MarkushGrapher](https://huggingface.co/datasets/ds4sd/MarkushGrapher), [MolRecBench-Wild](https://github.com/opendatalab/MinerU.Chem) | 沿用上游协议 | 专利与真实文献测试集 |

## 环境安装

建议使用 Python 3.10+（推荐 Conda 环境），依赖按两层划分：

### Tier 1：核心单图马库什识别（默认）

```bash
# 1. 安装核心 Python 依赖
pip install -r requirements.txt -c constraints.txt

# 2. 下载开源运行时资产（PP-OCRv6 ONNX 与 MolDetv2）
python -m markushreco.cli assets doctor
python -m markushreco.cli assets install

# 3. 从 Hugging Face 下载 MarkushReco 微调权重
huggingface-cli download yuanjier/MarkushReco molScribe_markush.pth yolo_obb_v2.pt --local-dir experiments/ckpts
```

### Tier 2：整页文档解析工作流（可选）

```bash
pip install -r requirements-doc.txt -c constraints.txt
git clone https://github.com/SoMarkAI/OXR.git external/OXR
python -m markushreco.cli assets install --tier doc
```

将仓库根目录加入 `PYTHONPATH`（或通过 `pip install -e .` 可编辑安装）：

```bash
# Linux / macOS
export PYTHONPATH="/path/to/MarkushReco"

# Windows PowerShell
$env:PYTHONPATH="/path/to/MarkushReco"
```

## 使用方式

### Python 接口

```python
from markushreco import MarkushRecognizer

with MarkushRecognizer() as recognizer:
    mol = recognizer.recognize("path/to/markush_image.png")
    print(f"CXSMILES: {mol.cxsmiles}")
    print(f"Is Markush: {mol.is_markush()}, Atoms: {len(mol.atoms)}, Bonds: {len(mol.bonds)}")
    svg_data = mol.draw_svg(size=(400, 300))
    rdkit_mol = mol.to_rdkit(sanitize=False)
```

### 命令行入口

| 命令 | 对应脚本 | 说明 |
| :--- | :--- | :--- |
| `markush-reco` | [pipeline_run.py](pipeline_run.py) | 单图与批量马库什 OCSR 推理（`--save_vis`, `--batch_size`） |
| `markush-doc` | [run_document_pipeline.py](run_document_pipeline.py) | 六阶段整页文档解析工作流（`-i page.png -o out/`） |
| `markush-ui` | [tools/pipeline_annotator/run.py](tools/pipeline_annotator/run.py) | 1:1 原位叠加交互核验工作台（`--port 8788`） |
| `markush-eval` | [tools/evaluate.py](tools/evaluate.py) | 四源基准统一评测脚本（`--gt`, `--pred`） |

### 复现论文评测指标

直接使用 `tools/evaluate.py` 对仓库内归档真值（`data/benchmark/`）与预测文件（`experiments/eval/`）进行核验：

```bash
python tools/evaluate.py --gt data/benchmark/ip5/gt.csv --pred experiments/eval/ip5_markushreco.csv
python tools/evaluate.py --gt data/benchmark/uspto_markush/gt.csv --pred experiments/eval/uspto_markush_markushreco.csv
python tools/evaluate.py --gt data/benchmark/journal/gt.csv --pred experiments/eval/journal_markushreco.csv
python tools/evaluate.py --gt data/benchmark/molrecbench_wild_4636/gt.csv --pred experiments/eval/molrecbench_markushreco.csv
```

交互式分步示例见 [tutorials/](tutorials/) 目录。

## 目录结构

```text
MarkushReco/
├── README.md                    # 英文文档
├── README_zh.md                 # 中文文档
├── LICENSE                      # Apache-2.0 开源协议
├── requirements.txt             # 核心 Tier 1 依赖
├── requirements-doc.txt         # 可选 Tier 2 文档抽取依赖
├── pipeline_run.py              # 单图/批量马库什 OCSR 入口
├── run_document_pipeline.py     # 整页文档解析工作流入口
├── configs/                     # 流水线与资产 YAML 配置
├── markushreco/                 # 核心算法包
│   ├── api/                     # MarkushRecognizer 公共接口与构建器
│   ├── chemistry/               # 化学信息学核心、变异解析、OPSIN 桥接与渲染
│   ├── core/                    # 平面几何、数据契约与资产管理
│   ├── eval/                    # 严格图匹配、母核 InChI、实体 F1 与 HED 评测器
│   ├── pipeline/                # 后处理重构模块与文档工作流阶段
│   └── vision/                  # 模型封装（MolScribe-Markush, MarkushElem-OBB, PP-OCRv6）
├── tools/                       # 独立评测脚本与 1:1 交互核验工作台
│   ├── evaluate.py              # 四源统一评测脚本
│   └── pipeline_annotator/      # FastAPI + HTML5 Canvas 1:1 核验界面
├── tutorials/                   # Jupyter 使用示例
├── data/benchmark/              # 四源基准真值表（gt.csv）
└── experiments/eval/            # 5,637 例各模型预测结果 CSV
```

## 致谢

本项目依托化学信息学与计算机视觉社区的众多优秀开源工作与公开数据集。谨向以下项目的作者与维护团队致谢：

- [MolScribe](https://github.com/thomas0809/MolScribe)（Qian et al.）
- [MolParser / MolParser-Real](https://github.com/dptech-corp/MolParser)（Fang et al.）
- [MarkushGrapher / MarkushGrapher-2](https://github.com/DS4SD/MarkushGrapher)（Morin, Strohmeyer et al.）
- [MarkushGlyph](https://doi.org/10.48550/arXiv.2607.28532)（Andonian et al.）
- [MolRecBench-Wild / MinerU.Chem](https://github.com/opendatalab/MinerU.Chem)（Yang et al.）
- [RDKit](https://github.com/rdkit/rdkit)
- [OPSIN](https://github.com/dan2097/opsin)（Lowe et al.）
- [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)
- [Ultralytics YOLO](https://github.com/ultralytics/ultralytics)
- [SoMarkAI/OXR](https://github.com/SoMarkAI/OXR)

## 开源协议

- **MarkushReco 源代码**：采用 [Apache License 2.0](LICENSE) 开源协议发布。
- **Markush-RFG 数据集**：托管于 [yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG)，沿用上游 `MolParser-Real` 数据集许可条款，采用 **CC BY-NC-SA 4.0** 协议。
- **第三方组件**：`external/molscribe/` 与 `external/opsin/` 中改编代码沿用其原始 **MIT** 许可声明；`PP-OCR` 沿用 **Apache-2.0**。独立安装的运行时依赖（`ultralytics`、`PyMuPDF`、`mineru`，采用 **AGPL-3.0**）以及用户自行克隆的可选扩展（`OXR`，采用 **OXR License**）未打包进本仓库，亦不以 Apache-2.0 重新授权，各自仍受上游协议约束。

## 引用

相关研究论文目前正处于同行评审阶段，正式发表后将在此补充引用信息。
