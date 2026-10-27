# -*- coding: utf-8 -*-
"""Batch Aggregated OCR Dispatch and Cropping Utilities.

Aggregates bracket subscript crops and substituent text crops across multiple images,
invokes batch OCR inference once, and maps recognition results back to source targets.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
import numpy as np

from markushreco.chemistry.variations.substituent_variation import extract_text_boxes_and_crops
from markushreco.pipeline.postprocessor import (
    _normalize_box,
    _normalize_subscript_case,
    _trim_subscript_by_position,
)


def run_batch_aggregated_ocr(
    batch_imgs: List[Optional[np.ndarray]],
    bracket_pair_infos: List[Dict[str, Any]],
    text_det_results: List[Any],
    text_recognizer: Any,
) -> Tuple[List[Dict[str, str]], List[List[Tuple[Any, str]]]]:
    """Aggregate bracket subscript and substituent text crops across batches for single forward inference."""
    all_crops = []
    crop_targets = []

    # 1. Collect substituent text crops across batch
    for img_idx, (orig_img, text_det) in enumerate(zip(batch_imgs, text_det_results)):
        if orig_img is None or text_det is None:
            continue
        boxes, crops = extract_text_boxes_and_crops(orig_img, text_det)
        for bbox, crop in zip(boxes, crops):
            all_crops.append(crop)
            crop_targets.append(("substituent", img_idx, bbox))

    from markushreco.core.utils.geometry import expand_bbox_for_crop

    # 2. Collect bracket subscript crops across batch
    for img_idx, (orig_img, pair_info) in enumerate(zip(batch_imgs, bracket_pair_infos)):
        if orig_img is None or not pair_info:
            continue
        img_h, img_w = orig_img.shape[:2]
        for pair_id, p_info in pair_info.items():
            bbox = _normalize_box(p_info.get("subscript_box"))
            if bbox is not None:
                xmin, ymin, xmax, ymax = [int(v) for v in bbox]
                if xmax > xmin and ymax > ymin:
                    c_xmin, c_ymin, c_xmax, c_ymax = expand_bbox_for_crop((xmin, ymin, xmax, ymax), (img_h, img_w), ratio=0.05, min_pad_px=2)
                    crop = orig_img[c_ymin:c_ymax, c_xmin:c_xmax]
                    if crop.size > 0:
                        all_crops.append(crop)
                        crop_targets.append(("subscript", img_idx, pair_id))

    early_ocr_maps: List[Dict[str, str]] = [{} for _ in batch_imgs]
    precomputed_subst_ocrs: List[List[Tuple[Any, str]]] = [[] for _ in batch_imgs]

    if all_crops:
        try:
            ocr_results = text_recognizer.predict(all_crops)
        except Exception as e:
            ocr_results = [None] * len(all_crops)

        for target, ocr_res in zip(crop_targets, ocr_results or []):
            parsing_list = (ocr_res or {}).get("parsing_res_list", []) if isinstance(ocr_res, dict) else []
            texts = [item.get("content", "") for item in parsing_list if item.get("content")]
            raw = "".join(texts).strip()

            if target[0] == "subscript":
                _, img_idx, pair_id = target
                raw_lower = _normalize_subscript_case(raw)
                p_info = (bracket_pair_infos[img_idx] or {}).get(pair_id, {})
                trimmed = _trim_subscript_by_position(raw_lower, p_info)
                early_ocr_maps[img_idx][pair_id] = trimmed
            else:
                _, img_idx, bbox = target
                precomputed_subst_ocrs[img_idx].append((bbox, raw))

    return early_ocr_maps, precomputed_subst_ocrs


_run_batch_aggregated_ocr = run_batch_aggregated_ocr

__all__ = ["run_batch_aggregated_ocr", "_run_batch_aggregated_ocr"]
