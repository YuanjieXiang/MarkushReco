# MarkushReco

[English](README.md) | **中文**

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![Dataset: Markush-RFG](https://img.shields.io/badge/HuggingFace-Markush--RFG-yellow.svg)](https://huggingface.co/datasets/yuanjier/MarkushRFG)
[![Dataset: MarkushElem-OBB](https://img.shields.io/badge/HuggingFace-MarkushElem--OBB-yellow.svg)](https://huggingface.co/datasets/yuanjier/MarkushElem-OBB)
[![Models: MarkushReco](https://img.shields.io/badge/HuggingFace-MarkushReco-orange.svg)](https://huggingface.co/yuanjier/MarkushReco)

**MarkushReco** 是面向化学专利与学术论文中复杂马库什结构的光学化学结构识别（OCSR）框架。

系统将保留二维原子坐标的分子图像感知与确定性几何-化学重构解耦，避免将二维分子图压平为一维无坐标字符序列。感知前端由三个模块组成：`MolScribe-Markush`（95.56M）、基于 `YOLOv11m-OBB` 的 `MarkushElem-OBB`（20.95M）以及 `PP-OCRv6 Small Rec`（5.27M），合计 121.8M 参数；后端结合平面射线求交、价态守恒校验与割边受限图搜索，直接输出标准 ChemAxon **CXSMILES**（覆盖取代基变异、跨环位置变异 `m:` 与括号频率变异 `Sg:n:`），同时完整保留原子级二维像素坐标，用于原位交互核验工作台（`tools/pipeline_annotator/`）及整页文档解析工作流。

## 基准评测结果

在包含 **5,637 幅真实化学结构图像**的四源多域基准上——涵盖 USPTO-M（$N=74$）、IP5-M（$N=878$）、Journal-M（$N=49$）及 MolRecBench-Wild（$N=4,636$，经 `tools/filter_mrb_markush.py` 确定性提取野生马库什子集 `MRB-M` $N=1,141$）——使用统一语法适配器与微平均池化统计的对比结果如下：

| 模型 | All-Markush (2,142) 严格 / InChI (%) | 全量汇总 (5,637) 严格 / InChI (%) | 取代基 / 位置 / 频率范围 / 频率整体 $F_1$ (%) | 平均 HED / $\le 2$ 步占比 (%) |
| :--- | :---: | :---: | :---: | :---: |
| MarkushGrapher-2 | 49.72 / 67.88 | 54.80 / 64.43 | 76.5 / 55.9 / 35.1 / 24.1 | 7.27 / 63.0 |
| MarkushGlyph | 48.97 / 69.09 | 52.21 / 65.94 | 79.3 / 48.2 / 33.9 / 26.1 | 6.94 / 61.4 |
| MolParser-Mobile V2 | 54.44 / 67.83 | 63.47 / 72.04 | 74.9 / 57.7 / 38.3 / 27.1 | 5.57 / 70.9 |
| **MarkushReco（本文）** | **62.98 / 80.02** | **63.88 / 77.59** | **81.8 / 75.4 / 66.3 / 51.0** | **3.74 / 77.2** |

- MarkushReco 在全部四源 2,142 例真实马库什汇总（`All-Markush`：**62.98%** 严格匹配与 **80.02%** 母核 InChI，较 MarkushGrapher-2、MarkushGlyph 与 MolParser-Mobile V2 分别领先 +13.26、+14.01 与 +8.54 pp，精确双侧 McNemar 检验对三款基线均 $p < 10^{-14}$）、全部三个定向专利与期刊基准（USPTO-M 78.38%、IP5-M 66.86%、Journal-M 79.59%，分别领先最强基线 20.27、12.19 与 8.16 pp）上均显著领先，并在 5,637 全集汇总上以 **63.88%** 位居首位（显著领先 MarkushGrapher-2 与 MarkushGlyph，$p < 10^{-50}$；数值小幅领先 MolParser-Mobile V2 63.47%，$p = 0.512$），同时在全部五项细粒度实体 $F_1$ 指标上全面领跑（频率角标 $F_1$ **58.6%**、频率综合 $F_1$ **51.0%**，接近次优基线 27.1% 的两倍）。
- 在保留立体化学考核（`remove_stereo=False`）下，MarkushReco 全集领先优势扩大至 **53.72%** 对 MolParser-Mobile V2 **47.68%**（+6.04 pp），并在 MolRecBench-Wild 全集上反超全部基线（**51.83%** 对 48.40%）。
- 在 5,637 幅测试图像上，人工编辑距离（HED）中位数为 **0.0 步**（均值 **3.74**，三款基线依次为 7.27、6.94 与 5.57），**77.2%** 的结果精确匹配或最多需 2 步微调即可完全修正，重度错误（$>5$ 步）比例降至 **14.6%**。
- 在单张 24 GB NVIDIA GeForce RTX 3090 上对 MolRecBench-Wild 同 512 张随机子集开展受控端到端测速（3 次重复中位数），MarkushReco 峰值吞吐达 **26.01 图/秒**（单流 p50 延迟 `0.494 s/图`），分别快于 MarkushGlyph（`3.36 图/秒`）约 **7.7 倍**、快于 MarkushGrapher-2（`0.53 图/秒`）约 **49 倍**。
- 仓库完整内置四源真值表（`data/benchmark/*/gt.csv`）、零外部依赖切分元数据（`data/benchmark/molrecbench_wild_4636/split_metadata.csv`）、确定性 `MRB-M` 筛选脚本（`tools/filter_mrb_markush.py`）、MolParser E-SMILES 对齐转换与审计脚本（`tools/convert_molparser_esmiles.py`、`tools/audit_esmiles_adapter.py`）、四模型预测结果（`experiments/eval/*.csv`）、六组渐进消融预测（`experiments/ablation/*.csv`）以及一键全表复现脚本（`tools/reproduce_paper_tables.py`）。

## 模型权重与外部资源

### 微调模型权重

`MolScribe-Markush`（`molScribe_markush.pth`）与 `MarkushElem-OBB`（`yolo_obb_v2.pt`）微调权重托管于 Hugging Face [yuanjier/MarkushReco](https://huggingface.co/yuanjier/MarkushReco)：

```bash
huggingface-cli download yuanjier/MarkushReco molScribe_markush.pth yolo_obb_v2.pt --local-dir experiments/ckpts
```

### 配套开源模型与数据集

| 组件 | 开源仓库 / 托管地址 | 用途 |
| :--- | :--- | :--- |
| Markush-RFG（118,539 图） | [yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG) | 坐标对齐的真实分子微调语料 |
| MarkushElem-OBB（20k 合成 + 750 真实 + 999 扩展） | [yuanjier/MarkushElem-OBB](https://huggingface.co/datasets/yuanjier/MarkushElem-OBB) | 6 类旋转框预训练/微调数据集与完整训练记录 |
| MolScribe（基础架构与 1m680k 权重） | [thomas0809/MolScribe](https://github.com/thomas0809/MolScribe) | 分子图感知主干网络 |
| Ultralytics YOLOv11m-OBB | [ultralytics/ultralytics](https://github.com/ultralytics/ultralytics) | 定向马库什图元检测器 |
| PP-OCRv6 Small Rec（ONNX） | [PaddlePaddle/PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) | 局部短文本识别（5.27M） |
| MolDetv2（可选 Tier 2） | [dptech-corp/MolParser](https://github.com/dptech-corp/MolParser) | 整页分子区域检测 |
| SoMarkAI/OXR（可选 Tier 2） | [SoMarkAI/OXR](https://github.com/SoMarkAI/OXR) | D-FINE 文档版面分析 |
| OPSIN（可选 Tier 2） | [dan2097/opsin](https://github.com/dan2097/opsin) | IUPAC 命名转 SMILES 回退 |
| 公开评测基准 | [MarkushGrapher](https://huggingface.co/datasets/ds4sd/MarkushGrapher), [MolRecBench-Wild](https://github.com/opendatalab/MinerU.Chem) | 专利与真实文献测试集 |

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
| `markush-ui` | [tools/pipeline_annotator/run.py](tools/pipeline_annotator/run.py) | 原位叠加交互核验工作台（`--port 8788`） |
| `markush-eval` | [tools/evaluate.py](tools/evaluate.py) | 四源基准统一评测脚本（`--gt`, `--pred`） |

### 复现论文评测指标

一条命令即可基于仓库内置真值与预测文件**完整复现论文正文与补充材料全部核心表格**（表 1、表 S3 含 Wilson 95% 置信区间与 McNemar 检验、表 S4、表 S5 立体化学敏感性、图 8 渐进消融、图 9 HED 分布与 SI S2.2 318 例图案取代基）：

```bash
python tools/reproduce_paper_tables.py --out-dir experiments/reproduced_tables --workers 2
```

也可使用 `tools/evaluate.py` 对单数据集快速核验（附加 `--include-mg2` 启用子图重叠与双向展开母核 InChI，附加 `--stereo` 启用表 S5 立体化学严格匹配）：

```bash
python tools/evaluate.py --gt data/benchmark/uspto_markush/gt.csv --pred experiments/eval/uspto_markush_markushreco.csv --include-mg2
python tools/evaluate.py --gt data/benchmark/ip5/gt.csv --pred experiments/eval/ip5_markushreco.csv --include-mg2
python tools/evaluate.py --gt data/benchmark/journal/gt.csv --pred experiments/eval/journal_markushreco.csv --include-mg2
python tools/evaluate.py --gt data/benchmark/molrecbench_markush/gt.csv --pred experiments/eval/molrecbench_markushreco.csv --include-mg2
python tools/evaluate.py --gt data/benchmark/molrecbench_wild_4636/gt.csv --pred experiments/eval/molrecbench_markushreco.csv --include-mg2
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
├── tools/                       # 独立评测脚本、一键复现脚本、MRB-M 筛选器与原位核验工作台
│   ├── evaluate.py              # 四源多域评测脚本（支持 --include-mg2 与 --stereo）
│   ├── reproduce_paper_tables.py # 一键复现论文正文与补充材料全部核心表格
│   ├── filter_mrb_markush.py    # 确定性 MRB-M（N=1,141）子集提取脚本
│   └── pipeline_annotator/      # FastAPI + HTML5 Canvas 原位核验界面
├── tutorials/                   # Jupyter 使用示例
├── data/benchmark/              # 四源基准真值表（gt.csv）与 MRB split_metadata.csv
├── experiments/eval/            # 5,637 例各模型预测结果 CSV
└── experiments/ablation/        # 5,637 例六组渐进消融预测结果 CSV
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
- **微调模型权重与自建数据集**：托管于 Hugging Face（[MarkushReco](https://huggingface.co/yuanjier/MarkushReco)、[Markush-RFG](https://huggingface.co/datasets/yuanjier/MarkushRFG) 与 [MarkushElem-OBB](https://huggingface.co/datasets/yuanjier/MarkushElem-OBB)），统一采用 **CC BY-NC-SA 4.0** 协议。

## 引用

相关研究论文目前正处于同行评审阶段，正式发表后将在此补充引用信息。
