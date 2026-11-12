# -*- coding: utf-8 -*-
"""Static JavaScript logic for MarkushReco Stage Gallery."""

GALLERY_JS_TEMPLATE = """
        const ALL_SAMPLES = __ALL_SAMPLES_JSON__;

        let currentStatus = "all";
        let currentDs = "all";
        let currentTriage = "all";
        let currentLayout = "layout-grid3";
        let searchQuery = "";
        let visibleCols = {
            col1_orig: true,
            col2_gt: true,
            col3_final: true,
            col4_stage1_raw: true,
            col5_stage2_universal: true,
            col6_stage3_ocr: true,
        };

        function renderGallery() {
            const container = document.getElementById("gallery-container");
            container.className = currentLayout;

            const filtered = ALL_SAMPLES.filter(s => {
                if (currentStatus === "pass" && (!s.eval || !s.eval.glyph_strict)) return false;
                if (currentStatus === "fail" && (s.eval && s.eval.glyph_strict)) return false;
                if (currentDs !== "all" && s.dataset !== currentDs) return false;
                if (currentTriage !== "all" && s.triage_category !== currentTriage) return false;
                if (searchQuery && !s.name.toLowerCase().includes(searchQuery.toLowerCase())) return false;
                return true;
            });

            const passCount = filtered.filter(s => s.eval && s.eval.glyph_strict).length;
            const failCount = filtered.length - passCount;
            const rawPassCount = filtered.filter(s => (s.ablation && s.ablation.raw) || (s.eval_raw && s.eval_raw.glyph_strict)).length;
            const univPassCount = filtered.filter(s => (s.ablation && s.ablation.universal) || (s.eval_univ && s.eval_univ.glyph_strict)).length;
            const univFixCount = filtered.filter(s => s.triage_category === "Universal Fix").length;
            const ocrFixCount = filtered.filter(s => s.triage_category === "OCR Fix").length;
            const consistentCount = filtered.filter(s => s.triage_category === "Consistent Pass").length;
            const regCount = filtered.filter(s => s.triage_category === "Universal Regression" || s.triage_category === "OCR Regression" || s.triage_category === "Regression").length;

            document.getElementById("stat-total").innerText = ALL_SAMPLES.length;
            document.getElementById("stat-filtered").innerText = filtered.length;
            document.getElementById("stat-acc").innerText = (filtered.length ? ((passCount / filtered.length) * 100).toFixed(1) : 0) + "%";
            document.getElementById("stat-raw-acc").innerText = (filtered.length ? ((rawPassCount / filtered.length) * 100).toFixed(1) : 0) + "%";
            document.getElementById("stat-univ-acc").innerText = (filtered.length ? ((univPassCount / filtered.length) * 100).toFixed(1) : 0) + "%";
            document.getElementById("stat-univ-fix").innerText = univFixCount;
            document.getElementById("stat-ocr-fix").innerText = ocrFixCount;
            document.getElementById("stat-consistent").innerText = consistentCount;
            document.getElementById("stat-reg").innerText = regCount;

            const activeColCount = Object.values(visibleCols).filter(Boolean).length;
            let specialColsClass = "";
            if (activeColCount === 2) {
                specialColsClass = "cols-only-2";
            } else if (activeColCount === 1) {
                specialColsClass = "cols-only-1";
            }

            let html = "";
            filtered.forEach(s => {
                const isPass = s.eval && s.eval.glyph_strict;
                const statusBadge = isPass ? 
                    '<span class="badge badge-pass">Glyph Strict PASS</span>' : 
                    '<span class="badge badge-fail">Glyph Strict FAIL</span>';
                
                const ab = s.ablation || {
                    raw: !!(s.eval_raw && s.eval_raw.glyph_strict),
                    universal: !!(s.eval_univ && s.eval_univ.glyph_strict),
                    final: !!(s.eval && s.eval.glyph_strict)
                };

                let triageBadge = "";
                if (s.triage_category === "Universal Fix") {
                    triageBadge = '<span class="badge badge-univ-fix">通用纠偏 UNIV FIX</span>';
                } else if (s.triage_category === "OCR Fix" || s.triage_category === "Positive Fix") {
                    triageBadge = '<span class="badge badge-ocr-fix">OCR纠偏 OCR FIX</span>';
                } else if (s.triage_category === "Consistent Pass") {
                    triageBadge = '<span class="badge badge-consistent">稳定通过 CONSISTENT</span>';
                } else if (s.triage_category === "Universal Regression") {
                    triageBadge = '<span class="badge badge-univ-reg">通用致错 UNIV REG</span>';
                } else if (s.triage_category === "OCR Regression" || s.triage_category === "Regression") {
                    triageBadge = '<span class="badge badge-ocr-reg">OCR致错 OCR REG</span>';
                } else if (s.triage_category === "Universal Over-prune") {
                    triageBadge = '<span class="badge badge-regression">过度修剪 OVER-PRUNE</span>';
                } else if (s.triage_category === "Variation Mismatch") {
                    triageBadge = '<span class="badge badge-variation">变位失准 VARIATION</span>';
                } else if (s.triage_category === "Attach Mismatch") {
                    triageBadge = '<span class="badge badge-attach">挂点失配 ATTACH</span>';
                } else if (s.triage_category === "Model Inherent") {
                    triageBadge = '<span class="badge badge-inherent">原生缺陷 INHERENT</span>';
                }

                const abLadder = `
                <div class="ablation-ladder" title="纠偏消融阶梯 (Markush常驻): 原生预测 ➔ 通用后处理 ➔ OCR协同最终态">
                    <span class="ab-stage">Raw <span class="ab-pill ${ab.raw ? 'pass' : 'fail'}">${ab.raw ? '✓' : '✗'}</span></span>
                    <span class="ab-arrow">➔</span>
                    <span class="ab-stage">+Univ <span class="ab-pill ${ab.universal ? 'pass' : 'fail'}">${ab.universal ? '✓' : '✗'}</span></span>
                    <span class="ab-arrow">➔</span>
                    <span class="ab-stage">+OCR <span class="ab-pill ${ab.final ? 'pass' : 'fail'}">${ab.final ? '✓' : '✗'}</span></span>
                </div>
                `;

                let auditHtml = "";
                const diffs = s.diffs || {};
                const addAudit = (stepName, list) => {
                    if (list && list.length > 0) {
                        list.forEach(item => {
                            auditHtml += `<li class="audit-item"><span class="audit-step">[${stepName}]</span><span>${item}</span></li>`;
                        });
                    }
                };
                addAudit("1.通用修复", diffs.step1_to_2);
                addAudit("2.OCR协同", diffs.step2_to_3);
                addAudit("3.异变后处理", diffs.step3_to_4);
                if (!auditHtml) auditHtml = '<li class="audit-item" style="color:#64748b">各阶段拓扑无显著原子/化学键增删。</li>';

                html += `
                <div class="sample-card" id="card-${s.index}">
                    <div class="card-header">
                        <div class="sample-title">
                            <span>#${s.index} [${s.dataset}] ${s.name}</span>
                            ${statusBadge}
                            ${triageBadge}
                            ${abLadder}
                        </div>
                    </div>
                    <div class="grid-stage-container ${currentLayout} ${specialColsClass}">
                        <div class="col-box" data-col="col1_orig" style="display:${visibleCols.col1_orig ? 'flex' : 'none'}">
                            <div class="col-header">1. 原图与检测 (Original + OBB)<span class="tag">括号+连接点</span></div>
                            <div class="col-img-wrapper" onclick="zoomImg('${s.images.col1_orig}')">
                                <img src="${s.images.col1_orig}" loading="lazy" alt="Col1 Original">
                            </div>
                        </div>
                        <div class="col-box" data-col="col2_gt" style="display:${visibleCols.col2_gt ? 'flex' : 'none'}">
                            <div class="col-header">2. GT 真值 (Render)<span class="tag">标准美学2D</span></div>
                            <div class="col-img-wrapper" onclick="zoomImg('${s.images.col2_gt}')">
                                <img src="${s.images.col2_gt}" loading="lazy" alt="Col2 GT">
                            </div>
                        </div>
                        <div class="col-box" data-col="col3_final" style="display:${visibleCols.col3_final ? 'flex' : 'none'}">
                            <div class="col-header">3. 最终结果 (Final)<span class="tag">标准美学2D</span></div>
                            <div class="col-img-wrapper" onclick="zoomImg('${s.images.col3_final}')">
                                <img src="${s.images.col3_final}" loading="lazy" alt="Col3 Final">
                            </div>
                        </div>
                        <div class="col-box" data-col="col4_stage1_raw" style="display:${visibleCols.col4_stage1_raw ? 'flex' : 'none'}">
                            <div class="col-header">4. 原生预测 (Stage 1)<span class="tag">模式1叠加图</span></div>
                            <div class="col-img-wrapper" onclick="zoomImg('${s.images.col4_stage1_raw}')">
                                <img src="${s.images.col4_stage1_raw}" loading="lazy" alt="Col4 Stage 1">
                            </div>
                        </div>
                        <div class="col-box" data-col="col5_stage2_universal" style="display:${visibleCols.col5_stage2_universal ? 'flex' : 'none'}">
                            <div class="col-header">5. 通用后处理 (Stage 2)<span class="tag">真实坐标保留</span></div>
                            <div class="col-img-wrapper" onclick="zoomImg('${s.images.col5_stage2_universal}')">
                                <img src="${s.images.col5_stage2_universal}" loading="lazy" alt="Col5 Stage 2">
                            </div>
                        </div>
                        <div class="col-box" data-col="col6_stage3_ocr" style="display:${visibleCols.col6_stage3_ocr ? 'flex' : 'none'}">
                            <div class="col-header">6. OCR协同 (Stage 3)<span class="tag">真实坐标保留</span></div>
                            <div class="col-img-wrapper" onclick="zoomImg('${s.images.col6_stage3_ocr}')">
                                <img src="${s.images.col6_stage3_ocr}" loading="lazy" alt="Col6 Stage 3">
                            </div>
                        </div>
                    </div>
                    <div class="card-details">
                        <div class="audit-log">
                            <h4>阶段流转审计日志 (Audit Log):</h4>
                            <ul class="audit-list">
                                ${auditHtml}
                            </ul>
                            <div class="ablation-box">
                                <div style="font-weight:bold;color:var(--primary);margin-bottom:2px">🔬 纠偏消融实验矩阵:</div>
                                <div class="ab-row"><span>1. 原生预测 (Raw+Markush):</span><b class="${ab.raw ? 'pass' : 'fail'}">${ab.raw ? 'PASS' : 'FAIL'}</b></div>
                                <div class="ab-row"><span>2. 通用修复 (+Univ+Markush):</span><b class="${ab.universal ? 'pass' : 'fail'}">${ab.universal ? 'PASS' : 'FAIL'}</b></div>
                                <div class="ab-row"><span>3. OCR协同 (+OCR+Markush):</span><b class="${ab.final ? 'pass' : 'fail'}">${ab.final ? 'PASS' : 'FAIL'}</b></div>
                            </div>
                        </div>
                        <div class="triage-box">
                            <h4>智能根因分析:</h4>
                            <div class="triage-desc">${s.triage_desc}</div>
                        </div>
                        <div class="cx-box">
                            <div><b>GT CX:</b> ${s.gt_cx}</div>
                            <div><b>Final CX:</b> ${s.final_cx}</div>
                        </div>
                    </div>
                </div>
                `;
            });

            container.innerHTML = html || '<div style="text-align:center;padding:40px;color:#94a3b8">没有匹配的样本</div>';
        }

        function zoomImg(src) {
            const modal = document.getElementById("modal");
            const modalImg = document.getElementById("modal-img");
            modalImg.src = src;
            modal.classList.add("active");
        }

        function closeModal() {
            document.getElementById("modal").classList.remove("active");
        }

        document.querySelectorAll(".chip[data-type]").forEach(chip => {
            chip.addEventListener("click", () => {
                const type = chip.dataset.type;
                const val = chip.dataset.val;

                if (type === "layout") {
                    document.querySelectorAll('.chip[data-type="layout"]').forEach(c => c.classList.remove("active"));
                    chip.classList.add("active");
                    currentLayout = val;
                    renderGallery();
                    return;
                }

                if (type === "preset") {
                    if (val === "all") {
                        Object.keys(visibleCols).forEach(k => visibleCols[k] = true);
                    } else if (val === "final_vs_gt") {
                        visibleCols.col1_orig = false;
                        visibleCols.col2_gt = true;
                        visibleCols.col3_final = true;
                        visibleCols.col4_stage1_raw = false;
                        visibleCols.col5_stage2_universal = false;
                        visibleCols.col6_stage3_ocr = false;
                    } else if (val === "trio_comparison") {
                        visibleCols.col1_orig = true;
                        visibleCols.col2_gt = true;
                        visibleCols.col3_final = true;
                        visibleCols.col4_stage1_raw = false;
                        visibleCols.col5_stage2_universal = false;
                        visibleCols.col6_stage3_ocr = false;
                    } else if (val === "flow") {
                        visibleCols.col1_orig = false;
                        visibleCols.col2_gt = false;
                        visibleCols.col3_final = true;
                        visibleCols.col4_stage1_raw = true;
                        visibleCols.col5_stage2_universal = true;
                        visibleCols.col6_stage3_ocr = true;
                    } else if (val === "universal_diff") {
                        visibleCols.col1_orig = false;
                        visibleCols.col2_gt = false;
                        visibleCols.col3_final = false;
                        visibleCols.col4_stage1_raw = true;
                        visibleCols.col5_stage2_universal = true;
                        visibleCols.col6_stage3_ocr = false;
                    }
                    document.querySelectorAll(".col-toggle-chip").forEach(ch => {
                        ch.classList.toggle("active", visibleCols[ch.dataset.col]);
                    });
                    renderGallery();
                    return;
                }

                document.querySelectorAll(`.chip[data-type="${type}"]`).forEach(c => c.classList.remove("active"));
                chip.classList.add("active");
                if (type === "status") currentStatus = val;
                if (type === "ds") currentDs = val;
                if (type === "triage") currentTriage = val;
                renderGallery();
            });
        });

        document.querySelectorAll(".col-toggle-chip").forEach(chip => {
            chip.addEventListener("click", () => {
                const colKey = chip.dataset.col;
                visibleCols[colKey] = !visibleCols[colKey];
                chip.classList.toggle("active", visibleCols[colKey]);
                renderGallery();
            });
        });

        document.getElementById("search-input").addEventListener("input", (e) => {
            searchQuery = e.target.value.trim();
            renderGallery();
        });

        window.onload = () => {
            renderGallery();
        };
"""


def get_gallery_js(json_str: str) -> str:
    """Return the full gallery JavaScript with injected samples data."""
    return GALLERY_JS_TEMPLATE.replace("__ALL_SAMPLES_JSON__", json_str)
