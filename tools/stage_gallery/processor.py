# -*- coding: utf-8 -*-
"""Markush 画廊单样本四阶段全流程切片处理器 (tools/stage_gallery_processor.py).

Responsibilities:
1. Local benchmark image path discovery (find_sample_image_path)
2. Four-stage execution, 6-column composite slice generation (Col 1-6), and evaluation
3. Integration of Col 1 (OBB highlight) and Col 4 (Stage 1 raw prediction overlay)
"""

from __future__ import annotations

import copy
import json
import pickle
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from markushreco.api.lifecycle import smart_clean_gpu_memory
from markushreco.chemistry.serialization.convert2cxsmiles import convert_to_cxsmiles
from markushreco.chemistry.variations.bracket_matching import pair_brackets
from markushreco.chemistry.variations.substituent_variation import apply_substituent_variations
from markushreco.chemistry.visualization import render_markush_structure
from markushreco.core.utils.visualize import visualize_mol_graph
from markushreco.pipeline.postprocessor import (
    _match_attach_polygons_to_terminal_carbons,
    apply_position_variations_stage,
    apply_repeat_units_stage,
    normalize_atom_labels_and_attachments,
)
from markushreco.chemistry.variations.fragment_filter import filter_noise_fragments as _filter_noise_fragments
from markushreco.pipeline.universal_repair import apply_universal_repairs
from tools.stage_gallery.triage import classify_triage, compute_stage_diffs


def find_sample_image_path(dataset: str, name: str, workspace: Path) -> Optional[Path]:
    """根据数据集与文件名查找图像物理路径。"""
    candidates = [
        workspace / "data" / "benchmark" / dataset / name,
        workspace / "data" / "benchmark" / dataset / "images" / name,
        workspace / "data" / "benchmark" / "ip5" / name,
        workspace / "data" / "benchmark" / "uspto_markush" / name,
        workspace / "data" / "benchmark" / "journal" / name,
        workspace / "data" / "benchmark" / "chem_draw" / name,
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


_DATASET_STRUCTURES_CACHE: Dict[str, Dict[str, Any]] = {}


def _get_dataset_native_structure(workspace: Path, dataset: str, name: str) -> Optional[Dict[str, Any]]:
    """获取缓存的基准原生分子图结构字典（含 2D 坐标），若无则返回 None。"""
    if not dataset:
        return None
    if dataset not in _DATASET_STRUCTURES_CACHE:
        struct_p = workspace / "data" / "benchmark" / dataset / "mol_structures.json"
        if struct_p.exists():
            try:
                with open(struct_p, "r", encoding="utf-8") as f:
                    _DATASET_STRUCTURES_CACHE[dataset] = json.load(f)
            except Exception:
                _DATASET_STRUCTURES_CACHE[dataset] = {}
        else:
            _DATASET_STRUCTURES_CACHE[dataset] = {}
    return _DATASET_STRUCTURES_CACHE.get(dataset, {}).get(name)


def scale_image_and_obb(
    image: np.ndarray,
    target_dim: int = 650,
    bracket_res: Any = None,
    attach_dets: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[np.ndarray, Any, List[Dict[str, Any]]]:
    """统一等比缩放图像与 OBB 检测框至标准基准维度 (默认 650px)，彻底消除跨分辨率线条粗细不一致。"""
    h, w = image.shape[:2]
    max_d = max(h, w)
    if max_d <= 0 or max_d == target_dim:
        return image, bracket_res, attach_dets or []

    scale = target_dim / float(max_d)
    vis_w = max(1, int(round(w * scale)))
    vis_h = max(1, int(round(h * scale)))
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LANCZOS4
    scaled_img = cv2.resize(image, (vis_w, vis_h), interpolation=interp)

    sx = vis_w / float(w)
    sy = vis_h / float(h)

    scaled_bracket = None
    if bracket_res is not None:
        scaled_bracket = copy.deepcopy(bracket_res)
        if hasattr(scaled_bracket, "obb") and scaled_bracket.obb is not None:
            scaled_bracket.obb.xyxyxyxy = bracket_res.obb.xyxyxyxy.clone()
            scaled_bracket.obb.xyxyxyxy[..., 0] *= sx
            scaled_bracket.obb.xyxyxyxy[..., 1] *= sy

    scaled_attach = []
    for det in (attach_dets or []):
        d_copy = dict(det)
        poly = det.get("polygon")
        if poly:
            d_copy["polygon"] = [[float(pt[0]) * sx, float(pt[1]) * sy] for pt in poly]
        scaled_attach.append(d_copy)

    return scaled_img, scaled_bracket, scaled_attach


def get_or_predict_raw_models(
    orig_img: np.ndarray,
    stem: str,
    mol_model: Any,
    obb_model: Any,
    raw_cache_dir: Path,
    force_model: bool = False,
) -> Tuple[Any, List[Dict[str, Any]], Dict[str, Any], Any]:
    """获取昂贵的深度学习模型前向预测 (MolScribe + YOLO-OBB)，优先命中磁盘缓存。"""
    raw_cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = raw_cache_dir / f"{stem}.pkl"
    if not force_model and cache_path.exists():
        try:
            with open(cache_path, "rb") as f:
                data = pickle.load(f)
            b_res = data["bracket_res"]
            if b_res is not None and hasattr(b_res, "cpu"):
                b_res = b_res.cpu()
            return b_res, data["attach_dets"], data["raw_pred"], data["pair_info"]
        except Exception:
            pass

    bracket_results = obb_model.predict_brackets([orig_img])
    bracket_res = bracket_results[0] if bracket_results else None
    if bracket_res is not None and hasattr(bracket_res, "cpu"):
        bracket_res = bracket_res.cpu()
    attach_results, _ = obb_model.predict_attach([orig_img])
    attach_dets = attach_results[0] if attach_results else []
    pair_info, _ = pair_brackets(bracket_res) if bracket_res else ({}, None)
    raw_pred = mol_model.predict([orig_img])[0]
    smart_clean_gpu_memory(min_free_gb=3.5)

    try:
        with open(cache_path, "wb") as f:
            pickle.dump({
                "bracket_res": bracket_res,
                "attach_dets": attach_dets,
                "raw_pred": raw_pred,
                "pair_info": pair_info,
            }, f)
    except Exception:
        pass

    return bracket_res, attach_dets, raw_pred, pair_info


def _build_markush_ablation_cxsmiles(
    orig_img: np.ndarray,
    base_mol: Dict[str, Any],
    pair_info: Dict[str, Any],
    ocr_model: Any,
    valid_aps: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """构建保持 Markush 结构后处理 (变位与重复异构) 的消融 CXSMILES."""
    m = copy.deepcopy(base_mol)
    m, pos_vars, _, valid_aps = apply_position_variations_stage(
        orig_img, m, prune_placeholders=False, repeat_units=None, attachment_points=valid_aps
    )
    m, pos_vars, _ = _filter_noise_fragments(m, pos_vars)
    m, rep_units = apply_repeat_units_stage(
        orig_img, m, pair_info=pair_info or {}, text_recognizer=ocr_model, position_variations=pos_vars
    )
    m["position_variations"] = pos_vars
    m["repeat_units"] = rep_units
    return convert_to_cxsmiles(
        m,
        position_variations=pos_vars,
        repeat_units=rep_units,
        attachment_points=valid_aps,
        expand_superatoms=False,
        prune_placeholders=False,
        connect_position_variations=False,
        include_occupied_ring_atoms=True,
    )


def process_single_gallery_sample(
    sample_meta: Dict[str, Any],
    models: Tuple[Any, Any, Any, Any],
    gallery_img_dir: Path,
    local_img_dir: Path,
    workspace: Path,
    force: bool = False,
    force_model: bool = False,
    cached_record: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """处理单个样本：模型预测命中磁盘缓存，4 阶段后处理、评测与归因永远动态计算。"""
    mol_model, obb_model, ocr_model, evaluator = models

    name = sample_meta.get("name", "")
    ds = sample_meta.get("dataset", "")
    idx = sample_meta.get("index", 1)
    gt_cx = str(sample_meta.get("gt_cx") or sample_meta.get("gt_cxsmiles") or sample_meta.get("gt") or "").strip()

    img_path = find_sample_image_path(ds, name, workspace)
    if not img_path:
        return None

    stem = Path(name).stem
    col1_rel = f"images/{stem}_col1_orig.png"
    col2_rel = f"images/{stem}_col2_gt.png"
    col3_rel = f"images/{stem}_col3_final.png"
    col4_rel = f"images/{stem}_col4_stage1_raw.png"
    col5_rel = f"images/{stem}_col5_stage2_universal.png"
    col6_rel = f"images/{stem}_col6_stage3_ocr.png"

    orig_img = cv2.imread(str(img_path))
    if orig_img is None:
        return None

    # 1. 深度学习模型前向预测 (仅缓存纯模型输出，避免重复耗时)
    raw_cache_dir = workspace / "experiments" / "pred_cache" / "raw_models"
    bracket_res, attach_dets, raw_pred, pair_info = get_or_predict_raw_models(
        orig_img=orig_img,
        stem=stem,
        mol_model=mol_model,
        obb_model=obb_model,
        raw_cache_dir=raw_cache_dir,
        force_model=force_model,
    )

    # 1.1 大小自适应：先统一等比缩放至 650px 标准基准
    vis_img, vis_bracket, vis_attach = scale_image_and_obb(
        orig_img, target_dim=650, bracket_res=bracket_res, attach_dets=attach_dets
    )

    # Col 1: 绘制原图与检测框
    col1_p = gallery_img_dir / f"{stem}_col1_orig.png"
    if force or not col1_p.exists():
        col1_canvas = vis_img.copy()
        if vis_bracket is not None:
            col1_canvas = obb_model.visualize_brackets(col1_canvas, vis_bracket, pair_info=pair_info, draw_label=False, alpha=0.22)
        if vis_attach:
            col1_canvas = obb_model.visualize_attach(col1_canvas, vis_attach, alpha=0.28)
        for d in [gallery_img_dir, local_img_dir]:
            cv2.imwrite(str(d / f"{stem}_col1_orig.png"), col1_canvas)

    # Col 2: 渲染 GT 真值 (优先复用带物理坐标的原生图结构，更方便与底图精准对比)
    col2_p = gallery_img_dir / f"{stem}_col2_gt.png"
    if force or not col2_p.exists():
        native_gt = _get_dataset_native_structure(workspace, sample_meta.get("dataset", ""), name)
        gt_render_input = native_gt if native_gt else gt_cx
        render_mode = "real_coords" if native_gt else "standard_2d"
        for d in [gallery_img_dir, local_img_dir]:
            try:
                render_markush_structure(
                    gt_render_input,
                    mode=render_mode,
                    is_gt=True,
                    show_atom_indices=False,
                    size=(650, 650),
                    save_path=d / f"{stem}_col2_gt.png",
                )
            except Exception:
                try:
                    render_markush_structure(
                        gt_cx,
                        mode="standard_2d",
                        is_gt=True,
                        show_atom_indices=False,
                        size=(650, 650),
                        save_path=d / f"{stem}_col2_gt.png",
                    )
                except Exception as e_draw:
                    print(f"Warning: failed to render GT for {stem}: {e_draw}")

    # Stage 1: 原生预测
    s1 = copy.deepcopy(raw_pred)
    s1 = mol_model.align_stereo_bonds_and_smiles(s1)
    col4_p = gallery_img_dir / f"{stem}_col4_stage1_raw.png"
    if force or not col4_p.exists():
        col4_overlay = visualize_mol_graph(vis_img, s1, alpha=0.70)
        for d in [gallery_img_dir, local_img_dir]:
            cv2.imwrite(str(d / f"{stem}_col4_stage1_raw.png"), col4_overlay)

    # Stage 2: 通用修复
    s2 = copy.deepcopy(s1)
    s2, _ = apply_universal_repairs(
        s2,
        image_shape=orig_img.shape[:2],
        dedup_coincident_atoms_flag=True,
        filter_noise_fragments_flag=False,
        normalize_explicit_hydrogen_flag=True,
        normalize_chiral=False,
        prune_heavy_elements_flag=True,
    )
    col5_p = gallery_img_dir / f"{stem}_col5_stage2_universal.png"
    if force or not col5_p.exists():
        for d in [gallery_img_dir, local_img_dir]:
            try:
                render_markush_structure(
                    s2,
                    mode="real_coords",
                    size=(650, 650),
                    show_atom_indices=False,
                    save_path=d / f"{stem}_col5_stage2_universal.png",
                )
            except Exception as e_draw:
                print(f"Warning: failed to render stage 2 for {stem}: {e_draw}")

    # Stage 3: OCR协同与挂点规范化
    s3 = copy.deepcopy(s2)
    s3, _ = apply_substituent_variations(
        orig_img, s3, obb_model, ocr_model,
        return_debug=True,
        repair_mode="competitive",
    )
    matched_aps = _match_attach_polygons_to_terminal_carbons(
        polygons=attach_dets or [],
        mol_pred=s3,
        image_shape=orig_img.shape[:2],
    )
    s3, valid_aps = normalize_atom_labels_and_attachments(s3, matched_aps)
    col6_p = gallery_img_dir / f"{stem}_col6_stage3_ocr.png"
    if force or not col6_p.exists():
        for d in [gallery_img_dir, local_img_dir]:
            try:
                render_markush_structure(
                    s3,
                    mode="real_coords",
                    size=(650, 650),
                    show_atom_indices=False,
                    save_path=d / f"{stem}_col6_stage3_ocr.png",
                )
            except Exception as e_draw:
                print(f"Warning: failed to render stage 3 for {stem}: {e_draw}")

    # Stage 4: 异变终态后处理与 CXSMILES 导出
    s4 = copy.deepcopy(s3)
    s4, pos_vars, _, valid_aps = apply_position_variations_stage(
        orig_img, s4, prune_placeholders=False, repeat_units=None, attachment_points=valid_aps
    )
    s4, pos_vars, _ = _filter_noise_fragments(s4, pos_vars)
    s4, rep_units = apply_repeat_units_stage(
        orig_img, s4, pair_info=pair_info or {}, text_recognizer=ocr_model, position_variations=pos_vars
    )
    s4["position_variations"] = pos_vars
    s4["repeat_units"] = rep_units

    final_cx = convert_to_cxsmiles(
        s4,
        position_variations=pos_vars,
        repeat_units=rep_units,
        attachment_points=valid_aps,
        expand_superatoms=False,
        prune_placeholders=False,
        connect_position_variations=False,
        include_occupied_ring_atoms=True,
    )

    # Col 3: 最终结果 (Final) -> 标准美学 2D 布局 (优先复用已有图片)
    col3_p = gallery_img_dir / f"{stem}_col3_final.png"
    if force or not col3_p.exists():
        for d in [gallery_img_dir, local_img_dir]:
            try:
                render_markush_structure(
                    final_cx,
                    mode="standard_2d",
                    size=(650, 650),
                    show_atom_indices=False,
                    save_path=d / f"{stem}_col3_final.png",
                )
            except Exception as e_draw:
                print(f"Warning: failed to render final stage for {stem}: {e_draw}")
    smart_clean_gpu_memory(min_free_gb=3.5)

    # 评测与消融实验 (Markush 结构后处理常态保留，只消融纠偏修复)
    raw_cx = _build_markush_ablation_cxsmiles(orig_img, s1, pair_info, ocr_model)
    univ_cx = _build_markush_ablation_cxsmiles(orig_img, s2, pair_info, ocr_model)

    eval_raw = evaluator.evaluate_single(raw_cx, gt_cx)
    eval_univ = evaluator.evaluate_single(univ_cx, gt_cx)
    eval_final = evaluator.evaluate_single(final_cx, gt_cx)

    ablation_map = {
        "raw": bool(eval_raw.get("glyph_strict", False)),
        "universal": bool(eval_univ.get("glyph_strict", False)),
        "final": bool(eval_final.get("glyph_strict", False)),
    }

    diffs = compute_stage_diffs(s1, s2, s3, s4, pos_vars, rep_units, attach_dets, ablation=ablation_map)
    triage_cat, triage_desc = classify_triage(
        eval_raw, eval_univ, eval_final, s1, s2, s3, s4, pos_vars, attach_dets
    )

    return {
        "index": idx,
        "dataset": ds,
        "name": name,
        "gt_cx": gt_cx,
        "final_cx": final_cx,
        "raw_cx": raw_cx,
        "univ_cx": univ_cx,
        "golden_pred": sample_meta.get("golden_pred", ""),
        "eval": eval_final,
        "eval_raw": eval_raw,
        "eval_univ": eval_univ,
        "ablation": ablation_map,
        "triage_category": triage_cat,
        "triage_desc": triage_desc,
        "diffs": diffs,
        "images": {
            "col1_orig": col1_rel,
            "col2_gt": col2_rel,
            "col3_final": col3_rel,
            "col4_stage1_raw": col4_rel,
            "col5_stage2_universal": col5_rel,
            "col6_stage3_ocr": col6_rel,
        },
    }
