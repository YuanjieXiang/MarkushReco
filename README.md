# MarkushReco: 高精度端到端马库什化学结构识别与全信息抽取系统

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![Tests Passing](https://img.shields.io/badge/tests-130%20passed-brightgreen.svg)](tests/)
[![FastAPI](https://img.shields.io/badge/workbench-FastAPI%20%2B%20Canvas-orange.svg)](tools/pipeline_annotator/)

**MarkushReco** 是专为化学专利与科技文献中复杂的**马库什化学结构 (Markush Structures)** 设计的高精度端到端光学化学结构识别 (OCSR) 与文献图文全信息抽取系统。

系统提供两大核心能力：
1. **底层单分子/图表马库什 OCSR 引擎**：原生识别变位异构挂点、括号重复聚合单元与多位置取代基，输出工业标准 ChemAxon CXSMILES；
2. **顶层整页文献/专利端到端全信息抽取流水线**：涵盖版面分析、双轨抽取、文本语义实体分类、拓扑空间共指关系抽取、LLM 结构化取代基解析与衍生化合物全自动拓扑枚举装配。
3. **全栈交互式标注、分流 (Triage) 与人机复核工作台**：轻量级 FastAPI + 纯原生 Canvas 前端，支持局域网协同与双阶段质检。

---

## 📖 背景与核心价值 (Background & Significance)

在药物研发与化学生物学专利保护中，发明人普遍使用**马库什结构 (Markush Structures)** 来保护一系列具有相似骨架的化合物通式。一个典型的真实文献场景往往是**“图-文-表多模态混合排版”**：
1. **通式母核 (Scaffold)** 与变异位点（如 $R_1, R_2$、波浪键/虚线挂点）；
2. **频次变体 (Frequency Variations)**：括号包围的重复聚合单元或变频基团（如 $-(CH_2)_n-$）；
3. **变位异构 (Position Variations)**：挂载于芳环中心或跨多个环原子的非定域连接位点；
4. **编号标签与共指关系**：如 `1a-f`, `Compound 3` 标注在分子图侧边，与正文/表格建立映射；
5. **多重取代基定义 (Substituent Text / Tables)**：随附文本或多行多列的 R-Group 表格。

**传统挑战**：主流单分子 OCSR 模型（如 DECIMER, MolScribe 原始版, OSRA）均针对确定性单分子设计，在处理马库什结构时会将括号、变量和非定域挂点误识别为非法碳链或噪点，或依赖破坏母核骨架的暴力图像抹白与腐蚀，且无法打通整页文献图文关联。

**MarkushReco 的解决方案**：
* 采用专有马库什拓扑识别模型 **MolScribe-Markush** 拓扑底座，原生识别变位挂点 `[*]` 与编号挂点 `[1*]`...`[8*]`，无需任何破坏性图像抹白；
* 配合分子文本与括号定向检测模型 **BracketText-OBB** (多任务旋转边界框检测)，单次前向同时检出括号、连接点与文字；
* **常驻 JVM 化学命名引擎 (OPSIN)** 与三重化学文本解析算法，具备化学价态感知、超原子空间展开与多自由基异构体装配能力；
* **6阶段文献图文流水线**：集成 36 维多模态文本分类与 50 维拓扑空间竞争特征的匈牙利二分图共指匹配（RxnScribe 验证集标签匹配率达 99.07%），结合 LLM/规则双轨取代基抽取实现全自动产物装配；
* **工业级交付**：组装为标准 **CXSMILES**（包含 `|Sg:...|` 拓展语义）、**MolRecBench** 评测格式以及结构化化合物知识库。

---

## 🏗️ 核心架构与数据流 (Pipeline Flow)

### 1. 完整文献全流程抽取流水线 (Document-to-Markush Pipeline)

```mermaid
flowchart TD
    subgraph S1 ["Stage 1: 文档版面解析 (Layout Parsing)"]
        In["输入文献页面/图表图像"] --> DocParser["版面分析引擎 (DocParsing / YOLO / MinerU)"]
        DocParser --> RegMol["分子图/化学图像区域"]
        DocParser --> RegTbl["取代基表格区域"]
        DocParser --> RegTxt["随附文字/脚注区域"]
    end

    subgraph S2 ["Stage 2: 双轨解耦提取与识别 (Dual-Track Extraction)"]
        RegMol --> MolDet["分子检测器 (MolExtraction)"]
        MolDet --> MolCrops["分子结构切片"]
        MolCrops --> OCSR["【核心】Markush OCSR 引擎 (BracketText-OBB + MolScribe-Markush)"]
        OCSR --> ScaffoldCXSMILES["母核拓扑与连接点 (CXSMILES)"]

        RegMol & RegTxt --> TextDet["文本检测与 OCR (PP-OCRv6 ONNX)"]
        RegTbl --> TblParser["表格结构化解析 (AdaptiveTableDetector)"]
        TextDet --> AllTextBoxes["候选文本实体框"]
        TblParser --> StructuredTableData["结构化表格矩阵 (2D Grid)"]
    end

    subgraph S3 ["Stage 3: 文本实体语义分类 (Text Classification)"]
        AllTextBoxes --> Feat36D["提取 36 维多模态几何与文本特征"]
        Feat36D --> TextClassifier["梯度提升树分类器 (HistGradientBoosting)"]
        TextClassifier --> IDBoxes["化合物编号标签 (Identifiers: 1a, 2b, Compd 3)"]
        TextClassifier --> CondBoxes["过滤文本 (反应条件/溶剂/说明)"]
    end

    subgraph S4 ["Stage 4: 拓扑共指关系抽取 (Coreference Matching)"]
        MolCrops & IDBoxes --> EdgePairs["候选关联边生成 (Mol_i, Label_j)"]
        EdgePairs --> Feat50D["提取 50 维空间拓扑竞争特征"]
        Feat50D --> RelModel["关系连边预测模型"]
        RelModel --> Hungarian["匈牙利二分图全局最优匹配"]
        Hungarian --> CorefLinks["精准绑定: 分子骨架 <---> 编号标签"]
    end

    subgraph S5 ["Stage 5: 取代基结构化解析 (Substituent Structuring)"]
        StructuredTableData & CondBoxes & ScaffoldCXSMILES --> LLMExtractor["LLM / 正则规则双轨解析引擎"]
        LLMExtractor --> SubMap["标准化取代基字典: {ID: {R1: 'Me', R2: '4-F-Ph'}}"]
    end

    subgraph S6 ["Stage 6: 全局 Markush 组装与产物衍生 (Assembly & Enumeration)"]
        ScaffoldCXSMILES & CorefLinks & SubMap --> MolAssembler["RDKit 拓扑替换组装器"]
        MolAssembler --> FinalOutput["交付物: 母核 + 取代基表格 + 装配化合物 SMILES 集合"]
    end
```

---

## 🚀 快速上手 (Quick Start)

### 1. 环境准备与依赖安装
推荐使用 Python 3.10+ 环境（如 Anaconda/Miniconda）：
```bash
# 激活环境并安装依赖
pip install -r requirements.txt
```

设置环境变量（系统内置多级动态依赖发现机制，支持自动探测 `external/molscribe` 及自定义目录）：
```powershell
# Windows PowerShell (基础推荐 — 大多数场景仅需此项)
$env:PYTHONPATH="e:\Desktop\MarkushReco"

# 若 molscribe 存放在自定义路径，可指定环境变量 (优先级高于内置路径)
$env:MOLSCRIBE_PATH="D:\projects\molscribe"
# 或指定包含 molscribe 的父目录
$env:EXTERNAL_PROJECTS_DIR="D:\projects\external"
```
```bash
# Linux / macOS
export PYTHONPATH="/path/to/MarkushReco"
export MOLSCRIBE_PATH="/path/to/molscribe"
```

### 2. 命令行一键推理 (CLI)

#### A. 核心单分子图 / 批处理 OCSR 推理 (`pipeline_run.py`)
使用根目录的端到端 CLI 工具 [pipeline_run.py](pipeline_run.py)，结果默认存放在标准 YOLO 风格的 `experiments/runs/predict/` 目录下：

```bash
# 识别单张分子图片 (输出至 experiments/runs/predict/predictions.csv, 生成 6-Panel 可视化)
python pipeline_run.py -i data/benchmark/ip5/0004919566_39_6.png --save_vis

# 批量处理图片文件夹，单次前向批处理聚合
python pipeline_run.py -i data/benchmark/ip5/ -o experiments/runs/predict/ip5_out.csv --batch_size 4
```

#### B. 完整文献/专利整页全流程抽取 (`run_document_pipeline.py`)
输入整页文献图像，执行版面解析、分子检测、OCR、共指关联与取代基自动装配：

```bash
# 处理整页文献，生成结构化 JSON 与可视化调试面板
python run_document_pipeline.py -i data/benchmark/jmc_annotated/sample.png -o experiments/runs/doc_pipeline/ --save_vis
```

#### C. 启动全栈标注、分流审查与人机复核工作台 (`tools/pipeline_annotator/run.py`)
提供现代化交互式 Web 审查界面，支持双阶段标注（文档级与分子拓扑级）、局域网协同与实时化学价态合规审查：

```bash
# 启动标注 Web 服务 (默认监听 8788 端口，自动拉起浏览器)
python tools/pipeline_annotator/run.py --port 8788
```

### 3. 标准 Markush 评测 (Evaluation CLI)
使用 [tools/evaluate.py](tools/evaluate.py) 进行标准马库什图同构匹配精度评测：

```bash
# 单模型评测
python tools/evaluate.py --gt data/benchmark/ip5/gt.csv --pred experiments/runs/predict/predictions.csv

# 多模型横向对比评测 (自动生成对比报表)
python tools/evaluate.py --gt data/benchmark/ip5/gt.csv \
    --pred "MolScribe_Markush=experiments/runs/predict/predictions.csv" \
           "Baseline=experiments/_archive/legacy_experiments_202608/run/ip5_output.csv" \
    --output_dir experiments/runs/eval/
```

### 4. Python API 高层解耦调用
`markushreco.api` 提供了模块化、高内聚、对外稳定的函数接口：

```python
import cv2
from markushreco.api import (
    recognize_molecule_batch,
    detect_molecules,
    molgraph_to_cxsmiles,
)

# 1. 读取分子图像 (BGR 格式)
img = cv2.imread("data/benchmark/ip5/0004919566_39_6.png")

# 2. 批量识别分子拓扑图 (返回强类型 MolGraph 对象)
graphs = recognize_molecule_batch([img])
mol_graph = graphs[0]

# 3. 转换为 ChemAxon CXSMILES 拓展格式
cxsmiles = molgraph_to_cxsmiles(mol_graph)
print("识别结果 CXSMILES:", cxsmiles)
```

---

## 📂 项目结构概览

```text
MarkushReco/
├── AGENT.md                     # Agent 工作守则与协作开发规范
├── AGENTS.md                    # Agent 规范兼容镜像
├── README.md                    # 本文档
├── requirements.txt             # 生产环境依赖规格
├── pipeline_run.py              # 单图/批次纯分子图端到端 OCSR 推理 CLI
├── run_document_pipeline.py     # 完整整页文献/专利端到端全信息抽取 CLI
├── configs/                     # 系统集中配置中心 (pipeline.yaml, models.yaml, base.yaml)
├── docs/                        # 各模块技术文档与设计规格
│   ├── FULL_PIPELINE_ARCHITECTURE.md # 6阶段全流程文献马库什抽取架构文档
│   ├── architecture.md          #   系统核心架构与数据流技术文档
│   ├── models.md                #   模型配置、检查点与加载指南
│   ├── substituent_parsing.md   #   取代基文本解析与多位置解析算法
│   └── evaluation.md            #   马库什图同构与标准评测体系
├── markushreco/                 # 核心算法业务包
│   ├── api/                     # 统一高层解耦 API 门面 (对外部工程/下游系统开放)
│   ├── chemistry/               # 化学信息学核心领域层 (取代基、立体化学、OPSIN 桥接、价键守卫)
│   ├── config/                  # 集中配置中心 (强类型 Pydantic V2)
│   ├── core/                    # 底层支撑基础层 (geometry, contracts, system_limits, utils)
│   ├── eval/                    # 解耦的标准 Glyph 马库什评测引擎
│   ├── markush/                 # 马库什语义解析 (变位异构、重复单元、片段过滤)
│   ├── models/                  # 模型封装 (MolScribe-Markush, BracketText-OBB, TextRec)
│   ├── pipeline/                # 推理调度流水线
│   │   ├── markush_pipeline.py  #     核心单图 OCSR 调度门面与批处理切片
│   │   ├── batch_ocr.py         #     批处理 OCR 聚合器
│   │   ├── document/            #     完整 6 阶段文献流水线实现
│   │   ├── pdf/                 #     PDF 渲染与切片管线
│   │   └── postprocessor.py     #     拓扑后处理与环位变位异构解析
│   ├── resources/               # 静态词典与化学资源文件 (abbreviations.csv, superatoms)
│   ├── substituent_extraction/  # 规则与模式化取代基抽取引擎 (带置信度打分)
│   ├── substituent_text/        # 取代基文本公式解析与解析树
│   ├── utils/                   # 工具库 (dependency_resolver, pred_cache, converters)
│   └── vision/                  # 计算机视觉与深度学习模型层 (DocParsing, MolExtraction, table_detector)
├── tools/                       # 独立工具套件与交互工作台
│   ├── pipeline_annotator/      # 全栈可视化标注、分流 (Triage) 与人机复核工作台
│   └── evaluate.py              # 标准马库什评测 CLI 入口
├── external/                    # 项目内置外部依赖包 (external/molscribe, external/opsin)
├── research/                    # 学术论文稿件与文献调研材料 (manuscript, literature)
├── scripts/                     # 批处理脚本与离线分析工具
├── tests/                       # 自动化回归测试套件 (130 项测试, ~30 秒安全网)
├── work/                        # [临时工作区] 所有临时脚本与试探文件存放处 (git ignored)
├── data/                        # 数据中心 (benchmark, datasets, samples)
├── experiments/                 # 实验与结果产物 (ckpts, pred_cache, runs)
└── _archive/                    # 历史模型与工程备份归档 (legacy_models, backups)
```

---

## 🧪 自动化测试与持续验证

本系统拥有严密的黄金回归测试与领域契约安全网，任何代码更新必须保证测试全部通过：

```bash
# 运行核心回归测试套件 (覆盖 API、立体化学、取代基展开、文献流水线等)
python -m pytest tests/ -v
```
基准状态：**130 项测试全部通过** (约 30 秒)。

```bash
# 运行标注工作台契约测试
python -m pytest tools/pipeline_annotator/tests/test_backend_contract.py -v
```
基准状态：**14 项契约测试全部通过**。

---

## ⚙️ 环境变量参考

| 环境变量 | 用途 | 示例 |
|---|---|---|
| `PYTHONPATH` | 项目根目录 (确保 `markushreco` 包可导入) | `e:\Desktop\MarkushReco` |
| `MOLSCRIBE_PATH` | MolScribe 源码目录路径 (优先级 2) | `D:\projects\molscribe` |
| `EXTERNAL_PROJECTS_DIR` | 外部依赖父目录路径 (优先级 2 备用) | `D:\projects\external` |
| `ANNOTATOR_PASSWORD` | 标注工作台局域网访问授权密码 | `markush2026` |
