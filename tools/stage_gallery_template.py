# -*- coding: utf-8 -*-
"""MarkushReco Four-Stage Slicing and Benchmark Comparison Gallery HTML Template."""

import json
from typing import Any, Dict, List

from tools.stage_gallery_assets import GALLERY_CSS, get_gallery_js

HTML_SHELL_PREFIX = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>MarkushReco Four-Stage Slicing & Comparison Gallery</title>
    <style>
"""

HTML_BODY_LAYOUT = """</head>
<body>
    <header>
        <h1>🔬 MarkushReco 四阶段切片与标准对比画廊 (统一化学渲染版)</h1>
        <div class="subtitle">
            严格遵循规范: <b>GT 与 Final (Col 2 & 6)</b> 采用标准美学 2D 布局 (无坐标，紫色环心虚线+括号) ｜ <b>Stage 1~4 (Col 3~6)</b> 采用 RDKit 纯白画布真实坐标保留
        </div>
    </header>

    <div class="controls-panel">
        <div class="control-row">
            <span class="control-label">📐 布局模式:</span>
            <div class="chip active" data-type="layout" data-val="layout-grid3">3列自适应双行 (默认·推荐)</div>
            <div class="chip" data-type="layout" data-val="layout-split">2+4 分区分组 (输入真值 vs 4步流转)</div>
            <div class="chip" data-type="layout" data-val="layout-grid2">2列巨幅大图 (50% 宽)</div>
            <div class="chip" data-type="layout" data-val="layout-row6">6列单行紧凑 (宽屏一览)</div>
        </div>

        <div class="control-row">
            <span class="control-label">👁️ 快速预设:</span>
            <div class="chip" data-type="preset" data-val="all">显示全部 6 栏</div>
            <div class="chip" data-type="preset" data-val="final_vs_gt">仅 最终对比 (GT vs Final)</div>
            <div class="chip" data-type="preset" data-val="trio_comparison">三图并排 (原图 vs GT vs 最终)</div>
            <div class="chip" data-type="preset" data-val="flow">仅 4 步管线流转 (Stage 1~4)</div>
            <div class="chip" data-type="preset" data-val="universal_diff">仅 通用修复损益 (Stage 1 vs 2)</div>
        </div>
        <div class="control-row">
            <span class="control-label">📑 单栏显隐:</span>
            <div class="col-toggle-chip active" data-col="col1_orig">[✓] 1. 原图与检测</div>
            <div class="col-toggle-chip active" data-col="col2_gt">[✓] 2. GT 真值 (美学)</div>
            <div class="col-toggle-chip active" data-col="col3_final">[✓] 3. 最终结果 (美学)</div>
            <div class="col-toggle-chip active" data-col="col4_stage1_raw">[✓] 4. 原生预测 (坐标)</div>
            <div class="col-toggle-chip active" data-col="col5_stage2_universal">[✓] 5. 通用后处理 (坐标)</div>
            <div class="col-toggle-chip active" data-col="col6_stage3_ocr">[✓] 6. OCR协同 (坐标)</div>
        </div>

        <div class="control-row">
            <span class="control-label">⚡ 评测结果:</span>
            <div class="chip active" data-type="status" data-val="all">全部结果 (ALL)</div>
            <div class="chip success" data-type="status" data-val="pass">🟢 仅看正确 (PASS)</div>
            <div class="chip danger" data-type="status" data-val="fail">🔴 仅看错误 (FAIL)</div>
        </div>

        <div class="control-row">
            <span class="control-label">📚 数据集过滤:</span>
            <div class="chip active" data-type="ds" data-val="all">全部数据集</div>
            <div class="chip" data-type="ds" data-val="journal">Journal (文献)</div>
            <div class="chip" data-type="ds" data-val="uspto_markush">USPTO Markush (专利)</div>
            <div class="chip" data-type="ds" data-val="ip5">IP5 (五局专利)</div>
        </div>

        <div class="control-row">
            <span class="control-label">🎯 损益与消融分类:</span>
            <div class="chip active" data-type="triage" data-val="all">全部状态 (ALL)</div>
            <div class="chip success" data-type="triage" data-val="Universal Fix">🟢 通用纠偏 (Univ Fix)</div>
            <div class="chip success" data-type="triage" data-val="OCR Fix">🟢 OCR协同纠偏 (OCR Fix)</div>
            <div class="chip" data-type="triage" data-val="Consistent Pass" style="border-color:#38bdf8;color:#38bdf8">🔵 原生稳定通过 (Consistent)</div>
            <div class="chip danger" data-type="triage" data-val="Universal Regression">🔴 通用致错 (Univ Reg)</div>
            <div class="chip danger" data-type="triage" data-val="OCR Regression">🔴 OCR致错 (OCR Reg)</div>
            <div class="chip danger" data-type="triage" data-val="Universal Over-prune">🔴 通用过度修剪</div>
            <div class="chip purple" data-type="triage" data-val="Variation Mismatch">🟣 变位拓扑失准</div>
            <div class="chip warning" data-type="triage" data-val="Attach Mismatch">🟡 挂点失配</div>
            <div class="chip" data-type="triage" data-val="Model Inherent" style="border-color:#94a3b8;color:#94a3b8">⚪ 原生模型缺陷</div>
        </div>

        <div class="control-row" style="justify-content: space-between;">
            <div style="display: flex; gap: 10px; align-items: center;">
                <span class="control-label">🔍 样本检索:</span>
                <input type="text" id="search-input" class="search-input" placeholder="输入样本名称 (如 default_image_16, 0005816576...)">
            </div>
        </div>

        <div class="stats-bar">
            <div class="stats-item">总计收录: <b id="stat-total">0</b></div>
            <div class="stats-item">当前展示: <b id="stat-filtered">0</b></div>
            <div class="stats-item">最终正确率: <b id="stat-acc">0%</b></div>
            <div class="stats-item" title="仅原生预测+Markush后处理的准确率">消融基准(Raw): <b id="stat-raw-acc" style="color:var(--primary)">0%</b></div>
            <div class="stats-item" title="通用修复+Markush后处理的准确率">通用修复后(+Univ): <b id="stat-univ-acc" style="color:#60a5fa">0%</b></div>
            <div class="stats-item">通用纠偏(Univ Fix): <b id="stat-univ-fix" style="color:var(--success)">0</b></div>
            <div class="stats-item">OCR纠偏(OCR Fix): <b id="stat-ocr-fix" style="color:var(--success)">0</b></div>
            <div class="stats-item">稳定通过(Consistent): <b id="stat-consistent" style="color:var(--primary)">0</b></div>
            <div class="stats-item">致错(Regressions): <b id="stat-reg" style="color:var(--danger)">0</b></div>
        </div>
    </div>

    <div id="gallery-container" class="layout-grid3"></div>

    <div id="modal" onclick="closeModal()">
        <span id="modal-close">&times;</span>
        <div id="modal-img-container">
            <img id="modal-img" src="" alt="Zoomed view" onclick="event.stopPropagation()">
        </div>
    </div>

    <script>
"""

HTML_SHELL_SUFFIX = """    </script>
</body>
</html>
"""


def render_stage_gallery_html(samples_data: List[Dict[str, Any]]) -> str:
    """Render complete gallery HTML page with embedded CSS, DOM, and data-bound scripts."""
    json_str = json.dumps(samples_data, ensure_ascii=False)
    js_content = get_gallery_js(json_str)

    return (
        HTML_SHELL_PREFIX
        + GALLERY_CSS.lstrip("\n")
        + "    </style>\n"
        + HTML_BODY_LAYOUT
        + js_content.lstrip("\n")
        + HTML_SHELL_SUFFIX
    )
