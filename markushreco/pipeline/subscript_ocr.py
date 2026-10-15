# -*- coding: utf-8 -*-
"""Markush 下标 OCR 提取与锚点对齐辅助模块 (Subscript OCR & Anchors)."""

from typing import Any, Dict, List, Optional
import numpy as np

from markushreco.core.utils.geometry import normalize_bbox
from markushreco.pipeline.schemas import RepeatUnitDict


def _normalize_subscript_case(text: str) -> str:
    """将下标 OCR 结果中的字母转为小写。"""
    return text.strip().lower() if text else text


_normalize_box = normalize_bbox


def _trim_subscript_by_position(text: str, p_info: Dict[str, Any]) -> str:
    """根据下标相对于括号的位置修剪 OCR 多识别出的噪点字符。"""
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
    """在括号抹除前运行下标 OCR，返回 {pair_id: subscript_text} 映射。"""
    img_height, img_width = orig_img.shape[:2]
    subscript_image_crops, subscript_identifiers = [], []

    for pair_id, p_info in pair_info.items():
        bbox = _normalize_box(p_info.get("subscript_box"))
        if bbox is not None:
            xmin, ymin, xmax, ymax = [int(v) for v in bbox]
            xmin, ymin = max(0, xmin), max(0, ymin)
            xmax, ymax = min(img_width, xmax), min(img_height, ymax)
            if xmax > xmin and ymax > ymin:
                subscript_image_crops.append(orig_img[ymin:ymax, xmin:xmax])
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
    """提取并识别括号下标文本。若提供 early_ocr_map 则直接复用。"""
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
            xmin, ymin = max(0, xmin), max(0, ymin)
            xmax, ymax = min(img_width, xmax), min(img_height, ymax)
            if xmax > xmin and ymax > ymin:
                subscript_image_crops.append(orig_img[ymin:ymax, xmin:xmax])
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
    """提取文本检测边框作为原子对齐锚点。"""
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
