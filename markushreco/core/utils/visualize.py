# -*- coding: utf-8 -*-
"""Computer Vision and Chemical Structure Visualization Module.

Manages palettes, bounding boxes, molecular topology, document layout, OCR, and OBB rendering.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import cv2
import numpy as np
from PIL import Image

from markushreco.core.utils.mol_visualizer import (
    BOND_COLORS_BGR,
    ELEMENT_COLORS_BGR,
    _BOND_COLORS_BGR,
    _ELEMENT_COLORS_BGR,
    _to_bgr,
    visualize_mol_graph,
)

InputType = Union[str, np.ndarray, bytes, Path]

# Unified 64-color palette
PALETTE = [
    [128, 0, 0], [0, 128, 0], [128, 128, 0], [0, 0, 128], [128, 0, 128],
    [0, 128, 128], [128, 128, 128], [64, 0, 0], [192, 0, 0], [64, 128, 0],
    [192, 128, 0], [64, 0, 128], [192, 0, 128], [64, 128, 128], [192, 128, 128],
    [0, 64, 0], [128, 64, 0], [0, 192, 0], [128, 192, 0], [0, 64, 128],
    [128, 64, 128], [0, 192, 128], [128, 192, 128], [64, 64, 0], [192, 64, 0],
    [64, 192, 0], [192, 192, 0], [64, 64, 128], [192, 64, 128], [64, 192, 128],
    [192, 192, 128], [0, 0, 64], [128, 0, 64], [0, 128, 64], [128, 128, 64],
    [0, 0, 192], [128, 0, 192], [0, 128, 192], [128, 128, 192], [64, 0, 64],
    [192, 0, 64], [64, 128, 64], [192, 128, 64], [64, 0, 192], [192, 0, 192],
    [64, 128, 192], [192, 128, 192], [0, 64, 64], [128, 64, 64], [0, 192, 64],
    [128, 192, 64], [0, 64, 192], [128, 64, 192], [0, 192, 192], [128, 192, 192],
    [64, 64, 64], [192, 64, 64], [64, 192, 64], [192, 192, 64], [64, 64, 192],
    [192, 64, 192], [64, 192, 192], [192, 192, 192],
]
_PALETTE = PALETTE


def draw_polygon_overlay(image: np.ndarray, polygon: Any, color=(0, 255, 0), alpha: float = 0.5, thickness: int = 2) -> np.ndarray:
    """Draw polygons on image with optional semi-transparent alpha fill."""
    overlay = image.copy()
    output = image.copy()
    pts = np.array(polygon, dtype=np.float64).round().astype(np.int32).reshape((-1, 1, 2))
    if alpha < 1.0:
        cv2.fillPoly(overlay, [pts], color)
        cv2.addWeighted(overlay, alpha, output, 1 - alpha, 0, output)
    cv2.polylines(output, [pts], isClosed=True, color=color, thickness=thickness)
    return output


_draw_polygon_overlay = draw_polygon_overlay


def visualize_boxes(
    image: Union[Image.Image, np.ndarray],
    boxes: List[Any],
    labels: Optional[List[str]] = None,
    color: Tuple[int, int, int] = (0, 255, 0),
    thickness: int = 2,
    alpha: float = 0.0,
) -> np.ndarray:
    """Draw bounding box with optional text label and semi-transparent fill."""
    canvas = _to_bgr(image)
    overlay = canvas.copy() if alpha > 0 else None
    for i, raw_box in enumerate(boxes):
        box = raw_box
        lbl = None
        if isinstance(box, dict):
            lbl = box.get("label") or box.get("category") or (f"MOL_{box['id']:02d}" if "id" in box else None)
            box = box.get("bbox", [])
        if hasattr(box, "tolist"):
            box = box.tolist()
        if not hasattr(box, "__len__") or len(box) < 4:
            continue
        x1, y1, x2, y2 = [int(round(float(v))) for v in box[:4]]
        if overlay is not None:
            cv2.rectangle(overlay, (x1, y1), (x2, y2), color, -1)
        cv2.rectangle(canvas, (x1, y1), (x2, y2), color, thickness)
        if labels and i < len(labels):
            lbl = str(labels[i])
        elif lbl is not None:
            lbl = str(lbl)
        if lbl:
            (tw, th), bl = cv2.getTextSize(lbl, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            cv2.rectangle(canvas, (x1, max(0, y1 - th - 4)), (x1 + tw + 2, y1), color, -1)
            cv2.putText(canvas, lbl, (x1 + 1, max(th, y1 - 2)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1)
    if overlay is not None and alpha > 0:
        cv2.addWeighted(overlay, alpha, canvas, 1 - alpha, 0, canvas)
    return canvas


def visualize_masks(
    image: Union[Image.Image, np.ndarray],
    masks: List[np.ndarray],
    alpha: float = 0.4,
    colors: Optional[List[Tuple[int, int, int]]] = None,
) -> np.ndarray:
    """Overlay multi-channel binary masks on image."""
    canvas = _to_bgr(image)
    h, w = canvas.shape[:2]
    colors = colors or [tuple(c) for c in PALETTE]
    for i, m in enumerate(masks):
        mask_arr = np.asarray(m, dtype=bool)
        if mask_arr.shape != (h, w):
            continue
        c = colors[i % len(colors)]
        for ch in range(3):
            canvas[:, :, ch] = np.where(mask_arr, canvas[:, :, ch] * (1 - alpha) + c[ch] * alpha, canvas[:, :, ch])
    return canvas


def visualize_detections(image: Union[Image.Image, np.ndarray], detections: Union[Dict[str, Any], List[Dict[str, Any]]], **kwargs: Any) -> np.ndarray:
    """Unified renderer for detection results containing polygons, bboxes, and masks."""
    canvas = _to_bgr(image)
    if isinstance(detections, dict):
        structures = detections.get("structures") or detections.get("boxes") or []
    elif isinstance(detections, list):
        structures = detections
    else:
        structures = []
    for i, struct in enumerate(structures):
        color = PALETTE[i % len(PALETTE)]
        poly = struct.get("polygon")
        if poly and len(poly) >= 3:
            pts = np.asarray(poly, dtype=np.int32)
            cv2.polylines(canvas, [pts], isClosed=True, color=color, thickness=2)
        elif "bbox" in struct and struct["bbox"] is not None:
            x1, y1, x2, y2 = [int(round(float(v))) for v in struct["bbox"]]
            cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
        elif "mask" in struct and struct["mask"] is not None and getattr(struct["mask"], "any", lambda: False)():
            mask = struct["mask"]
            for c in range(3):
                canvas[:, :, c] = np.where(mask > 0, canvas[:, :, c] * 0.5 + color[c] * 0.5, canvas[:, :, c])
    return canvas


def visualize_text_results(image: Union[Image.Image, np.ndarray], prediction: Dict[str, Any], **kwargs) -> np.ndarray:
    """Visualize text recognition results (bboxes and recognized text)."""
    canvas = _to_bgr(image)
    for item in (prediction or {}).get("parsing_res_list", []):
        bbox, content = item.get("bbox"), item.get("content", "")
        if bbox and len(bbox) == 4:
            xmin, ymin, xmax, ymax = [int(v) for v in bbox]
            cv2.rectangle(canvas, (xmin, ymin), (xmax, ymax), (0, 255, 0), 1)
            if content:
                cv2.putText(canvas, content, (xmin, max(0, ymin - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)
    return canvas


def visualize_doc_layout(image: Union[Image.Image, np.ndarray], prediction: Dict[str, Any], **kwargs) -> np.ndarray:
    """Visualize document layout analysis results."""
    img_vis = np.array(image.convert("RGB")) if isinstance(image, Image.Image) else image.copy()
    cmap = {
        "doc_title": (255, 0, 0), "text": (0, 0, 255), "image": (0, 128, 0),
        "paragraph_title": (255, 165, 0), "vision_footnote": (128, 0, 128), "table": (0, 165, 255),
    }
    for item in (prediction or {}).get("parsing_res_list", []):
        bbox = item.get("bbox")
        if not bbox or len(bbox) != 4 or (bbox[0] == bbox[2] and bbox[1] == bbox[3]):
            continue
        xmin, ymin, xmax, ymax = [int(v) for v in bbox]
        color = cmap.get(item.get("label", "unknown"), (0, 255, 255))
        cv2.rectangle(img_vis, (xmin, ymin), (xmax, ymax), color, 2)
        lbl = item.get("label", "unknown")
        (tw, th), bl = cv2.getTextSize(lbl, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 1)
        cv2.rectangle(img_vis, (xmin, max(0, ymin - th - 10)), (xmin + tw + 4, ymin), color, -1)
        cv2.putText(img_vis, lbl, (xmin + 2, max(0, ymin - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
    return img_vis


PAIR_BRACKET_COLORS = [
    (235, 180, 0),    # Cyan
    (80, 200, 120),   # Emerald
    (0, 150, 255),    # Amber
    (210, 80, 220),   # Magenta
    (0, 215, 255),    # Gold
    (180, 130, 70),   # Slate
]
UNPAIRED_BRACKET_COLOR = (160, 160, 160)


def visualize_brackets(
    image: Union[Image.Image, np.ndarray],
    prediction: Any,
    colors: Optional[List[Tuple[int, int, int]]] = None,
    pair_info: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> np.ndarray:
    """Visualize bracket and subscript OBB detection results.
    
    Renders anti-aliased outlines with translucent fill, eliminating text labels that occlude bonds;
    pairs sharing repeat units use distinct matching colors.
    """
    canvas = np.array(image.convert("RGB")).copy() if isinstance(image, Image.Image) else image.copy()
    if canvas.ndim == 2:
        canvas = cv2.cvtColor(canvas, cv2.COLOR_GRAY2RGB)
    
    alpha = kwargs.get("alpha", 0.22)
    thickness = kwargs.get("thickness", 2)
    draw_label = kwargs.get("draw_label", False)
    
    # Build pairing mapping (detection_index -> color)
    idx_to_color: Dict[int, Tuple[int, int, int]] = {}
    if pair_info is None and prediction is not None:
        try:
            from markushreco.chemistry.variations.bracket_matching import pair_brackets
            pair_info, _ = pair_brackets(prediction)
        except Exception:
            pair_info = {}

    if pair_info:
        for p_idx, (p_name, p_data) in enumerate(pair_info.items()):
            p_col = PAIR_BRACKET_COLORS[p_idx % len(PAIR_BRACKET_COLORS)]
            left_item = p_data.get("left")
            if isinstance(left_item, dict) and "index" in left_item:
                idx_to_color[left_item["index"]] = p_col
            right_item = p_data.get("right")
            if isinstance(right_item, dict) and "index" in right_item:
                idx_to_color[right_item["index"]] = p_col
            for sub_item in p_data.get("subscripts") or []:
                if isinstance(sub_item, dict) and "index" in sub_item:
                    idx_to_color[sub_item["index"]] = p_col

    default_colors = colors or [(255, 0, 0), (0, 255, 0), (0, 0, 255)]

    for result in (prediction if isinstance(prediction, list) else [prediction]):
        if getattr(result, "obb", None) is None:
            continue
        obb = result.obb
        for i, corners in enumerate(obb.xyxyxyxy):
            if len(corners) == 0:
                continue
            cls_idx = int(obb.cls[i])
            if idx_to_color:
                c = idx_to_color.get(i, UNPAIRED_BRACKET_COLOR)
            else:
                c = default_colors[cls_idx % len(default_colors)]

            pts = corners.cpu().numpy().round().astype(np.int32).reshape((-1, 1, 2))
            if 0 < alpha <= 1.0:
                overlay = canvas.copy()
                cv2.fillPoly(overlay, [pts], c)
                cv2.addWeighted(overlay, alpha, canvas, 1 - alpha, 0, canvas)
            if thickness > 0:
                cv2.polylines(canvas, [pts], isClosed=True, color=c, thickness=thickness, lineType=cv2.LINE_AA)
            if draw_label and hasattr(obb, "conf") and obb.conf is not None:
                lbl = f"{result.names.get(cls_idx, str(cls_idx)) if hasattr(result, 'names') else str(cls_idx)} {float(obb.conf[i]):.2f}"
                x1, y1 = int(corners[0][0]), int(corners[0][1])
                (tw, th), bl = cv2.getTextSize(lbl, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
                cv2.rectangle(canvas, (x1, y1 - th - bl), (x1 + tw, y1), c, -1)
                cv2.putText(canvas, lbl, (x1, y1 - bl), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    return canvas


def visualize_attach(image: Union[Image.Image, np.ndarray], prediction: Any, **kwargs) -> np.ndarray:
    """Visualize attachment point detections."""
    canvas = np.array(image.convert("RGB")).copy() if isinstance(image, Image.Image) else image.copy()
    if canvas.ndim == 2:
        canvas = cv2.cvtColor(canvas, cv2.COLOR_GRAY2RGB)
    color, thickness = kwargs.get("color", (0, 255, 0)), kwargs.get("thickness", 2)
    alpha = kwargs.get("alpha", 0.28)
    names = ["attach", "cut", "star"]
    for det in (prediction or []):
        pts = det.get("polygon")
        if not pts:
            continue
        cid = det.get("class_id", -1)
        name = names[cid] if 0 <= cid < len(names) else str(cid)
        label = f"{name} {det.get('confidence', 0.0):.2f}"
        pts_np = np.array(pts, dtype=np.int32)
        if 0.0 < alpha < 1.0:
            overlay = canvas.copy()
            cv2.fillPoly(overlay, [pts_np], color)
            cv2.addWeighted(overlay, alpha, canvas, 1 - alpha, 0, canvas)
        cv2.polylines(canvas, [pts_np], isClosed=True, color=color, thickness=thickness, lineType=cv2.LINE_AA)
        cv2.putText(canvas, label, tuple(pts_np[0]), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 0, 0), 1, cv2.LINE_AA)
    return canvas


def visualize_text(image: Union[Image.Image, np.ndarray], prediction: Any, **kwargs) -> np.ndarray:
    """Visualize text OBB detections."""
    canvas = np.array(image.convert("RGB")).copy() if isinstance(image, Image.Image) else image.copy()
    color, alpha, thickness, draw_label = kwargs.get("color", (0, 255, 0)), kwargs.get("alpha", 0.4), kwargs.get("thickness", 2), kwargs.get("draw_label", True)
    for result in (prediction if isinstance(prediction, list) else [prediction]):
        if getattr(result, "obb", None) is None:
            continue
        obb = result.obb
        for i, corners in enumerate(obb.xyxyxyxy):
            if len(corners) == 0:
                continue
            pts = corners.cpu().numpy().round().astype(np.int32).reshape((-1, 1, 2))
            if alpha < 1.0:
                overlay = canvas.copy()
                cv2.fillPoly(overlay, [pts], color)
                cv2.addWeighted(overlay, alpha, canvas, 1 - alpha, 0, canvas)
            cv2.polylines(canvas, [pts], isClosed=True, color=color, thickness=thickness)
            if draw_label and hasattr(obb, "conf") and obb.conf is not None:
                lbl = f"{result.names.get(int(obb.cls[i]), 'text') if hasattr(result, 'names') else 'text'} {float(obb.conf[i]):.2f}"
                x1, y1 = int(corners[0][0]), int(corners[0][1])
                (tw, th), bl = cv2.getTextSize(lbl, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
                cv2.rectangle(canvas, (x1, y1 - th - bl), (x1 + tw, y1), color, -1)
                cv2.putText(canvas, lbl, (x1, y1 - bl), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1)
    return canvas


def visualize_detection_segmentation(image, result):
    """Visualize combined object detection and instance segmentation results."""
    structures = result.mol_res.get('structures', [])
    for struct in structures:
        color = (173, 112, 147) if struct['is_candidate'] else (155, 108, 219)
        for c in range(3):
            image[:, :, c] = np.where(
                struct['mask'] == True,
                image[:, :, c] * 0.5 + color[c] * 0.5,
                image[:, :, c]
            )
        for cut in struct.get('cut_det', []):
            image = _draw_polygon_overlay(image, cut['polygon'], (35, 23, 253), alpha=0, thickness=1)

    table_box = result.table_res.get('table_box', {})
    if table_box:
        image = _draw_polygon_overlay(image, table_box['polygon'], (245, 219, 159), alpha=0.1)

    text_lines = result.text_res.get('text_lines', [])
    if text_lines:
        for text_line in text_lines:
            image = _draw_polygon_overlay(image, text_line.polygon, (95, 202, 253), thickness=1)

    return image


__all__ = [
    "PALETTE",
    "_PALETTE",
    "draw_polygon_overlay",
    "_draw_polygon_overlay",
    "visualize_boxes",
    "visualize_masks",
    "visualize_detections",
    "visualize_mol_graph",
    "visualize_text_results",
    "visualize_doc_layout",
    "visualize_brackets",
    "visualize_attach",
    "visualize_text",
    "visualize_detection_segmentation",
    "BOND_COLORS_BGR",
    "ELEMENT_COLORS_BGR",
    "_BOND_COLORS_BGR",
    "_ELEMENT_COLORS_BGR",
    "_to_bgr",
]
