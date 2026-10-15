# CHANGELOG

本文件记录**跨机器（Windows 开发机 / Linux 服务器）共享的工程性变更**：环境依赖、运行时行为、
安全修复与已知问题。算法/业务改动请以 git 提交信息为准。

> 约定：`tests/`、`docs/`、`scripts/`、`deploy/`、`AGENT*.md` 按 `.gitignore` 属私有区，
> **不进仓库**；因此它们的内容变更不会出现在本文件里，需另行人工同步。

---

## 2026-10-15 — Linux 运行时修复 / ONNX GPU 加速 / 标注台鉴权修复

分支：`linux/env-onnx-gpu-src`（基于 `a3f83d6`），提交主题：

| 主题 |
|---|
| `chore(env)`: 锁定 Linux 运行时依赖并补齐 torchtext 兼容垫片 |
| `feat(onnx)`: 启用 ONNX Runtime CUDA 加速 |
| `fix(annotator)`: 修复 `X-Forwarded-For` 伪造导致的 operator 鉴权绕过 |
| `docs`: 新增根目录 CHANGELOG |
| `refactor(env)`: torchtext 垫片改为按需自动注入（免除安装步骤，Windows 端零改动） |

> **跨平台原则**：Windows 开发机当前已 100% 通过测试，本次全部改动对 Windows 端
> **不需要任何环境操作**（无需 pip install、无需重装依赖）。所有自动引导逻辑都在
> 「能力缺失时才生效」的前提下工作。

### 1. 安全修复（优先级最高）

`tools/pipeline_annotator/backend/auth.py::extract_client_ip()` 原先**无条件采信
`X-Forwarded-For`**。工作台以 `--host 0.0.0.0` 直连部署，该请求头完全由客户端可控，因此：

* 任意来源加一行 `X-Forwarded-For: 127.0.0.1` 即被判定为 localhost → **免密获得 operator 写权限**；
* 同一手段可绕过 `ANNOTATOR_ALLOWED_SUBNETS` 实验室网段白名单。

修复前/后实测（`203.0.113.9` 为白名单外来源）：

| 场景 | 修复前 | 修复后 |
|---|---|---|
| 直接 `POST /api/sessions` | 403 | 403 |
| 携带 `XFF: 127.0.0.1` 再 POST | **200（operator）** | 403 |
| 携带 `XFF: 127.0.0.1` 查询身份 | `is_localhost=True, role=operator` | 403 |
| 携带 `XFF: 10.32.20.9` | 白名单被绕过 | 403 |

修复方式：默认只使用 TCP 对端地址（`request.client.host`）；仅当部署在**可信反向代理**之后时，
通过环境变量 `ANNOTATOR_TRUST_PROXY=1` 显式开启采信。

> ⚠️ **双端同步提醒**：依赖 `X-Forwarded-For` 模拟远端客户端的旧测试会因此失败，需改为
> `TestClient(app, client=(ip, 12345))`。该测试文件属私有区（`**/tests/`），改动不会经 git 同步。

### 2. ONNX Runtime CUDA 加速

新增 `markushreco/core/utils/onnx_gpu.py`，在创建 ORT 会话前：

1. 以 `RTLD_GLOBAL` 预加载 `site-packages/nvidia/*/lib` 下的 CUDA/cuDNN 动态库
   （ORT wheel 的 RPATH 不包含这些 pip 库路径，缺库时 CUDA EP 会**静默退回 CPU**，
   而 `get_available_providers()` 仍会谎报可用）；
2. 为 MinerU 注入 CUDA 优先的 `ort_providers`，并设置 `MINERU_TABLE_DEVICE=cuda`。

`DocParsing.py`、`TextDetection.py` 中三个 ONNX 引擎（`OnnxTextRecEngine`/`MinerUDocParsingEngine`/
`TextDetectionModel`）接入该引导。回退 CPU：`export MARKUSHRECO_ONNX_DEVICE=cpu`。

实测（RTX 3090 / 驱动 560 / CUDA 12.6）：

| 模型 | CPU | CUDA | 加速 |
|---|---|---|---|
| PP-DocLayoutV2 版面 (800×800) | 431.8 ms | 18.3 ms | 23.6× |
| PP-FormulaNet_plus-M 公式 (384×384) | 23084 ms | 1848 ms | 12.5× |
| PP-OCRv6-tiny 文本检测 (640×640) | 31.5 ms | 2.6 ms | 12.1× |
| PP-OCRv6-small 文本识别 (48×640) | 9.1 ms | 2.0 ms | 4.3× |
| MinerU 单页端到端（稳态） | 5.19 s/页 | **1.91 s/页** | 2.7× |

### 3. 依赖与运行时（Linux）

新增 `constraints.txt`，并把 `requirements.txt` 收紧为：

| 依赖 | 变更 | 原因 |
|---|---|---|
| `rdkit` | `>=2023.03.1` → `==2024.3.5` | 黄金回归基准冻结的是 2024.3.x 的 `MolToCXSmiles` 空字段逗号格式，换版本会出现纯格式差异 |
| `OpenNMT-py` | `>=2.2.0` → `==2.2.0` | `>=` 会解析到 3.x，其 `MultiHeadedAttention` 删除 `layer_cache/step`，MolScribe 解码直接报错并返回空预测 |
| `onnxruntime` | → `onnxruntime-gpu>=1.20.1` | 需要 `CUDAExecutionProvider`；两者共用 `onnxruntime` 模块，**不可共存**，`pip check` 会提示 mineru 缺 onnxruntime，属预期 |
| `torch` 等 | 由 `constraints.txt` 锁 `2.6.0+cu126` | 防止 `OpenNMT-py>=3.5`（要求 `torch<2.3`）把 CUDA 12.6 栈降级成 2.2.2+cu121 |

新增 `external/onmt_torchtext_shim/`（垫片）：OpenNMT-py 2.2.0 的 `onmt/__init__.py`
会导入早已被 torchtext 删除的 `torchtext.data` API，而 Python 3.10 + torch 2.x 不存在可用版本；
MolScribe 推理并不经过该导入链，故用占位模块满足它。

**加载方式（按需、跨平台安全）**：`markushreco.core.utils.dependency_resolver`
在包导入时调用 `_ensure_legacy_torchtext_shim()`：

1. 若环境中**已有可导入的 `torchtext`**（Windows 开发机的情形）→ 什么都不做；
2. 否则把 `external/onmt_torchtext_shim` 注入 `sys.path`。

因此**无需 `pip install`，也不会遮蔽任何既有依赖**；已装 torchtext 的环境零改动。

### 4. Linux 环境搭建步骤（换机器照做）

```bash
ENV=markush; P=$HOME/.conda/envs/$ENV
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -c constraints.txt \
    timm==0.4.12 albumentations==1.1.0 OpenNMT-py==2.2.0
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -c constraints.txt mineru==4.0.12 pymupdf
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -c constraints.txt rdkit==2024.3.5
pip uninstall -y onnxruntime
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -c constraints.txt onnxruntime-gpu==1.23.2
# torchtext 垫片无需安装: 由 dependency_resolver 在缺 torchtext 时自动注入

# OPSIN 需要 JVM（系统无 java 且 sudo 需密码，故装进 conda 环境）
/opt/miniconda3/bin/conda install -n $ENV -c conda-forge openjdk=17 --no-deps -y
mkdir -p $P/etc/conda/activate.d
cat > $P/etc/conda/activate.d/00-java-home.sh <<'EOS'
export JAVA_HOME="$CONDA_PREFIX/lib/jvm"
export PATH="$JAVA_HOME/bin:$PATH"
EOS
```

### 5. 启动交互工作台

```bash
conda activate markush
cd /home/yuanjie/MarkushReco
python tools/pipeline_annotator/run.py \
    --host 0.0.0.0 --port 8000 \
    --allowed-subnets "10.32.20.*" \
    --no-browser
```

* 局域网：`http://10.32.20.133:8000`；回环免密 `operator`；局域网访客只读，编辑需密码
  （`--password` 或 `ANNOTATOR_PASSWORD`，默认 `markush2026`）
* 非白名单来源 403（含静态资源）
* 若置于反向代理之后，必须设置 `ANNOTATOR_TRUST_PROXY=1`，且代理需重写 `X-Forwarded-For`

### 6. 已知既有问题（非本次引入，已用原始克隆对照确认）

| 运行方式 | 原始克隆 | 当前 |
|---|---|---|
| `pytest tests/`（130 项基准） | 全过 | **130 passed** |
| `pytest tools/pipeline_annotator/tests/`（整目录） | 16 failed | 13 failed |
| `pytest tools/pipeline_annotator/tests/test_modes_and_storage_box.py`（单文件） | 8 passed | 8 passed |
| `pytest tools/pipeline_annotator/tests/test_backend_contract.py` | 14 passed | 14 passed |

根因：`test_backend_contract.py` 与 `test_decoupled_api_and_roi.py` 在**模块导入期**把
`PIPELINE_CACHE_DIR` 指向临时目录并在收尾 `shutil.rmtree`，而 `StorageManager` 是进程级单例，
后续测试模块继续复用 → SQLite 文件被删后重建为空库 → `no such table: sessions`。
属测试隔离缺陷，修复需把 cache 重定向改为带 teardown 的 fixture。

### 7. 回退

```bash
git revert <fix(annotator) 提交>     # 安全修复
git revert <feat(onnx) 提交>         # ONNX GPU
git revert <chore(env) 提交>         # 环境依赖
git revert <refactor(env) 提交>      # 垫片自动注入
export MARKUSHRECO_ONNX_DEVICE=cpu   # 仅运行时关闭 ONNX GPU
```