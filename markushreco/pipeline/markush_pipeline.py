"""Markush 统一推理调度与执行流水线 (Markush Pipeline Runner & Facade).

作为系统的核心门面调度器，负责：
1. 批处理切片调度 (Batch Processing & Batch OCR Aggregation)
2. 模型生命周期与统一推理调度 (MolScribe-Markush, BracketText-OBB, TextRecognizer)
3. 逐图预测缓存判断与写入 (Prediction Cache)
4. 调度 postprocessor (拓扑后处理)、formatters (数据格式化) 与 visualizer (异步可视化)
5. 暴露向后完全兼容的公开 API
"""

import copy
import concurrent.futures
import csv
import gc
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from tqdm import tqdm

# MolScribe 依赖动态引导解析
from markushreco.core.utils.dependency_resolver import ensure_molscribe_available
ensure_molscribe_available(required=False)

from markushreco.core.config import settings
from markushreco.pipeline.schemas import (
    AtomDict,
    BondDict,
    MolPredDict,
    RepeatUnitDict,
    PositionVariationDict,
    AttachmentPointDict,
    MolRecBenchCarbonDict,
    MolRecBenchSmilesRecord,
    SubstituentDebugDict,
    validate_mol_pred,
    clone_mol_pred,
)
from markushreco.vision.models import model_loader
from markushreco.chemistry.variations.bracket_matching import pair_brackets
from markushreco.chemistry.normalizers.pred_normalize import normalize_prediction
from markushreco.core.utils import pred_cache

# 职能子模块导入与向后兼容重新导出
from markushreco.pipeline.batch_ocr import run_batch_aggregated_ocr, _run_batch_aggregated_ocr
from markushreco.pipeline.postprocessor import (
    finalize_mol_pred_to_cxsmiles,
    _finalize_mol_pred_to_cxsmiles,
    _fix_ocsr_nc_misrecognition,
    _process_subscript_ocr,
    _match_attach_polygons_to_terminal_carbons,
    _extract_atom_text_anchors,
    _run_early_subscript_ocr,
    _normalize_box,
    _normalize_subscript_case,
    _trim_subscript_by_position,
)
from markushreco.pipeline.formatters import (
    format_to_molrecbench,
    create_empty_carbon_dict,
    create_empty_smiles_record,
    try_build_from_cache,
    _try_build_from_cache,
)
from markushreco.pipeline.visualizer import (
    PipelineVisualizer,
    _vis_executor,
    _make_visualization_grid,
    make_visualization_grid,
)


def _process_batch_postprocess(
    batch_start: int,
    batch_end: int,
    batch_imgs: List[Optional[np.ndarray]],
    image_names: Optional[List[str]],
    bracket_pair_infos: List[Dict[str, Any]],
    bracket_det_results: List[Any],
    attach_det_results: List[Any],
    text_det_results: List[Any],
    early_ocr_maps: List[Dict[str, str]],
    precomputed_subst_ocrs: List[List[Tuple[Any, str]]],
    molecule_predictions: List[Dict[str, Any]],
    text_recognizer: Any,
    unified_detector: Any,
    molecule_recognizer: Any,
    visualizer: PipelineVisualizer,
    dedup_coincident_atoms: bool,
    normalize_explicit_hydrogen: bool,
    dedup_thr_px: float,
    expand_superatoms: bool,
    filter_noise_fragments: bool,
    expand_position_variations: bool,
    ocr_repair_mode: str,
    b_as_element: bool,
    cache_dir: Optional[str],
    cache_key: Optional[str],
    prune_placeholders: bool,
) -> Tuple[int, int, List[str], List[MolRecBenchCarbonDict], List[MolRecBenchSmilesRecord]]:
    """独立批次拓扑后处理与结果格式化 (可与 GPU 前向并发执行)。"""
    batch_len = batch_end - batch_start
    b_cxsmi: List[str] = [None] * batch_len  # type: ignore
    b_carbon: List[MolRecBenchCarbonDict] = [None] * batch_len  # type: ignore
    b_smiles: List[MolRecBenchSmilesRecord] = [None] * batch_len  # type: ignore

    mol_idx = 0
    for j, (orig_img, pair_info) in enumerate(zip(batch_imgs, bracket_pair_infos)):
        cur_img_id = image_names[batch_start + j] if image_names else f"img_{batch_start + j}"

        if orig_img is None:
            b_cxsmi[j] = "ERROR: Invalid Input"
            b_carbon[j] = create_empty_carbon_dict(cur_img_id)
            b_smiles[j] = create_empty_smiles_record(cur_img_id)
            continue

        if mol_idx >= len(molecule_predictions):
            mol_pred = {"atoms": [], "bonds": [], "smiles": ""}
        else:
            mol_pred = molecule_predictions[mol_idx]
            mol_idx += 1

        # 确定性后处理: 合并重复原子 + 显式 H 归一化 (使用轻量结构化浅克隆)
        _raw_mol_pred = clone_mol_pred(mol_pred) if (dedup_coincident_atoms or normalize_explicit_hydrogen) else None
        mol_pred, _norm_stats = normalize_prediction(
            mol_pred,
            image_shape=orig_img.shape[:2],
            dedup=dedup_coincident_atoms,
            normalize_h=normalize_explicit_hydrogen,
            dedup_thr_px=dedup_thr_px,
        )
        if _norm_stats.get("deduped") or _norm_stats.get("h_normalized"):
            print(f"[INFO] {cur_img_id} 后处理: 合并重复原子 {_norm_stats['deduped']} / 显式H归一化 {_norm_stats['h_normalized']}")

        # 拓扑后处理转 CXSMILES
        cxsmi = ""
        repeat_units, pos_variations, subst_debug, attachment_points = None, None, {}, []
        try:
            cxsmi, mol_pred, repeat_units, pos_variations, subst_debug, attachment_points = finalize_mol_pred_to_cxsmiles(
                orig_img, mol_pred, pair_info, [], early_ocr_maps[j],
                text_recognizer, unified_detector, expand_superatoms,
                filter_noise_fragments, cur_img_id,
                ocr_repair_mode=ocr_repair_mode, b_as_element=b_as_element,
                precomputed_subst_ocr=precomputed_subst_ocrs[j],
                text_det_result=text_det_results[j],
                prune_placeholders=prune_placeholders,
            )
        except Exception as e:
            cxsmi = f"ERROR: {str(e)}"
            print(f"[WARNING] 图像 {cur_img_id} MolScribe-Markush 流程异常: {e}")

        # 归一化导致无法序列化时回退到未归一化的 mol_pred 重试
        if _raw_mol_pred is not None and (not cxsmi or cxsmi.startswith("ERROR")):
            try:
                _c2, _mp2, _ru2, _pv2, _sd2, _ap2 = finalize_mol_pred_to_cxsmiles(
                    orig_img, _raw_mol_pred, pair_info, [], early_ocr_maps[j],
                    text_recognizer, unified_detector, expand_superatoms,
                    filter_noise_fragments, cur_img_id,
                    ocr_repair_mode=ocr_repair_mode, b_as_element=b_as_element,
                    precomputed_subst_ocr=precomputed_subst_ocrs[j],
                    text_det_result=text_det_results[j],
                    prune_placeholders=prune_placeholders,
                )
                if _c2 and not _c2.startswith("ERROR"):
                    print(f"[INFO] {cur_img_id} 归一化后无法序列化, 已回退到未归一化结果")
                    cxsmi, mol_pred, repeat_units, pos_variations, subst_debug, attachment_points = (
                        _c2, _mp2, _ru2, _pv2, _sd2, _ap2
                    )
            except Exception as _fb_e:
                print(f"[WARNING] {cur_img_id} 未归一化回退失败: {_fb_e}")

        b_cxsmi[j] = cxsmi

        # 转换为 MolRecBench-Wild 评测格式
        carbon_dict, smiles_rec = format_to_molrecbench(
            mol_pred=mol_pred,
            repeat_units=repeat_units,
            pos_variations=pos_variations,
            attachment_points=attachment_points,
            image_id=cur_img_id,
            cxsmi=cxsmi,
            expand_position_variations=expand_position_variations,
            image_size=(orig_img.shape[1], orig_img.shape[0]),
        )
        b_carbon[j] = carbon_dict
        b_smiles[j] = smiles_rec

        # 逐图预测缓存
        if cache_dir and cache_key:
            pred_cache.save_record(
                cache_dir, cache_key, cur_img_id, pred_cache.image_hash(orig_img),
                mol_pred=mol_pred, repeat_units=repeat_units,
                position_variations=pos_variations, attachment_points=attachment_points,
                carbon_dict=carbon_dict, smiles_dict=smiles_rec,
            )

        # 异步落盘可视化
        if visualizer.is_enabled():
            visualizer.submit(
                image_name=cur_img_id, orig_img=orig_img,
                unified_detector=unified_detector, molecule_recognizer=molecule_recognizer,
                bracket_det_result=bracket_det_results[j], attach_det_result=attach_det_results[j],
                mol_pred=mol_pred, subst_debug=subst_debug,
                repeat_units=repeat_units, pos_variations=pos_variations,
            )

    return batch_start, batch_end, b_cxsmi, b_carbon, b_smiles


def process_markush_images_to_molrecbench(
    original_images: List[np.ndarray],
    image_names: Optional[List[str]] = None,
    vis_save_dir: Optional[str] = None,
    batch_size: Optional[int] = None,
    expand_superatoms: Optional[bool] = None,
    filter_noise_fragments: Optional[bool] = None,
    expand_position_variations: Optional[bool] = None,
    ocr_repair_mode: Optional[str] = None,
    dedup_coincident_atoms: Optional[bool] = None,
    normalize_explicit_hydrogen: Optional[bool] = None,
    dedup_thr_px: Optional[float] = None,
    b_as_element: Optional[bool] = None,
    cache_dir: Optional[str] = None,
    cache_key: Optional[str] = None,
    use_fp16: Optional[bool] = None,
    async_postprocess: bool = True,
    **kwargs: Any,
) -> Tuple[List[MolRecBenchCarbonDict], List[MolRecBenchSmilesRecord], List[str]]:
    """完整的 Markush 结构识别并生成 MolRecBench 评测格式 (CARBON 图与 SMILES 记录) 及 CXSMILES。"""
    if not original_images:
        return [], [], []

    cfg = settings.pipeline
    if batch_size is None:
        batch_size = cfg.batch_size
    if expand_superatoms is None:
        expand_superatoms = cfg.expand_superatoms
    if filter_noise_fragments is None:
        filter_noise_fragments = cfg.filter_noise_fragments
    if expand_position_variations is None:
        expand_position_variations = cfg.expand_position_variations
    if ocr_repair_mode is None:
        ocr_repair_mode = cfg.ocr_repair_mode
    if dedup_coincident_atoms is None:
        dedup_coincident_atoms = cfg.dedup_coincident_atoms
    if normalize_explicit_hydrogen is None:
        normalize_explicit_hydrogen = cfg.normalize_explicit_hydrogen
    if dedup_thr_px is None:
        dedup_thr_px = cfg.dedup_thr_px
    if b_as_element is None:
        b_as_element = cfg.b_as_element
    if use_fp16 is None:
        use_fp16 = cfg.use_fp16
    if cache_dir is None and getattr(cfg, "cache_enabled", True):
        cache_dir = getattr(cfg, "cache_dir", None) or str(settings.paths.cache_dir)
    prune_placeholders = kwargs.get("prune_placeholders", getattr(cfg, "prune_placeholders", False))

    _cached = try_build_from_cache(
        original_images, image_names, cache_dir, cache_key,
        expand_superatoms, b_as_element, expand_position_variations,
    )
    if _cached is not None:
        return _cached

    print(f"[INFO] 1. 正在加载并初始化模型... (Batch Size: {batch_size}, OBB: BracketText-OBB)")
    molecule_recognizer = model_loader.get_mol_rec()
    unified_detector = model_loader.get_unified_obb_det()
    text_recognizer = model_loader.get_text_rec()

    if use_fp16 is not None:
        if hasattr(molecule_recognizer, "config") and molecule_recognizer.config.use_fp16 != use_fp16:
            object.__setattr__(molecule_recognizer.config, "use_fp16", bool(use_fp16))
        if hasattr(unified_detector, "config") and unified_detector.config.use_fp16 != use_fp16:
            object.__setattr__(unified_detector.config, "use_fp16", bool(use_fp16))

    total_images = len(original_images)
    cxsmiles_results: List[str] = [None] * total_images  # type: ignore
    carbon_results: List[MolRecBenchCarbonDict] = [None] * total_images  # type: ignore
    smiles_results: List[MolRecBenchSmilesRecord] = [None] * total_images  # type: ignore

    visualizer = PipelineVisualizer(vis_save_dir=vis_save_dir)

    def _commit_batch_results(fut_or_res):
        if hasattr(fut_or_res, "result"):
            b_start, b_end, b_cxsmi, b_carbon, b_smiles = fut_or_res.result()
        else:
            b_start, b_end, b_cxsmi, b_carbon, b_smiles = fut_or_res
        for idx_rel, idx_abs in enumerate(range(b_start, b_end)):
            cxsmiles_results[idx_abs] = b_cxsmi[idx_rel]
            carbon_results[idx_abs] = b_carbon[idx_rel]
            smiles_results[idx_abs] = b_smiles[idx_rel]

    postprocess_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1) if async_postprocess else None
    pending_future = None

    for i in tqdm(range(0, total_images, batch_size), desc="Processing Batches"):
        batch_end = min(i + batch_size, total_images)
        batch_imgs = original_images[i:batch_end]

        try:
            # 阶段一：识别括号、连接点与文本候选 (BracketText-OBB)
            bracket_det_results = unified_detector.predict_brackets(batch_imgs)
            attach_det_results, _ = unified_detector.predict_attach(batch_imgs)
            text_det_results = unified_detector.predict_text(batch_imgs)

            bracket_pair_infos = [
                pair_brackets(det)[0] if img is not None else {}
                for img, det in zip(batch_imgs, bracket_det_results)
            ]

            # 全批次切片聚合 OCR
            early_ocr_maps, precomputed_subst_ocrs = run_batch_aggregated_ocr(
                batch_imgs=batch_imgs,
                bracket_pair_infos=bracket_pair_infos,
                text_det_results=text_det_results,
                text_recognizer=text_recognizer,
            )

            # 阶段二：分子拓扑识别 (MolScribe-Markush 原图直接前向推理)
            valid_imgs = [img for img in batch_imgs if img is not None]
            molecule_predictions = molecule_recognizer.predict(valid_imgs) if valid_imgs else []

            # 阶段三：异步双缓冲流水线调度或同步后处理
            postprocess_args = (
                i, batch_end, batch_imgs, image_names,
                bracket_pair_infos, bracket_det_results, attach_det_results, text_det_results,
                early_ocr_maps, precomputed_subst_ocrs, molecule_predictions,
                text_recognizer, unified_detector, molecule_recognizer, visualizer,
                dedup_coincident_atoms, normalize_explicit_hydrogen, dedup_thr_px,
                expand_superatoms, filter_noise_fragments, expand_position_variations,
                ocr_repair_mode, b_as_element, cache_dir, cache_key,
                prune_placeholders,
            )

            if postprocess_executor is not None:
                if pending_future is not None:
                    _commit_batch_results(pending_future)
                pending_future = postprocess_executor.submit(_process_batch_postprocess, *postprocess_args)
            else:
                batch_res = _process_batch_postprocess(*postprocess_args)
                _commit_batch_results(batch_res)

        except Exception as e:
            print(f"\n[ERROR] 批次 {i}-{batch_end} 处理失败: {e}")
            for k in range(i, batch_end):
                cur_id = image_names[k] if image_names else f"img_{k}"
                if cxsmiles_results[k] is None:
                    cxsmiles_results[k] = f"ERROR: {str(e)}"
                if carbon_results[k] is None:
                    carbon_results[k] = create_empty_carbon_dict(cur_id)
                if smiles_results[k] is None:
                    smiles_results[k] = create_empty_smiles_record(cur_id)

    # 收尾等待与清理
    if pending_future is not None:
        _commit_batch_results(pending_future)
    if postprocess_executor is not None:
        postprocess_executor.shutdown(wait=True)

    gc.collect()
    visualizer.wait_all()
    print("[INFO] 所有图像处理完成！")
    return carbon_results, smiles_results, cxsmiles_results


def process_markush_images_to_cxsmiles(
    original_images: List[np.ndarray],
    image_names: Optional[List[str]] = None,
    vis_save_dir: Optional[str] = None,
    batch_size: Optional[int] = None,
    expand_superatoms: Optional[bool] = None,
    filter_noise_fragments: Optional[bool] = None,
    ocr_repair_mode: Optional[str] = None,
    dedup_coincident_atoms: Optional[bool] = None,
    normalize_explicit_hydrogen: Optional[bool] = None,
    dedup_thr_px: Optional[float] = None,
    b_as_element: Optional[bool] = None,
    cache_dir: Optional[str] = None,
    cache_key: Optional[str] = None,
    **kwargs: Any,
) -> List[str]:
    """向后兼容接口：直接返回 CXSMILES 结果列表。"""
    _, _, cxsmiles_results = process_markush_images_to_molrecbench(
        original_images=original_images,
        image_names=image_names,
        vis_save_dir=vis_save_dir,
        batch_size=batch_size,
        expand_superatoms=expand_superatoms,
        filter_noise_fragments=filter_noise_fragments,
        ocr_repair_mode=ocr_repair_mode,
        dedup_coincident_atoms=dedup_coincident_atoms,
        normalize_explicit_hydrogen=normalize_explicit_hydrogen,
        dedup_thr_px=dedup_thr_px,
        b_as_element=b_as_element,
        cache_dir=cache_dir,
        cache_key=cache_key,
        **kwargs,
    )
    return cxsmiles_results


if __name__ == "__main__":
    from markushreco.core.utils.image_loader import ImageLoader
    repo_root = Path(__file__).resolve().parents[2]
    dataset_name = "uspto_markush"
    image_dir = repo_root / "data" / dataset_name
    output_csv_path = repo_root / "experiments" / "run" / f"{dataset_name}_output_molscribe_finetuned.csv"
    vis_save_dir_path = repo_root / "experiments" / "run" / "vis" / f"{dataset_name}_molscribe_finetuned"

    if image_dir.exists():
        image_names = [f for f in os.listdir(str(image_dir)) if f.lower().endswith(('.png', '.jpg', '.jpeg', '.tif'))]
        image_loader = ImageLoader()
        test_images = [img for name in image_names if (img := image_loader.load_cv_img(str(image_dir / name))) is not None]
        valid_names = [name for name in image_names if (image_dir / name).exists()]
        output_csv_path.parent.mkdir(parents=True, exist_ok=True)
        results = process_markush_images_to_cxsmiles(
            original_images=test_images, image_names=valid_names,
            vis_save_dir=str(vis_save_dir_path), batch_size=8,
        )
        with open(output_csv_path, mode='w', newline='', encoding='utf-8-sig') as csvfile:
            writer = csv.writer(csvfile)
            writer.writerow(['image_name', 'cxsmiles'])
            for img_name, cxsmi in zip(valid_names, results):
                writer.writerow([img_name, cxsmi])
        print(f"[INFO] 保存成功: {output_csv_path}")