# -*- coding: utf-8 -*-
"""
Molecule Structure Detection API.
Provides standardized single-image and batched detection of molecular structures and crops.
Prioritizes MinerU document layout parsing to avoid boundary clipping,
falling back to YOLO MolDet when no layout figures are found or on fast path.
"""

from __future__ import annotations
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union
import cv2
import numpy as np
from PIL import Image

from markushreco.vision.models import model_loader

log = logging.getLogger(__name__)

FIGURE_LABELS: Set[str] = {"image", "figure", "display_formula", "formula"}


from markushreco.core.utils.image_loader import ensure_bgr_image

_load_image_np = ensure_bgr_image


from markushreco.core.utils.geometry import expand_bbox, dedup_boxes


def _expand_bbox(bbox: List[int], w: int, h: int, expand_ratio: float = 0.035, min_pad: int = 4, **kwargs) -> List[int]:
    """Adaptive box expansion: delegates to core.utils.geometry.expand_bbox"""
    return expand_bbox(bbox, w=w, h=h, expand_ratio=expand_ratio, min_pad=min_pad, expand_px=kwargs.get("expand_px"))


def _dedup_boxes(boxes: List[Dict[str, Any]], iou_thresh: float = 0.55) -> List[Dict[str, Any]]:
    """Remove highly overlapping duplicate bounding boxes (NMS) and reindex."""
    kept = dedup_boxes(boxes, iou_thresh=iou_thresh)
    kept.sort(key=lambda b: (b["bbox"][1] // 50, b["bbox"][0]))
    for i, b in enumerate(kept):
        b["id"] = i
        b["label"] = f"MOL_{i:02d}"
    return kept


def detect_molecules(
    image: Union[np.ndarray, Image.Image, str, Path],
    conf_threshold: float = 0.25,
    safe_padding: int = 14,
    fast_path: bool = False,
    use_mol_det: bool = True,
    use_doc_parsing: bool = False,
    allow_full_image_fallback: bool = False,
) -> List[Dict[str, Any]]:
    """
    Single-image molecule region detection API.
    Detects independent molecular structures via MolDet model with adaptive padding;
    strictly returns empty list [] when no molecule detected without falsifying boxes.
    """
    results = detect_molecules_batch(
        [image],
        conf_threshold=conf_threshold,
        safe_padding=safe_padding,
        fast_path=fast_path,
        use_mol_det=use_mol_det,
        use_doc_parsing=use_doc_parsing,
        allow_full_image_fallback=allow_full_image_fallback,
    )
    return results[0] if results else []


def detect_molecules_batch(
    images: List[Union[np.ndarray, Image.Image, str, Path]],
    conf_threshold: float = 0.25,
    safe_padding: int = 14,
    fast_path: bool = False,
    use_mol_det: bool = True,
    use_doc_parsing: bool = False,
    allow_full_image_fallback: bool = False,
) -> List[List[Dict[str, Any]]]:
    """
    Batch image molecule region detection API.
    High-speed molecule detection via YOLO MolDet with safety expansion, returns [] when empty.
    """
    if not images:
        return []

    np_images = [_load_image_np(img) for img in images]
    all_results: List[List[Dict[str, Any]]] = []

    extractor = None
    moldet_preds: Optional[List[Dict[str, Any]]] = None
    if use_mol_det:
        try:
            extractor = model_loader.get_mol_seg() if hasattr(model_loader, "get_mol_seg") else model_loader.get_mol_extract()
        except Exception as e_load:
            log.warning(f"Failed to load molecular extraction model: {e_load}")

        if extractor is not None and np_images:
            try:
                pred_res = extractor.predict(np_images)
                if isinstance(pred_res, list) and len(pred_res) == len(np_images):
                    moldet_preds = pred_res
            except Exception as pred_err:
                log.warning(f"Batch MolDet prediction failed, will fall back per-image: {pred_err}")

    for img_idx, mat in enumerate(np_images):
        h, w = mat.shape[:2]
        boxes_out: List[Dict[str, Any]] = []
        box_idx = 0

        if use_mol_det and extractor is not None:
            try:
                if moldet_preds is not None:
                    pred = moldet_preds[img_idx] if img_idx < len(moldet_preds) else {}
                else:
                    res = extractor.predict([mat])
                    pred = res[0] if res else {}
                structures = pred.get("structures", []) if isinstance(pred, dict) else []
                for s in structures:
                    score = float(s.get("score", s.get("confidence", 1.0)))
                    if score < conf_threshold:
                        continue

                    bbox = s.get("bbox")
                    poly = s.get("polygon")
                    if bbox is not None:
                        x1, y1, x2, y2 = [int(round(float(v))) for v in bbox]
                    elif poly and len(poly) >= 3:
                        pts = np.array(poly, dtype=np.float32)
                        x1, y1 = int(round(np.min(pts[:, 0]))), int(round(np.min(pts[:, 1])))
                        x2, y2 = int(round(np.max(pts[:, 0]))), int(round(np.max(pts[:, 1])))
                    else:
                        continue

                    x1, y1, x2, y2 = _expand_bbox([x1, y1, x2, y2], w, h, expand_px=safe_padding)
                    if x2 <= x1 or y2 <= y1:
                        continue

                    expanded_poly = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
                    boxes_out.append({
                        "id": box_idx,
                        "bbox": [x1, y1, x2, y2],
                        "polygon": expanded_poly,
                        "score": score,
                        "label": f"MOL_{box_idx:02d}",
                        "source": "moldet",
                    })
                    box_idx += 1
            except Exception as pred_err:
                log.warning(f"MolDet prediction failed: {pred_err}")

        if boxes_out and len(boxes_out) > 1:
            boxes_out = _dedup_boxes(boxes_out)

        all_results.append(boxes_out)

    return all_results


OBB_CLASS_NAMES: Dict[int, str] = {
    0: "text",
    1: "l_bracket",
    2: "r_bracket",
    3: "bracket_sub",
    4: "wave_ap",
    5: "dash_ap",
}


def detect_obbs(
    image: Union[np.ndarray, Image.Image, str, Path],
    conf_threshold: float = 0.18,
    classes: Optional[Union[List[int], Set[int]]] = None,
) -> List[Dict[str, Any]]:
    """
    Single-image multi-target OBB oriented detection (brackets, subscripts, attachments, text).
    Based on BracketText-OBB (Unified YOLO-OBB v2) with cross-class/same-class NMS.
    """
    results = detect_obbs_batch([image], conf_threshold=conf_threshold, classes=classes)
    return results[0] if results else []


def detect_obbs_batch(
    images: List[Union[np.ndarray, Image.Image, str, Path]],
    conf_threshold: float = 0.18,
    classes: Optional[Union[List[int], Set[int]]] = None,
) -> List[List[Dict[str, Any]]]:
    """
    Batch image multi-target OBB oriented detection API.
    """
    if not images:
        return []

    np_images = [_load_image_np(img) for img in images]
    det = model_loader.get_unified_obb_det()

    # Unified forward pass and cross-class deduplication
    obb_data_list = det._predict_all(np_images)

    allowed_classes = set(classes) if classes is not None else None
    all_results: List[List[Dict[str, Any]]] = []

    for img_idx, data in enumerate(obb_data_list):
        cls_arr = data["cls"]
        conf_arr = data["conf"]
        corners_arr = data["corners"]

        boxes: List[Dict[str, Any]] = []
        for i, (c_id, score, corners) in enumerate(zip(cls_arr, conf_arr, corners_arr)):
            c_id_int = int(c_id)
            score_float = float(score)
            if score_float < conf_threshold:
                continue
            if allowed_classes is not None and c_id_int not in allowed_classes:
                continue

            boxes.append({
                "id": f"box_{len(boxes) + 1}",
                "class_id": c_id_int,
                "class_name": OBB_CLASS_NAMES.get(c_id_int, f"cls_{c_id_int}"),
                "corners": corners.tolist(),
                "conf": round(score_float, 4),
            })
        all_results.append(boxes)

    return all_results


def detect_brackets(
    image: Union[np.ndarray, Image.Image, str, Path],
    conf_threshold: float = 0.18,
) -> List[Dict[str, Any]]:
    """
    Single-image bracket target detection (l_bracket, r_bracket, bracket_sub).
    """
    return detect_obbs(image, conf_threshold=conf_threshold, classes=[1, 2, 3])


def detect_brackets_batch(
    images: List[Union[np.ndarray, Image.Image, str, Path]],
    conf_threshold: float = 0.18,
) -> List[List[Dict[str, Any]]]:
    """
    Batch image bracket target detection (l_bracket, r_bracket, bracket_sub).
    """
    return detect_obbs_batch(images, conf_threshold=conf_threshold, classes=[1, 2, 3])

