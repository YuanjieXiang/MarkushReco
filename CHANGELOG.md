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

### 5. 工作台访客身份提示与登录入口修复（UX）

**现象**：从局域网点进工作台，顶部没有任何身份提示，也找不到输入密码的地方，
用户完全不知道自己处于"访客只读"状态。

**根因**：后端 `/api/auth/status` 返回 `{success, role, is_localhost, ...}`（**无 `status` 字段**），
而 `frontend/js/modules/dialog_auth.js::syncStatus()` 判断的是 `res.status === 'ok'` ——
条件恒为假，`_renderBadge()` 从不执行，于是 `#auth-role-container` 永远为空，
角色徽标与"登录为操作员"按钮**都**没有渲染。

**修复**：

1. `dialog_auth.js`：改为按 `res.role` 渲染（两种响应封装都健壮）；心跳判断改用 `renewed`；
2. `index.html` + `pipeline.css`：新增**醒目访客横幅**（顶部黄条：身份 + 说明 + 登录按钮），
   仅对"非本机访客"显示，本机与操作员自动隐藏；
3. 后端 `routers/auth.py`：`AuthResponse` 与 logout/heartbeat 统一补上 `status: "ok"`，
   与 `tasks.py` / `pipeline_ops.py` 的既有约定对齐；
4. i18n：`auth.guestBannerTitle` / `auth.guestBannerHint` 双语补齐（zh_CN / en_US 各 823 键，零漂移）。

**真实浏览器验证**（Playwright，`work/shot_auth_ui.py`）：

| 步骤 | 结果 |
|---|---|
| 局域网访客打开页面 | 🟡 `Guest (Read-Only)` 徽标 + 顶部横幅 + "Login as Operator" 按钮 |
| 点击登录 | 🔐 密码弹窗出现，密码框可输入 |
| 输入操作员密码 | 🟢 `Operator` 徽标，横幅自动消失 |
| 点击"释放控制权" | 回到 🟡 访客状态 |
| 本机回环访问 | 🟢 `Operator (Local)`，横幅不显示 |
| 未登录点任何编辑操作 | 弹 Toast + 自动弹出登录框（原有逻辑，现在可达） |

截图：`work/shot_guest.png`、`work/shot_guest_login_modal.png`、`work/shot_operator_after_login.png`、`work/shot_operator.png`。

**顺带发现（既有问题，与本次改动无关）**：安装 Playwright 后，此前一直被 `importorskip`
跳过的 3 个 UI 测试首次真正执行，暴露出 `tests/test_e2e_ui.py` 的**硬编码中文断言**
与界面默认语言（i18n 默认 `en-US`）冲突。已在测试内固定 `mr_lang=zh-CN`；修复后
`test_ui_i18n_and_shortcuts.py` / `test_e2e_ui.py` / `test_i18n_coverage.py` 共 **9 项全部通过**
（含 CJK 零容忍扫描）。⚠️ 界面**默认语言是英文**（`i18n.js: localStorage.getItem('mr_lang') || 'en-US'`），
如需默认跟随浏览器语言，需改这一行。

### 6. 操作者租约加固（单编辑者互斥）与界面语言自动跟随

**问题**：互斥本来就有，但"有人在编辑时别人仍能拿到编辑权"。两个成因（都被实测证实）：

1. `login()` 只在 `_active_ip != client_ip` 时拒绝 —— **同一 IP**（同机第二个浏览器/标签页、
   或 NAT 后）的第二次登录会直接覆盖 `_active_token`，正在编辑的人被**静默踢掉**
   （他直到下次写入才收到 403）；
2. `HEARTBEAT_TIMEOUT_SECONDS = 30`（仅 30 秒）过短，浏览器后台标签页的定时器被节流
   （间隔 >30s 很常见）→ 租约被静默回收，他人趁虚而入。

**修复**：

* `login()`：只要存在**未过期**的租约，任何人（含同 IP）都不能顶替；唯一例外是持有者本人
  带原 token 重新登录（幂等续期、不换 token）。被拒返回 409，消息含持有者 IP、已空闲秒数、
  自动释放倒计时（同 IP 明确标注 `another browser/tab`）。
* 空闲上限 30s → **480s (8 分钟)**，可用 `ANNOTATOR_IDLE_TIMEOUT_SECONDS` 调整。
* 新增 `frontend/js/modules/auth_lease.js`：**只有真实用户输入**（mouse/key/wheel/touch）才续租；
  无输入 2 分钟后停止心跳 → 服务端再等 8 分钟释放 → **净效果 ≈ 10 分钟不操作自动掉线**
  （正是需求所述行为）。闲置时提示一次；租约失效时提示并自动退回访客。
* 登录框新增提示条：显示"谁正在编辑 + 还剩多久自动释放"
  （`/api/auth/status` 新增 `active_operator_idle_seconds` / `lease_auto_release_in_seconds`）。
* 本机（回环）始终是最高权限，可随时释放他人租约：
  `curl -X POST http://127.0.0.1:8000/api/auth/logout`。

**实测**：

| 场景 | 结果 |
|---|---|
| A 登录后，**同一 IP** 的 B 尝试登录 | 409，提示 `another browser/tab, idle 0s, auto-release in 480s` |
| B 的登录框 | 显示租约持有者提示条；B 全程保持访客 |
| A 是否被顶掉 | 否，仍是操作员 |
| A 点"释放控制权"后 B 登录 | 成功 |
| 空闲上限设为 5s 的实例：登录 → 8 秒不心跳 | 租约自动释放（`has_active_operator=False`），他人随后登录成功 |

**界面语言自动跟随浏览器**：`i18n.js` 优先级改为
`localStorage.mr_lang`（人工选择）→ `navigator.languages`（以 `zh` 开头→简体中文）→ **英文兜底**。
实测 `locale=zh-CN` → 中文界面，`locale=en-US` → 英文界面，无保存值时按浏览器语言决定。

**模块化**：为守住 Iron Law 5（≥70% 文件 <300 行），把租约逻辑从 `dialog_auth.js` 拆到
`auth_lease.js`（239 + 116 行），比例回到 70.6%。

### 7. 启动交互工作台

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

### 8. 已知既有问题（非本次引入，已用原始克隆对照确认）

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

### 9. 回退

```bash
git revert <fix(annotator) 提交>     # 安全修复
git revert <feat(onnx) 提交>         # ONNX GPU
git revert <chore(env) 提交>         # 环境依赖
git revert <refactor(env) 提交>      # 垫片自动注入
export MARKUSHRECO_ONNX_DEVICE=cpu   # 仅运行时关闭 ONNX GPU
```