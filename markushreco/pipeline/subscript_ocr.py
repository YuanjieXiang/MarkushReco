# -*- coding: utf-8 -*-
"""Markush Subscript OCR Extraction and Anchor Alignment Module (Subscript OCR & Anchors)."""

from typing import Any, Dict, List, Optional
import numpy as np

from markushreco.core.utils.geometry import normalize_bbox, expand_bbox_for_crop
from markushreco.pipeline.schemas import RepeatUnitDict


def _normalize_subscript_case(text: str) -> str:
    """Convert letters in subscript OCR output to lowercase."""
    return text.strip().lower() if text else text


_normalize_box = normalize_bbox


def _trim_subscript_by_position(text: str, p_info: Dict[str, Any]) -> str:
    """Trim spurious OCR noise characters based on subscript spatial position relative to brackets."""
    if not text or len(text) <= 1:
        return text
    sub_box = _normalize_box(p_info.get("subscript_box"))
    left_item, right_item = p_info.get("left"), p_info.get("right")
    if sub_box is None or left_item is None or right_item is None:
        return text
    left_center, right_center = left_item.get("center"), right_item.get("center")
    if left_center is None or right_center is None:
        return text
    sub_cx = (sub_box[0] + sub_box[2]) / 2.0
    if sub_cx > float(right_center[0]):
        return text[-1]
    if sub_cx < float(left_center[0]):
        return text[0]
    return text


def _run_early_subscript_ocr(
    orig_img: np.ndarray,
    pair_info: Dict[str, Any],
    text_recognizer: Any,
) -> Dict[str, str]:
    """Run subscript OCR before bracket erasing; returns {pair_id: subscript_text} mapping."""
    img_height, img_width = orig_img.shape[:2]
    subscript_image_crops, subscript_identifiers = [], []
    for pair_id, p_info in pair_info.items():
        bbox = _normalize_box(p_info.get("subscript_box"))
        if bbox is not None:
            xmin, ymin, xmax, ymax = [int(v) for v in bbox]
            if xmax > xmin and ymax > ymin:
                c_xmin, c_ymin, c_xmax, c_ymax = expand_bbox_for_crop((xmin, ymin, xmax, ymax), (img_height, img_width), ratio=0.05, min_pad_px=2)
                crop = orig_img[c_ymin:c_ymax, c_xmin:c_xmax]
                if crop.size > 0:
                    subscript_image_crops.append(crop)
                    subscript_identifiers.append(pair_id)

    ocr_map: Dict[str, str] = {}
    if subscript_image_crops:
        ocr_results = text_recognizer.predict(subscript_image_crops)
        for p_id, ocr_res in zip(subscript_identifiers, ocr_results):
            parsing_list = ocr_res.get("parsing_res_list", [])
            texts = [item.get("content", "") for item in parsing_list if item.get("content")]
            raw = _normalize_subscript_case("".join(texts).strip())
            ocr_map[p_id] = _trim_subscript_by_position(raw, pair_info[p_id])

    return ocr_map


def _process_subscript_ocr(
    orig_img: np.ndarray,
    pair_info: Dict[str, Any],
    repeat_units: List[RepeatUnitDict],
    text_recognizer: Any,
    early_ocr_map: Optional[Dict[str, str]] = None,
) -> List[RepeatUnitDict]:
    """Extract and recognize bracket subscript text; reuses early_ocr_map if provided."""
    if early_ocr_map is not None:
        for unit in repeat_units:
            p_id = unit.get("pair_name")
            if p_id is not None:
                unit["subscript_label"] = early_ocr_map.get(p_id, "")
        return repeat_units

    img_height, img_width = orig_img.shape[:2]
    subscript_image_crops, subscript_identifiers = [], []

    for pair_id, p_info in pair_info.items():
        bbox = _normalize_box(p_info.get("subscript_box"))
        if bbox is not None:
            xmin, ymin, xmax, ymax = [int(v) for v in bbox]
            if xmax > xmin and ymax > ymin:
                c_xmin, c_ymin, c_xmax, c_ymax = expand_bbox_for_crop((xmin, ymin, xmax, ymax), (img_height, img_width), ratio=0.05, min_pad_px=2)
                crop = orig_img[c_ymin:c_ymax, c_xmin:c_xmax]
                if crop.size > 0:
                    subscript_image_crops.append(crop)
                    subscript_identifiers.append(pair_id)

    if subscript_image_crops:
        subscript_text_mapping = {}
        ocr_results = text_recognizer.predict(subscript_image_crops)
        for p_id, ocr_res in zip(subscript_identifiers, ocr_results):
            parsing_list = ocr_res.get("parsing_res_list", [])
            texts = [item.get("content", "") for item in parsing_list if item.get("content")]
            raw = _normalize_subscript_case("".join(texts).strip())
            subscript_text_mapping[p_id] = _trim_subscript_by_position(raw, pair_info[p_id])

        for unit in repeat_units:
            p_id = unit.get("pair_name")
            unit["subscript_label"] = subscript_text_mapping.get(p_id, "")

    return repeat_units


def _extract_atom_text_anchors(
    image: Optional[np.ndarray],
    text_detector: Any,
) -> List[Dict[str, float]]:
    """Extract text detection bounding boxes as atomic alignment anchors."""
    if image is None:
        return []
    try:
        det_results = text_detector.predict([image])
    except Exception:
        return []
    if not det_results:
        return []

    det = det_results[0]
    obb = getattr(det, "obb", None)
    if obb is None or getattr(obb, "xyxyxyxy", None) is None or len(obb.xyxyxyxy) == 0:
        return []

    try:
        corners_arr = obb.xyxyxyxy.cpu().numpy()
    except AttributeError:
        corners_arr = np.asarray(obb.xyxyxyxy)

    h, w = image.shape[:2]
    bboxes: List[Dict[str, float]] = []
    for corners in corners_arr:
        xs, ys = corners[:, 0], corners[:, 1]
        xmin = float(max(0, np.floor(xs.min())))
        ymin = float(max(0, np.floor(ys.min())))
        xmax = float(min(w, np.ceil(xs.max())))
        ymax = float(min(h, np.ceil(ys.max())))
        if xmax <= xmin or ymax <= ymin:
            continue
        bboxes.append({"xmin": xmin, "ymin": ymin, "xmax": xmax, "ymax": ymax})

    return bboxes
