# -*- coding: utf-8 -*-
"""Batch Aggregated OCR Dispatch and Cropping Utilities.

Aggregates bracket subscript crops and substituent text crops across multiple images,
invokes batch OCR inference, and maps recognition results back to source targets.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
import numpy as np

from markushreco.chemistry.variations.substituent_variation import extract_text_boxes_and_crops
from markushreco.pipeline.subscript_ocr import (
    _normalize_subscript_case,
    _trim_subscript_by_position,
    extract_tight_subscript_crop,
    predict_subscript_crops,
    prepare_subscript_crop,
)


def _extract_ocr_content(ocr_res: Any) -> str:
    parsing_list = (ocr_res or {}).get("parsing_res_list", []) if isinstance(ocr_res, dict) else []
    texts = [item.get("content", "") for item in parsing_list if item.get("content")]
    return "".join(texts).strip()


def run_batch_aggregated_ocr(
    batch_imgs: List[Optional[np.ndarray]],
    bracket_pair_infos: List[Dict[str, Any]],
    text_det_results: List[Any],
    text_recognizer: Any,
) -> Tuple[List[Dict[str, str]], List[List[Tuple[Any, str]]]]:
    """Aggregate substituent text crops and bracket subscript crops across batches."""
    subst_crops: List[np.ndarray] = []
    subst_targets: List[Tuple[int, Any]] = []
    sub_crops: List[np.ndarray] = []
    sub_tight_crops: List[Optional[np.ndarray]] = []
    sub_targets: List[Tuple[int, Any]] = []

    # 1. Collect substituent text crops across batch
    for img_idx, (orig_img, text_det) in enumerate(zip(batch_imgs, text_det_results)):
        if orig_img is None or text_det is None:
            continue
        boxes, crops = extract_text_boxes_and_crops(orig_img, text_det)
        for bbox, crop in zip(boxes, crops):
            subst_crops.append(crop)
            subst_targets.append((img_idx, bbox))

    # 2. Collect white-padded bracket subscript crops across batch
    for img_idx, (orig_img, pair_info) in enumerate(zip(batch_imgs, bracket_pair_infos)):
        if orig_img is None or not pair_info:
            continue
        for pair_id, p_info in pair_info.items():
            bbox = p_info.get("subscript_box")
            crop = prepare_subscript_crop(orig_img, bbox)
            if crop is not None:
                sub_crops.append(crop)
                sub_tight_crops.append(extract_tight_subscript_crop(orig_img, bbox))
                sub_targets.append((img_idx, pair_id))

    early_ocr_maps: List[Dict[str, str]] = [{} for _ in batch_imgs]
    precomputed_subst_ocrs: List[List[Tuple[Any, str]]] = [[] for _ in batch_imgs]

    # 3. Run substituent OCR batch (unconstrained general chemistry/text)
    if subst_crops:
        try:
            subst_results = text_recognizer.predict(subst_crops)
        except Exception:
            subst_results = [None] * len(subst_crops)
        for (img_idx, bbox), ocr_res in zip(subst_targets, subst_results or []):
            precomputed_subst_ocrs[img_idx].append((bbox, _extract_ocr_content(ocr_res)))

    # 4. Run bracket subscript OCR batch (constrained CTC vocabulary + empty tight-crop fallback)
    if sub_crops:
        try:
            sub_results = predict_subscript_crops(text_recognizer, sub_crops)
        except Exception:
            sub_results = [None] * len(sub_crops)
        empty_indices: List[int] = []
        for idx, ((img_idx, pair_id), ocr_res) in enumerate(zip(sub_targets, sub_results or [])):
            raw_lower = _normalize_subscript_case(_extract_ocr_content(ocr_res))
            p_info = (bracket_pair_infos[img_idx] or {}).get(pair_id, {})
            cleaned = _trim_subscript_by_position(raw_lower, p_info)
            early_ocr_maps[img_idx][pair_id] = cleaned
            if not cleaned and sub_tight_crops[idx] is not None:
                empty_indices.append(idx)

        if empty_indices:
            fb_crops = [sub_tight_crops[idx] for idx in empty_indices]
            try:
                fb_results = predict_subscript_crops(text_recognizer, fb_crops)
            except Exception:
                fb_results = [None] * len(fb_crops)
            for idx, ocr_res in zip(empty_indices, fb_results or []):
                img_idx, pair_id = sub_targets[idx]
                raw_lower = _normalize_subscript_case(_extract_ocr_content(ocr_res))
                p_info = (bracket_pair_infos[img_idx] or {}).get(pair_id, {})
                early_ocr_maps[img_idx][pair_id] = _trim_subscript_by_position(raw_lower, p_info)

    return early_ocr_maps, precomputed_subst_ocrs


_run_batch_aggregated_ocr = run_batch_aggregated_ocr

__all__ = ["run_batch_aggregated_ocr", "_run_batch_aggregated_ocr"]
