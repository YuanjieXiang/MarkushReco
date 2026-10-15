# -*- coding: utf-8 -*-
"""
Markush Molecular Structure Recognition API.
Provides standardized single-image and batched molecular recognition returning
the format-agnostic MolGraph representation.
"""

from __future__ import annotations
import copy
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
import cv2
import numpy as np
from PIL import Image

from markushreco.api.schema import MolGraph, PositionVariationData
from markushreco.chemistry.variations import frequency_variation, position_variation
from markushreco.chemistry.variations.fragment_filter import filter_noise_fragments as _filter_noise_fragments
from markushreco.chemistry.variations.substituent_variation import apply_substituent_variations
from markushreco.vision.models import model_loader
from markushreco.pipeline.markush_pipeline import (
    _fix_ocsr_nc_misrecognition,
    _match_attach_polygons_to_terminal_carbons,
    _process_subscript_ocr,
)
from markushreco.pipeline.schemas import clone_mol_pred
from markushreco.chemistry.normalizers.pred_normalize import normalize_prediction
from markushreco.vision.adapters.molscribe import (
    parse_bracket_and_attach_annotations,
    predict_scaffold_with_retries,
    unpad_atoms,
)

log = logging.getLogger(__name__)


def _load_image_mat(img: Union[np.ndarray, Image.Image, str, Path]) -> np.ndarray:
    if isinstance(img, (str, Path)):
        p = str(Path(img).resolve())
        mat = cv2.imread(p)
        if mat is None:
            raise ValueError(f"Failed to read image from path: {p}")
    elif isinstance(img, Image.Image):
        mat = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    elif isinstance(img, np.ndarray):
        mat = img
    else:
        raise TypeError(f"Unsupported image type: {type(img)}")

    if mat.ndim == 2:
        mat = cv2.cvtColor(mat, cv2.COLOR_GRAY2BGR)
    elif mat.shape[2] == 1:
        mat = cv2.cvtColor(mat[:, :, 0], cv2.COLOR_GRAY2BGR)
    elif mat.shape[2] == 4:
        mat = cv2.cvtColor(mat, cv2.COLOR_BGRA2BGR)
    return mat


def recognize_molecule(
    image: Union[np.ndarray, Image.Image, str, Path],
    filter_noise: bool = True,
    ocr_repair: bool = True,
    normalize_h: Optional[bool] = None,
) -> MolGraph:
    """
    单张切片分子识别顶级 API。
    输入单张分子图像（路径、PIL图像或 numpy 数组），输出高精度解耦的 MolGraph 图数据对象。
    """
    results = recognize_molecule_batch([image], filter_noise=filter_noise, ocr_repair=ocr_repair, normalize_h=normalize_h)
    return results[0] if results else MolGraph()


def recognize_molecule_batch(
    images: List[Union[np.ndarray, Image.Image, str, Path]],
    filter_noise: bool = True,
    ocr_repair: bool = True,
    normalize_h: Optional[bool] = None,
) -> List[MolGraph]:
    """
    工业级批量分子结构识别 API。
    单次批量推理 OCSR 与检测模型，输出高内聚、低耦合的标准 MolGraph 列表。
    """
    if not images:
        return []

    if normalize_h is None:
        try:
            from markushreco.core.config import cfg
            normalize_h = getattr(cfg.pipeline, "normalize_explicit_hydrogen", False)
        except Exception:
            normalize_h = False

    np_images = [_load_image_mat(img) for img in images]
    mol_rec = model_loader.get_mol_rec()

    try:
        unified_detector = model_loader.get_unified_obb_det()
    except Exception:
        unified_detector = None

    try:
        text_recognizer = model_loader.get_text_rec()
    except Exception:
        text_recognizer = None

    # 1. 批量白边填充与骨架推理
    batch_padded = []
    batch_orig_sizes = []
    for mat in np_images:
        h, w = mat.shape[:2]
        crop_rgb = cv2.cvtColor(mat, cv2.COLOR_BGR2RGB) if mat.ndim == 3 else cv2.cvtColor(mat, cv2.COLOR_GRAY2RGB)
        batch_padded.append(cv2.copyMakeBorder(crop_rgb, 25, 25, 25, 25, cv2.BORDER_CONSTANT, value=[255, 255, 255]))
        batch_orig_sizes.append((w, h))

    scaffold_results: List[Tuple[Dict[str, Any], str]] = [({}, "initial") for _ in np_images]
    try:
        raw_preds = mol_rec.predict(batch_padded)
        if not isinstance(raw_preds, list):
            raw_preds = [raw_preds]
        if len(raw_preds) < len(batch_padded):
            fill = raw_preds[0] if raw_preds else {}
            raw_preds = list(raw_preds) + [clone_mol_pred(fill) for _ in range(len(batch_padded) - len(raw_preds))]

        for k, pred in enumerate(raw_preds):
            w, h = batch_orig_sizes[k]
            if pred and pred.get("atoms"):
                p = clone_mol_pred(pred)
                p["atoms"] = unpad_atoms(p["atoms"], w, h, 25, 25, 1.0)
                scaffold_results[k] = (p, "attempt_1_padded_rgb")
            else:
                scaffold_results[k] = predict_scaffold_with_retries(mol_rec, np_images[k])
    except Exception as e:
        log.warning(f"Batch mol_rec.predict failed: {e}, falling back to per-crop retry.")
        for k in range(len(np_images)):
            scaffold_results[k] = predict_scaffold_with_retries(mol_rec, np_images[k])

    # 2. 括号、附着点与文本检测
    bracket_results = [[] for _ in np_images]
    attach_results = [[] for _ in np_images]
    text_results = [None for _ in np_images]

    if unified_detector is not None:
        try:
            b_res = unified_detector.predict_brackets(np_images)
            a_res, _ = unified_detector.predict_attach(np_images)
            t_res = unified_detector.predict_text(np_images)
            for k in range(len(np_images)):
                if b_res and k < len(b_res):
                    bracket_results[k] = b_res[k]
                if a_res and k < len(a_res):
                    attach_results[k] = a_res[k]
                if t_res and k < len(t_res):
                    text_results[k] = t_res[k]
        except Exception as det_err:
            log.warning(f"Batch unified detector failed: {det_err}")

    # 3. 逐个切片组装标准 MolGraph
    out_graphs: List[MolGraph] = []
    for k, mat in enumerate(np_images):
        ch, cw = mat.shape[:2]
        pred, attempt_log = scaffold_results[k]
        brackets, pair_info, attach_polys = parse_bracket_and_attach_annotations(
            bracket_results[k], attach_results[k]
        )

        atoms_raw = pred.get("atoms", [])
        if not atoms_raw:
            # 空骨架返回带有括号的空白图
            out_graphs.append(MolGraph.from_pred(
                pred={"atoms": [], "bonds": []},
                image_shape=(ch, cw),
                brackets=brackets,
                position_variations=[],
                repeat_units=[],
                metadata={"status": "failed_no_atoms", "attempt_log": attempt_log},
            ))
            continue

        try:
            mol_pred, _ = normalize_prediction(
                clone_mol_pred(pred), image_shape=(ch, cw), dedup=True, normalize_h=normalize_h, normalize_chiral=True
            )
            mol_pred = _fix_ocsr_nc_misrecognition(mol_pred)

            # 提取位置可变片段 (保证 candidate_atoms 稳定非空)
            pos_variations = position_variation.extract_position_variations(mat, mol_pred)

            if filter_noise:
                mol_pred, pos_variations, _ = _filter_noise_fragments(mol_pred, pos_variations)

            repeat_units = frequency_variation.extract_repeat_units(
                mat, mol_pred, pair_info, position_variations=pos_variations
            )

            repeat_units = _process_subscript_ocr(
                mat, pair_info, repeat_units, text_recognizer, early_ocr_map=None
            )

            if ocr_repair and unified_detector and text_recognizer:
                mol_pred, _ = apply_substituent_variations(
                    mat, mol_pred, unified_detector, text_recognizer,
                    return_debug=True, repeat_units=repeat_units,
                    position_variations=pos_variations, repair_mode="competitive",
                    text_det_result=text_results[k],
                )

            attachment_points = _match_attach_polygons_to_terminal_carbons(
                polygons=attach_polys, mol_pred=mol_pred, image_shape=(ch, cw)
            )
            for ap in attachment_points:
                idx = ap.get("atom_idx")
                if idx is not None and idx < len(mol_pred.get("atoms", [])):
                    if not mol_pred["atoms"][idx].get("ocr_overridden"):
                        mol_pred["atoms"][idx]["atom_symbol"] = "*"
                        mol_pred["atoms"][idx]["attachment_point"] = True

            # 再次确认 candidate_atoms 计算与填充
            if pos_variations:
                for pv in pos_variations:
                    if not pv.get("candidate_atoms"):
                        pv["candidate_atoms"] = position_variation.calculate_ring_vacancies(
                            mol_pred.get("atoms", []), mol_pred.get("bonds", []),
                            pv.get("ring_atoms", []), pv.get("branch_nodes", []),
                        )

            meta_data = {
                "status": "success",
                "attempt_log": attempt_log,
                "text_results": text_results[k] if (k < len(text_results)) else None,
            }
            graph = MolGraph.from_pred(
                pred=mol_pred,
                image_shape=(ch, cw),
                brackets=brackets,
                position_variations=pos_variations,
                repeat_units=repeat_units,
                metadata=meta_data,
            )
            out_graphs.append(graph)

        except Exception as proc_err:
            log.exception(f"Error postprocessing molecule on image #{k}: {proc_err}")
            out_graphs.append(MolGraph.from_pred(
                pred=pred,
                image_shape=(ch, cw),
                brackets=brackets,
                position_variations=[],
                repeat_units=[],
                metadata={"status": "error", "error": str(proc_err)},
            ))

    return out_graphs
