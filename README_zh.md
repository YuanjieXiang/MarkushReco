# MarkushReco: 高精度端到端马库什化学结构识别与全信息抽取系统

[English](README.md) | **中文说明**

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/license-Apache%202.0-green.svg)](LICENSE)
[![Tests Passing](https://img.shields.io/badge/tests-174%20passed-brightgreen.svg)](tests/)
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

## 📊 基准评测与性能对比 (Benchmark & Comparison)

我们在涵盖 **1,001 真实马库什样例** 的全量基准测试集上（包括 [IP5 专利基准](data/benchmark/ip5/gt.csv) [878 例]、[USPTO-Markush](data/benchmark/uspto_markush/gt.csv) [74 例] 与 [化学顶刊 Journal](data/benchmark/journal/gt.csv) [49 例]），对 **MarkushReco** 与当前公开的最先进代表性模型进行了严格全量评测：

| 模型 | 开源仓库 | Glyph Strict (严格同构) ↑ | MG2 Official (子图兼容) ↑ | 核心骨架 InChI ↑ | 人工编辑步数 (HED) ↓ |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **MarkushReco (Ours)** | *本项目* | **67.43% (675/1001)** | **70.63% (707/1001)** | **86.81%** | **4.13 步** |
| **MarkushReco (无修复后处理)** | *消融实验 (Raw 模型预测)* | 49.35% (494/1001) | 50.65% (507/1001) | 66.73% | 7.20 步 |
| **MarkushGlyph** | [EdisonScientific/glyph](https://github.com/EdisonScientific/glyph) | 47.25% (473/1001) | 59.74% (598/1001) | 74.03% | 7.26 步 |
| **MolParser-Mobile V2** | [dptech-corp/MolParser](https://github.com/dptech-corp/MolParser) | 44.26% (443/1001) | 45.65% (457/1001) | 65.43% | 9.06 步 |
| **MarkushGrapher-2** | [DS4SD/MarkushGrapher](https://github.com/DS4SD/MarkushGrapher) | 44.26% (443/1001) | 46.05% (461/1001) | 60.84% | 9.75 步 |

> [!NOTE]
> **两大评测协议的核心区别说明**：
> - **Glyph Strict (严格拓扑同构)**：要求骨架拓扑、全部取代基位点、位置异构多位点集合 ($m:$) 及重复单元 ($Sg:n$) 必须 100% 双向单射完全吻合。任何芳香性未配平、虚假碳链或位点标签错误均判定为 0 分，杜绝模型幻觉。
> - **MG2 Official (IBM 官方子图兼容)**：MarkushGrapher-2 采用的最大公共子图 (MCS) 协议，开启 `sanitize=False` 从而对芳香性破损具有极高容忍度，且对 $m:$ 和 $Sg:$ 采用单向召回率打分（不惩罚假阳性幻觉）。因而部分模型在此指标下会出现高达 $+12.49\%$ 的虚拟增益。
>
> 📖 **全维度评测与编辑步数阶梯深度分析**：
> 包含子数据集分项评测 (`journal`, `uspto_markush`, `ip5`)、结构实体诊断 ($P/R/F_1$)、人工审核修复成本分析以及完整的**人工编辑步数阶梯分布直方表**，请参阅交互式教程：
> 👉 **[tutorials/04_evaluation_benchmarks.ipynb](tutorials/04_evaluation_benchmarks.ipynb)**

---

## 🚀 快速上手 (Quick Start)

### 1. 环境准备与两档分级安装 (Two-Tier Setup)

MarkushReco 采用**两档分级架构 (Two-Tier Architecture)**，默认仅需安装轻量核心环境即可开箱运行分子识别与页面分子检测（推荐使用 Python 3.10+ / Anaconda）：

#### 第一档 (`core`，默认必选)：核心马库什识别 + 页面分子检测
支持 `markush-reco` CLI、`MarkushRecognizer` SDK、`/demo` 演示台及标注工作台 **模式一 (`mol_only`) 与模式二 (`mol_extract`)**，无需安装重型文档解析包（仅需下载约 20 MB 开源权重）：
```bash
# 1. 安装第一档核心 Python 依赖（推荐配合 constraints.txt 锁定 CUDA 与 RDKit 版本）
pip install -r requirements.txt -c constraints.txt

# 2. 执行环境体检并一键下载第一档开源权重（PP-OCRv6 轻量文本识别 ONNX + MolDet 分子检测 YOLO11n）
python -m markushreco.cli assets doctor
python -m markushreco.cli assets install
```

#### 第二档 (`doc`，按需可选)：整页文献/专利版面与表格全流程解析
仅当您需要使用 `markush-doc` CLI 或工作台 **模式三 (`full` 整页文献全信息抽取)** 时按需安装：
```bash
# 1. 安装第二档文档扩展依赖 (MinerU 4.0 ONNX) 并克隆 OXR 版面分析源码
pip install -r requirements-doc.txt -c constraints.txt
git clone https://github.com/SoMarkAI/OXR.git external/OXR

# 2. 按需下载第二档整页文档模型权重（OXR D-FINE 版面分析 + MinerU ONNX 模型包）
python -m markushreco.cli assets install --tier doc
```

> [!NOTE]
> * 专有微调核心权重（`experiments/ckpts/molScribe_markush.pth`、`experiments/ckpts/yolo_obb_v2.pt`）需手动放置于 `experiments/ckpts/` 目录，或通过 `MOLSCRIBE_CKPT_PATH` / `YOLO_OBB_PATH` 指定。
> * `OXR` 遵循其自身许可协议（见 [OXR LICENSE](https://github.com/SoMarkAI/OXR/blob/main/LICENSE)），通过 `external/OXR/` 本地挂载并在 `.gitignore` 中忽略，不随本仓库源码一并分发。

设置环境变量（系统内置动态依赖发现机制，支持自动探测 `external/molscribe`、`external/OXR` 及自定义目录）：
```powershell
# Windows PowerShell (基础推荐 — 大多数场景仅需此项)
$env:PYTHONPATH="e:\Desktop\MarkushReco"

# 若 molscribe 或 OXR 存放在自定义路径，可指定环境变量 (优先级高于内置路径)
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
高层门面 [MarkushRecognizer](markushreco/recognizer.py) 支持上下文管理器自动释放 GPU 显存，直接返回充血实体 `MarkushMolecule`：

```python
from markushreco import MarkushRecognizer

with MarkushRecognizer() as recognizer:
    # 单图或批次分子结构识别
    mol = recognizer.recognize("data/benchmark/ip5/0004919566_39_6.png")
    print(f"CXSMILES: {mol.cxsmiles}")
    print(f"是否包含马库什特征: {mol.is_markush()}, 原子数: {len(mol.atoms)}, 键数: {len(mol.bonds)}")
    
    # 2D 矢量图导出与 RDKit Mol 转换
    svg_data = mol.draw_svg(size=(400, 300))
    rdkit_mol = mol.to_rdkit(sanitize=False)
```

### 3. 全局 CLI 控制台命令
MarkushReco 注册了 4 大全局独立命令行工具（亦可通过统一分发器 `markush <cmd>` 调度）：

| 控制台命令 | 目标入口 | 功能说明 |
|---|---|---|
| `markush-reco` | [pipeline_run.py](pipeline_run.py) | 单图与批处理分子 OCSR 推理 (`--save_vis`, `--batch_size`) |
| `markush-doc` | [run_document_pipeline.py](run_document_pipeline.py) | 文献/专利整页 6 阶段抽取流水线 (`-i page.png -o out/`) |
| `markush-ui` | [tools/pipeline_annotator/run.py](tools/pipeline_annotator/run.py) | 启动交互式全栈复核与分流工作台 (`--port 8788`) |
| `markush-eval` | [tools/evaluate.py](tools/evaluate.py) | Glyph Strict 与 MG2 标准基准评测 (`--gt`, `--pred`) |

```bash
# 全局 CLI 调用示例
markush-reco -i data/benchmark/ip5/0004919566_39_6.png --save_vis
markush-doc  -i data/benchmark/jmc_annotated/sample.png -o experiments/runs/doc_pipeline/ --save_vis
markush-ui   --port 8788
markush-eval --gt data/benchmark/ip5/gt.csv --pred experiments/runs/predict/predictions.csv
```

### 4. 领域聚合根与化学不变量守卫
- **`PatentDocument`**：文献抽取全景聚合根，支持导出为 Pandas 表格 (`doc.to_dataframe()`)、化学工业标准 SD 文件 (`doc.export_sdf("compounds.sdf")`) 以及科研审阅报告 (`doc.to_markdown()`)。
- **`ChemicalInvariantGuard`**：实时拦截五价碳 (Texas carbon)、芳香性破损与离散噪点碎片，支持通过 `mol.repair_invariants()` 或 `MarkushRecognizer(auto_repair=True)` 进行启发式自动化学修复。

### 5. 🎓 交互式 Jupyter Notebook 教程 (Tutorials)
在 [tutorials/](tutorials/) 目录中提供了 4 部即开即用、可直接交互执行的教程：
- **[01_quickstart_recognition.ipynb](tutorials/01_quickstart_recognition.ipynb)**：单图/批处理分子 OCSR 识别、充血实体 `MarkushMolecule` 探索、2D 矢量图导出与上下文资源安全释放。
- **[02_patent_document_pipeline.ipynb](tutorials/02_patent_document_pipeline.ipynb)**：文献全页 6 阶段抽取流水线、聚合根 `PatentDocument` 深度操作、Pandas 表格分析与工业级 SDF 导出。
- **[03_chemical_invariant_guards.ipynb](tutorials/03_chemical_invariant_guards.ipynb)**：化学不变量守卫体系、五价碳/破损芳香性拦截与启发式自动化学修复。
- **[04_evaluation_benchmarks.ipynb](tutorials/04_evaluation_benchmarks.ipynb)**：学术评测复现、Glyph Strict 与 MG2 双协议对比、多进程加速测评与 HED 编辑距离诊断。

---

## 📂 项目结构概览

```text
MarkushReco/
├── AGENTS.md                    # Agent 开发规范与架构守则
├── README.md                    # 英文技术文档 (Primary)
├── README_zh.md                 # 中文技术文档 (Mirror)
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
├── markushreco/                 # 核心算法业务包 (纯英文实现，单文件<=500行)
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
├── external/                    # 项目外部依赖包目录 (external/molscribe, external/opsin, external/OXR)
├── research/                    # 学术论文稿件与文献调研材料 (manuscript, literature)
├── scripts/                     # 批处理脚本与离线分析工具
├── tests/                       # 自动化回归测试套件 (228+ 项测试, ~35 秒安全网)
├── tutorials/                   # 交互式 Jupyter Notebook 教程 (4 部全景教学指南)
├── work/                        # [临时工作区] 所有临时脚本与试探文件存放处 (git ignored)
├── data/                        # 数据中心 (benchmark, datasets, samples)
├── experiments/                 # 实验与结果产物 (ckpts, pred_cache, runs)
└── _archive/                    # 历史模型与工程备份归档 (legacy_models, backups)
```

---

## 🧪 自动化测试与持续验证

本系统拥有严密的黄金回归测试与领域契约安全网，任何代码更新必须保证测试全部通过：

```bash
# 1. 运行核心回归测试套件 (覆盖 API、立体化学、取代基展开、文献流水线等 228+ 测试)
python -m pytest tests/ -v

# 2. 运行交互式教程语法与结构契约测试
python -m pytest tests/test_tutorials.py -v

# 3. 运行标注工作台契约测试
python -m pytest tools/pipeline_annotator/tests/test_backend_contract.py -v

# 4. 运行架构代码行数限制测试 (确保单文件<=500行)
python -m pytest tools/pipeline_annotator/tests/test_file_line_limits.py -v
```

---

## ⚙️ 环境变量参考

| 环境变量 | 用途 | 示例 |
|---|---|---|
| `PYTHONPATH` | 项目根目录 (确保 `markushreco` 包可导入) | `e:\Desktop\MarkushReco` |
| `MOLSCRIBE_PATH` | MolScribe 源码目录路径 (优先级 2) | `D:\projects\molscribe` |
| `OXR_REPO_PATH` | OXR `services/layout_analyze` 源码目录路径 | `external/OXR/services/layout_analyze` |
| `OXR_DFINE_PATH` | OXR D-FINE 版面分析模型权重路径 (`last.pth`) | `experiments/ckpts/last.pth` |
| `EXTERNAL_PROJECTS_DIR` | 外部依赖父目录路径 (优先级 2 备用) | `D:\projects\external` |
| `ANNOTATOR_PASSWORD` | 标注工作台局域网访问授权密码 | `markush2026` |
| `MARKUSHRECO_ONNX_DEVICE` | 强制 ONNX 推理设备 (`cuda` 或 `cpu`) | `cuda` |
| `MINERU_TABLE_DEVICE` | MinerU 表格推理设备 (`cuda` 或 `cpu`) | `cuda` |

---

## 📄 开源协议与第三方声明 (License & Third-Party Notices)

* **MarkushReco 源代码**：统一采用 **Apache License, Version 2.0**（见 [LICENSE](LICENSE)），与团队前作 [RGReco](https://github.com/YuanjieXiang/RGReco) 保持一致。
* **Markush-RFG 数据集**：托管于 Hugging Face（[yuanjier/MarkushRFG](https://huggingface.co/datasets/yuanjier/MarkushRFG)），沿用上游 `MolParser-Real` 衍生数据许可，采用 **CC BY-NC-SA 4.0**（署名-非商业性使用-相同方式共享 4.0 国际许可）。
* **第三方组件与依赖声明**：
  * `external/molscribe/`（MolScribe）与 `external/opsin/`（OPSIN）继续保留其原始 **MIT License** 版权声明；`external/MolRecBench-Wild/` 与 `PP-OCR` 遵循 **Apache-2.0**。
  * 由用户通过 `pip` 另行安装的运行依赖（如基于 **AGPL-3.0** 的 `ultralytics`、`PyMuPDF`、`mineru`）及用户自行克隆的可选扩展（受 **OXR License** 约束的 `OXR`）均未打包或重许可于本仓库下，仍受其各自上游开源协议约束。
