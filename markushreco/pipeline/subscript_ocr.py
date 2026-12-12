# -*- coding: utf-8 -*-
"""Markush Subscript OCR Extraction and Anchor Alignment Module (Subscript OCR & Anchors)."""

from typing import Any, Dict, List, Optional
import cv2
import numpy as np

from markushreco.core.utils.geometry import normalize_bbox, expand_bbox_for_crop
from markushreco.pipeline.schemas import RepeatUnitDict
from markushreco.vision.models.onnx_ocr_rec import SUBSCRIPT_ALLOWED_CHARS


def _normalize_subscript_case(text: str) -> str:
    """Convert letters in subscript OCR output to lowercase."""
    return text.strip().lower() if text else text


_normalize_box = normalize_bbox


def clean_subscript_text(text: str) -> str:
    """Clean OCR subscript text without truncating valid multi-character subscripts."""
    if not text:
        return ""
    s = text.strip()
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-").replace("\uff0d", "-")
    s = s.replace(" ", "")
    s = s.strip("()[]{}|<>.,;:'\"`")
    return s.lower()


def _trim_subscript_by_position(text: str, p_info: Dict[str, Any]) -> str:
    """Sanitize OCR subscript output by stripping spurious bracket/punctuation noise.

    Preserves valid multi-character subscripts (e.g., 'e-1', '2-7', 'n1', 'n4', '0-5')
    instead of destructively slicing to a single character.
    """
    return clean_subscript_text(text)


def extract_tight_subscript_crop(orig_img: np.ndarray, bbox: Any) -> Optional[np.ndarray]:
    """Extract raw tight crop around a bracket subscript box (ratio=0.05, min_pad_px=2)."""
    nb = _normalize_box(bbox)
    if nb is None or orig_img is None or orig_img.size == 0:
        return None
    img_height, img_width = orig_img.shape[:2]
    xmin, ymin, xmax, ymax = [int(v) for v in nb]
    if xmax <= xmin or ymax <= ymin:
        return None
    c_xmin, c_ymin, c_xmax, c_ymax = expand_bbox_for_crop(
        (xmin, ymin, xmax, ymax), (img_height, img_width), ratio=0.05, min_pad_px=2
    )
    crop = orig_img[c_ymin:c_ymax, c_xmin:c_xmax]
    return crop if crop.size > 0 else None


def prepare_subscript_crop(orig_img: np.ndarray, bbox: Any) -> Optional[np.ndarray]:
    """Crop a tight bracket subscript box, upscale tiny glyphs, and add pure white-like border padding."""
    crop = extract_tight_subscript_crop(orig_img, bbox)
    if crop is None:
        return None

    ch, cw = crop.shape[:2]
    if ch < 32:
        scale = 32.0 / float(max(1, ch))
        crop = cv2.resize(
            crop,
            (max(1, int(round(cw * scale))), 32),
            interpolation=cv2.INTER_CUBIC,
        )
        ch, cw = crop.shape[:2]

    if crop.ndim == 2:
        border = np.concatenate([crop[0, :], crop[-1, :], crop[:, 0], crop[:, -1]], axis=0)
        bg_val = int(np.clip(np.percentile(border, 90), 220, 255))
        bg_color: Any = bg_val
    else:
        border = np.concatenate([crop[0, :], crop[-1, :], crop[:, 0], crop[:, -1]], axis=0)
        bg_vals = np.percentile(border, 90, axis=0)
        bg_color = tuple(int(np.clip(v, 220, 255)) for v in bg_vals)

    pad_y = max(6, int(round(ch * 0.25)))
    pad_x = max(8, int(round(ch * 0.35)))
    return cv2.copyMakeBorder(crop, pad_y, pad_y, pad_x, pad_x, cv2.BORDER_CONSTANT, value=bg_color)


def predict_subscript_crops(text_recognizer: Any, crops: List[np.ndarray]) -> List[Dict[str, Any]]:
    """Invoke text_recognizer on subscript crops with constrained CTC vocabulary when supported."""
    if not crops:
        return []
    try:
        return text_recognizer.predict(crops, allowed_chars=SUBSCRIPT_ALLOWED_CHARS)
    except TypeError:
        return text_recognizer.predict(crops)


def _run_early_subscript_ocr(
    orig_img: np.ndarray,
    pair_info: Dict[str, Any],
    text_recognizer: Any,
) -> Dict[str, str]:
    """Run subscript OCR before bracket erasing; returns {pair_id: subscript_text} mapping."""
    subscript_image_crops, tight_crops, subscript_identifiers = [], [], []
    for pair_id, p_info in pair_info.items():
        bbox = p_info.get("subscript_box")
        crop = prepare_subscript_crop(orig_img, bbox)
        if crop is not None:
            subscript_image_crops.append(crop)
            tight_crops.append(extract_tight_subscript_crop(orig_img, bbox))
            subscript_identifiers.append(pair_id)

    ocr_map: Dict[str, str] = {}
    if subscript_image_crops:
        ocr_results = predict_subscript_crops(text_recognizer, subscript_image_crops)
        empty_indices = []
        for idx, (p_id, ocr_res) in enumerate(zip(subscript_identifiers, ocr_results or [])):
            parsing_list = (ocr_res or {}).get("parsing_res_list", []) if isinstance(ocr_res, dict) else []
            texts = [item.get("content", "") for item in parsing_list if item.get("content")]
            raw = _normalize_subscript_case("".join(texts).strip())
            cleaned = _trim_subscript_by_position(raw, pair_info[p_id])
            ocr_map[p_id] = cleaned
            if not cleaned and tight_crops[idx] is not None:
                empty_indices.append(idx)

        if empty_indices:
            fb_crops = [tight_crops[idx] for idx in empty_indices]
            fb_results = predict_subscript_crops(text_recognizer, fb_crops)
            for idx, ocr_res in zip(empty_indices, fb_results or []):
                p_id = subscript_identifiers[idx]
                parsing_list = (ocr_res or {}).get("parsing_res_list", []) if isinstance(ocr_res, dict) else []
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

    ocr_map = _run_early_subscript_ocr(orig_img, pair_info, text_recognizer)
    for unit in repeat_units:
        p_id = unit.get("pair_name")
        if p_id is not None:
            unit["subscript_label"] = ocr_map.get(p_id, "")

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
