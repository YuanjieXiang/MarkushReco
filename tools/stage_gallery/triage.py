# -*- coding: utf-8 -*-
"""Markush 画廊评测差异审计与智能分流归类模块 (tools/stage_gallery_triage.py).

负责：
1. Compute atom and bond topological diffs across stages (compute_stage_diffs)
2. Perform automated root cause triage based on stage metrics (classify_triage)
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple


def compute_stage_diffs(
    s1: Dict[str, Any],
    s2: Dict[str, Any],
    s3: Dict[str, Any],
    s4: Dict[str, Any],
    pos_vars: List[Any],
    rep_units: List[Any],
    attach_dets: List[Any],
    ablation: Optional[Dict[str, bool]] = None,
) -> Dict[str, List[str]]:
    """Compute topological atom/bond diff logs and record ablation paths."""
    diffs = {"step1_to_2": [], "step2_to_3": [], "step3_to_4": []}

    if ablation:
        diffs["ablation"] = [
            f"1. 原生基线 (Raw+Markush): {'PASS' if ablation.get('raw') else 'FAIL'}",
            f"2. 通用修复 (+Univ+Markush): {'PASS' if ablation.get('universal') else 'FAIL'}",
            f"3. OCR协同 (+OCR+Markush): {'PASS' if ablation.get('final') else 'FAIL'}",
        ]

    a1_len, a2_len = len(s1.get("atoms", [])), len(s2.get("atoms", []))
    b1_len, b2_len = len(s1.get("bonds", [])), len(s2.get("bonds", []))
    if a1_len != a2_len:
        diffs["step1_to_2"].append(f"原子数: {a1_len} -> {a2_len} (过滤噪声/去重)")
    if b1_len != b2_len:
        diffs["step1_to_2"].append(f"化学键数: {b1_len} -> {b2_len}")

    for i in range(min(a1_len, a2_len)):
        sym1 = s1["atoms"][i].get("atom_symbol", "")
        sym2 = s2["atoms"][i].get("atom_symbol", "")
        if sym1 != sym2:
            diffs["step1_to_2"].append(f"原子 #{i}: '{sym1}' -> '{sym2}' (氢归一化/元素剪枝)")

    a3_len = len(s3.get("atoms", []))
    if attach_dets:
        diffs["step2_to_3"].append(f"检测到 {len(attach_dets)} 个 Attach 连接点")
    for i in range(min(a2_len, a3_len)):
        sym2 = s2["atoms"][i].get("atom_symbol", "")
        sym3 = s3["atoms"][i].get("atom_symbol", "")
        lbl3 = s3["atoms"][i].get("label")
        if sym2 != sym3 or lbl3:
            lbl_str = f" [label: {lbl3}]" if lbl3 else ""
            diffs["step2_to_3"].append(f"原子 #{i}: '{sym2}' -> '{sym3}'{lbl_str} (OCR竞争/挂点规范)")

    if pos_vars:
        diffs["step3_to_4"].append(f"构建 {len(pos_vars)} 个变位异构体 (生成 m: 环位段)")
    if rep_units:
        diffs["step3_to_4"].append(f"恢复 {len(rep_units)} 个重复单元 (生成 Sg: 括号段)")
    a4_len = len(s4.get("atoms", []))
    if a3_len != a4_len:
        diffs["step3_to_4"].append(f"占位碳剪枝: {a3_len} -> {a4_len} 原子")

    return diffs


def classify_triage(
    eval_raw: Dict[str, Any],
    eval_univ: Optional[Dict[str, Any]],
    eval_final: Dict[str, Any],
    s1: Dict[str, Any],
    s2: Dict[str, Any],
    s3: Dict[str, Any],
    s4: Dict[str, Any],
    pos_vars: List[Any],
    attach_dets: List[Any],
) -> Tuple[str, str]:
    """智能归类后处理损益与错误根因 (基于纠偏消融: Raw+Markush -> Univ+Markush -> Full/OCR+Markush)。"""
    pass_raw = bool(eval_raw.get("glyph_strict", False))
    pass_final = bool(eval_final.get("glyph_strict", False))
    pass_univ = bool(eval_univ.get("glyph_strict", False)) if eval_univ is not None else pass_raw

    # 1. 后处理纠偏成功 (Positive Fixes)
    if not pass_raw and pass_final:
        if pass_univ:
            return "Universal Fix", "通用纠偏成功: 原生预测缺陷被通用后处理(显式氢归一/噪声滤除/手性修正)成功修复转正。"
        return "OCR Fix", "OCR协同纠偏成功: 原生或通用修复无法解析的文本基团被OCR竞争替换或挂点规范化成功纠偏转正。"

    # 2. 稳定通过 (Consistent Pass)
    if pass_raw and pass_final:
        if not pass_univ:
            return "Consistent Pass", "稳定通过: 原生识别正确，通用后处理偶有误扰但被OCR协同挽回并最终通过。"
        return "Consistent Pass", "稳定通过: 模型原生识别正确，各阶段纠偏后处理保持拓扑保真。"

    # 3. 后处理致错 (Regressions)
    if pass_raw and not pass_final:
        if not pass_univ:
            return "Universal Regression", "通用修复致错: 原生识别完全正确，但在通用后处理阶段(显式氢/噪声过滤/重元素修剪)被破坏。"
        return "OCR Regression", "OCR协同致错: 通用修复后仍正确，但在OCR协同阶段被误替换字符或挂点误吸附破坏。"

    # 4. 未能通过 (Failures)
    a1_len, a2_len = len(s1.get("atoms", [])), len(s2.get("atoms", []))
    if a1_len > a2_len and a2_len < 6:
        return "Universal Over-prune", f"通用过度修剪: 原生 {a1_len} 原子被滤除至 {a2_len} 原子 (误判为孤立噪声)。"
    if pos_vars:
        return "Variation Mismatch", f"变位拓扑失准: 检测到 {len(pos_vars)} 处变位，但母核环位候选原子未对准真值。"
    if attach_dets and not pos_vars:
        return "Attach Mismatch", f"挂点失配: 检测到 {len(attach_dets)} 处 Attach，但未成功吸附到对应末端原子。"
    return "Model Inherent", "原生模型缺陷: 模型原生预测的骨架拓扑、杂原子或手性在 Stage 1 即已不符真值，纠偏后处理无法挽回。"
