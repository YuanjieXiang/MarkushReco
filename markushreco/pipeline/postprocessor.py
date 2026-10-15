"""Markush 拓扑后处理装配模块 (Post-processor).

负责将模型原生输出 (mol_pred, bracket boxes, text det) 装配融合为标准分子表示:
- OCSR 误识别修复 (如 C-/N+ 电荷互换)
- 括号下标几何修剪与 OCR 注入
- 连接点 (Attachment Point) 与末端碳原子匹配
- 位置可变片段 (Position Variation) 提取与占位符剪枝
- 重复单元 (Frequency / Repeat Unit) 提取
- 噪声小碳链过滤
- 取代基文本识别与竞争性修补
- 转换为 CXSMILES 规范表达
"""

from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import numpy as np

from markushreco.pipeline.schemas import (
    AtomDict,
    BondDict,
    MolPredDict,
    RepeatUnitDict,
    PositionVariationDict,
    AttachmentPointDict,
    SubstituentDebugDict,
)
from markushreco.chemistry.variations import position_variation, frequency_variation
from markushreco.chemistry.variations.substituent_variation import apply_substituent_variations
from markushreco.chemistry.variations.fragment_filter import filter_noise_fragments as _filter_noise_fragments
from markushreco.chemistry.serialization.convert2cxsmiles import convert_to_cxsmiles

# 连接点 -> 末端 C 原子的匹配距离阈值。
# 用「连接点多边形长边 × 倍率」自适应：符号本身越大，候选 C 也越远。
# 同时设置一个像素绝对下限，避免极小图像把阈值压到只剩几像素。
_AP_MATCH_POLY_RATIO = 1.2
_AP_MATCH_MIN_PIXELS = 20.0

from markushreco.core.constants import SAME_GLYPH_UPPER_TRANS as _SUB_GLYPH_UPPER_MAP


from markushreco.vision.adapters.molscribe import (
    fix_molscribe_nc_misrecognition,
    _fix_ocsr_nc_misrecognition,
)
from markushreco.pipeline.subscript_ocr import (
    _normalize_subscript_case,
    _normalize_box,
    _trim_subscript_by_position,
    _run_early_subscript_ocr,
    _process_subscript_ocr,
    _extract_atom_text_anchors,
)


def _match_attach_polygons_to_terminal_carbons(
    polygons: Sequence[Any],
    mol_pred: MolPredDict,
    image_shape: Tuple[int, int],
) -> List[AttachmentPointDict]:

    """根据连接点多边形找到最近的末端碳原子，返回 [{atom_idx, label}] 列表。

    匹配策略：
      - 多边形重心作为查询点 (像素坐标)。
      - 候选原子：未被消费的、且在 mol_pred['atoms'] 里 atom_symbol 是 C/c 的原子。
      - 度数限制：尽量选 degree==1 的端点；若没有端点命中，再放宽到度数最小的候选。
      - 距离限制：< min(H, W) * _AP_MATCH_RATIO，超出阈值则不匹配（多边形是错检）。
      - 同一个原子不会被两个连接点匹配两次。
    """
    if not polygons:
        return []

    atoms = mol_pred.get('atoms', [])
    bonds = mol_pred.get('bonds', [])
    if not atoms:
        return []

    h, w = image_shape[:2]

    # 计算原子度数（用于挑端点）
    degrees = [0] * len(atoms)
    for b in bonds:
        u, v = b.get('endpoint_atoms', (b.get('source'), b.get('target')))
        try:
            u, v = int(u), int(v)
        except (TypeError, ValueError):
            continue
        if 0 <= u < len(atoms):
            degrees[u] += 1
        if 0 <= v < len(atoms):
            degrees[v] += 1

    # 原子像素坐标
    atom_xy = []
    for a in atoms:
        ax = float(a.get('x', 0.0)) * w
        ay = float(a.get('y', 0.0)) * h
        atom_xy.append((ax, ay))

    used = set()
    results = []

    for poly in polygons:
        pts = np.asarray(poly, dtype=np.float32)
        if pts.size == 0:
            continue
        cx, cy = float(pts[:, 0].mean()), float(pts[:, 1].mean())

        # 多边形长边 × 倍率，至少 _AP_MATCH_MIN_PIXELS：连接点符号越大，半径越大。
        edge_lens = np.linalg.norm(np.diff(np.vstack([pts, pts[:1]]), axis=0), axis=1)
        poly_long = float(edge_lens.max()) if edge_lens.size else 0.0
        threshold = max(poly_long * _AP_MATCH_POLY_RATIO, _AP_MATCH_MIN_PIXELS)

        # 优先度 1：如果多边形范围内已有 dummy atom * (或已标记的连接点/AP)，直接复用，严禁重复替换邻近碳原子！
        best_star_idx = -1
        best_star_dist = float('inf')
        for idx, a in enumerate(atoms):
            if idx in used:
                continue
            symbol = str(a.get('atom_symbol', a.get('symbol', ''))).strip('[]').strip()
            is_dummy = (
                symbol in ('*', '_AP')
                or a.get('attachment_point') is True
                or a.get('label') == '_AP'
            )
            if not is_dummy:
                continue
            ax, ay = atom_xy[idx]
            dist = ((ax - cx) ** 2 + (ay - cy) ** 2) ** 0.5
            if dist <= threshold and dist < best_star_dist:
                best_star_dist = dist
                best_star_idx = idx

        if best_star_idx != -1:
            used.add(best_star_idx)
            results.append({"atom_idx": best_star_idx, "label": "_AP"})
            continue

        # 优先度 2：若无现成 dummy atom，再寻找距离最近的末端碳原子进行替换
        best_idx = -1
        best_dist = float('inf')
        best_deg = float('inf')
        for idx, a in enumerate(atoms):
            if idx in used:
                continue
            symbol = str(a.get('atom_symbol', a.get('symbol', ''))).strip('[]').strip()
            if symbol not in ('C', 'c'):
                continue
            ax, ay = atom_xy[idx]
            dist = ((ax - cx) ** 2 + (ay - cy) ** 2) ** 0.5
            if dist > threshold:
                continue
            # 优先度数小的（端点优先），同等度数再比距离
            deg = degrees[idx]
            if deg < best_deg or (deg == best_deg and dist < best_dist):
                best_deg = deg
                best_dist = dist
                best_idx = idx

        if best_idx == -1:
            continue
        used.add(best_idx)
        results.append({"atom_idx": best_idx, "label": "_AP"})

    return results


def finalize_mol_pred_to_cxsmiles(
    orig_img: np.ndarray,
    mol_pred: MolPredDict,
    pair_info: Dict[str, Any],
    attach_polys: Sequence[Any],
    early_ocr_map: Optional[Dict[str, str]],
    text_recognizer: Any,
    unified_detector: Any,
    expand_superatoms: bool,
    filter_noise_fragments: bool = True,
    image_name: str = "",
    ocr_repair_mode: str = "competitive",
    b_as_element: bool = True,
    precomputed_subst_ocr: Optional[List[Dict[str, Any]]] = None,
    text_det_result: Optional[Any] = None,
    prune_placeholders: bool = False,
) -> Tuple[
    str,
    MolPredDict,
    Optional[List[RepeatUnitDict]],
    Optional[List[PositionVariationDict]],
    Dict[str, Any],
    List[AttachmentPointDict],
]:
    """从单个 mol_pred 走完拓扑后处理并转成 CXSMILES。

    :return: (cxsmi, mol_pred, repeat_units, pos_variations, subst_debug, attachment_points)
    """
    # 0. 修复 OCSR 将 NC 误识别为 N+C- 的问题
    mol_pred = _fix_ocsr_nc_misrecognition(mol_pred)

    # 1. 提取位置可变片段
    pos_variations = position_variation.extract_position_variations(orig_img, mol_pred)

    # 1.5 过滤噪声片段: 非主结构、非可变取代基、严格小纯碳链的连通分量
    if filter_noise_fragments:
        mol_pred, pos_variations, filter_debug = _filter_noise_fragments(mol_pred, pos_variations)
        if filter_debug:
            print(f"[INFO] 图像 {image_name} 噪声片段过滤: 移除 "
                  f"{filter_debug['removed_atom_count']} 原子 / "
                  f"{filter_debug['removed_component_count']} 片段 "
                  f"{filter_debug['removed_symbols']}")

    # 2. 提取重复单元
    repeat_units = frequency_variation.extract_repeat_units(
        orig_img, mol_pred, pair_info, position_variations=pos_variations
    )

    # 3. 处理括号下标 (复用早期 OCR 结果，避免重复推理)
    repeat_units = _process_subscript_ocr(
        orig_img, pair_info, repeat_units, text_recognizer,
        early_ocr_map=early_ocr_map,
    )

    # 4. 取代基变化: 用文本检测 + 识别两阶段流水线修正 R 基团
    if ocr_repair_mode == "off":
        subst_debug = {
            "text_only_image": orig_img,
            "ocr_boxes": [],
            "replaced_atom_indices": [],
            "repair_mode": "off",
        }
    else:
        mol_pred, subst_debug = apply_substituent_variations(
            orig_img, mol_pred, unified_detector, text_recognizer,
            return_debug=True,
            repeat_units=repeat_units,
            position_variations=pos_variations,
            repair_mode=ocr_repair_mode,
            raw_ocr_boxes=precomputed_subst_ocr,
            text_det_result=text_det_result,
        )

    # 5. 最终组装转换
    attachment_points = _match_attach_polygons_to_terminal_carbons(
        polygons=attach_polys,
        mol_pred=mol_pred,
        image_shape=orig_img.shape[:2],
    )
    # 同步更新 mol_pred 中的原子符号为 *，使可视化也能看到替换效果
    # 跳过已被 OCR 覆写的原子，避免把 OCR 修正的 R3/R4 等改回 *
    for ap in attachment_points:
        idx = ap.get("atom_idx")
        if idx is not None and idx < len(mol_pred.get("atoms", [])):
            if mol_pred["atoms"][idx].get("ocr_overridden"):
                continue
            mol_pred["atoms"][idx]["atom_symbol"] = "*"
            mol_pred["atoms"][idx]["attachment_point"] = True

    # 5.5 环内占位碳原子剪除门禁 (严谨化学物理/RDKit解析模式开启，公开基准评测模式关闭)
    if prune_placeholders and pos_variations:
        mol_pred["atoms"], mol_pred["bonds"], pos_variations, _, repeat_units = (
            position_variation.prune_position_variation_placeholders(
                mol_pred.get("atoms", []),
                mol_pred.get("bonds", []),
                pos_variations,
                repeat_units=repeat_units,
                attachment_points=attachment_points,
            )
        )

    cxsmi = convert_to_cxsmiles(
        mol_pred, repeat_units, pos_variations,
        attachment_points=attachment_points,
        expand_superatoms=expand_superatoms,
        b_as_element=b_as_element,
    )
    return cxsmi, mol_pred, repeat_units, pos_variations, subst_debug, attachment_points


# 向后兼容别名
_finalize_mol_pred_to_cxsmiles = finalize_mol_pred_to_cxsmiles
