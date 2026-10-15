# -*- coding: utf-8 -*-
"""通用计算机视觉与化学结构可视化绘制工具模块。

集中管理调色板、目标检测框/掩码、化学分子拓扑图、文档版面、OCR文本及 OBB 旋转框的渲染逻辑。
"""

from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from markushreco.core.utils.image_loader import ImageLoader

InputType = Union[str, np.ndarray, bytes, Path]

# 统一 64 色调色板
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


def _to_bgr(image: Union[Image.Image, np.ndarray]) -> np.ndarray:
    if isinstance(image, Image.Image):
        return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
    arr = image.copy()
    return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR) if arr.ndim == 2 else arr


def draw_polygon_overlay(image: np.ndarray, polygon: Any, color=(0, 255, 0), alpha: float = 0.5, thickness: int = 2) -> np.ndarray:
    """在图像上绘制多边形，支持半透明填充。"""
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
) -> np.ndarray:
    """绘制矩形包围盒与可选标签。"""
    canvas = _to_bgr(image)
    for i, b in enumerate(boxes):
        x1, y1, x2, y2 = [int(round(float(v))) for v in b]
        cv2.rectangle(canvas, (x1, y1), (x2, y2), color, thickness)
        if labels and i < len(labels) and labels[i]:
            cv2.putText(canvas, labels[i], (x1, max(0, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)
    return canvas


def visualize_masks(
    image: Union[Image.Image, np.ndarray],
    masks: List[np.ndarray],
    colors: Optional[List[Tuple[int, int, int]]] = None,
    alpha: float = 0.5,
) -> np.ndarray:
    """在图像上叠加二值分割掩码。"""
    canvas = _to_bgr(image)
    for i, mask in enumerate(masks):
        c = colors[i % len(colors)] if colors else PALETTE[i % len(PALETTE)]
        for ch in range(3):
            canvas[:, :, ch] = np.where(mask > 0, canvas[:, :, ch] * (1 - alpha) + c[ch] * alpha, canvas[:, :, ch])
    return canvas


def visualize_detections(image: Union[Image.Image, np.ndarray], prediction: Dict[str, Any], **kwargs) -> np.ndarray:
    """可视化通用目标检测结果 (结构、多边形、矩形与掩码)。"""
    canvas = _to_bgr(image)
    structures = prediction.get("structures") or prediction.get("boxes") or []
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


def visualize_mol_graph(image: Union[Image.Image, np.ndarray], prediction: Dict[str, Any], **kwargs) -> np.ndarray:
    """可视化化学分子图中的原子和化学键。"""
    canvas = _to_bgr(image)
    atoms = prediction.get("atoms", [])
    for b in prediction.get("bonds", []):
        u, v = b.get("endpoint_atoms", (b.get("source"), b.get("target")))
        try:
            u, v = int(u), int(v)
            if 0 <= u < len(atoms) and 0 <= v < len(atoms):
                p1 = (int(atoms[u].get("x", 0)), int(atoms[u].get("y", 0)))
                p2 = (int(atoms[v].get("x", 0)), int(atoms[v].get("y", 0)))
                cv2.line(canvas, p1, p2, (0, 150, 0), 2)
        except Exception:
            pass
    for a in atoms:
        x, y = int(a.get("x", 0)), int(a.get("y", 0))
        sym = str(a.get("atom_symbol", "C"))
        cv2.circle(canvas, (x, y), 3, (0, 0, 255), -1)
        if sym != "C":
            cv2.putText(canvas, sym, (x + 3, y - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 0, 0), 1)
    return canvas


def visualize_text_results(image: Union[Image.Image, np.ndarray], prediction: Dict[str, Any], **kwargs) -> np.ndarray:
    """可视化文本识别结果 (bbox 与识别文本)。"""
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
    """可视化文档版面分析结果。"""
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


def visualize_brackets(
    image: Union[Image.Image, np.ndarray],
    prediction: Any,
    colors: Optional[List[Tuple[int, int, int]]] = None,
    **kwargs,
) -> np.ndarray:
    """可视化括号与下标 OBB 检测结果。"""
    canvas = np.array(image.convert("RGB")).copy() if isinstance(image, Image.Image) else image.copy()
    if canvas.ndim == 2:
        canvas = cv2.cvtColor(canvas, cv2.COLOR_GRAY2RGB)
    colors = colors or [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    alpha, thickness, draw_label = kwargs.get("alpha", 0.35), kwargs.get("thickness", 0), kwargs.get("draw_label", False)

    for result in (prediction if isinstance(prediction, list) else [prediction]):
        if getattr(result, "obb", None) is None:
            continue
        obb = result.obb
        for i, corners in enumerate(obb.xyxyxyxy):
            if len(corners) == 0:
                continue
            cls_idx = int(obb.cls[i])
            c = colors[cls_idx % len(colors)]
            pts = corners.cpu().numpy().round().astype(np.int32).reshape((-1, 1, 2))
            if 0 < alpha <= 1.0:
                overlay = canvas.copy()
                cv2.fillPoly(overlay, [pts], c)
                cv2.addWeighted(overlay, alpha, canvas, 1 - alpha, 0, canvas)
            if thickness > 0:
                cv2.polylines(canvas, [pts], isClosed=True, color=c, thickness=thickness)
            if draw_label and hasattr(obb, "conf") and obb.conf is not None:
                lbl = f"{result.names.get(cls_idx, str(cls_idx)) if hasattr(result, 'names') else str(cls_idx)} {float(obb.conf[i]):.2f}"
                x1, y1 = int(corners[0][0]), int(corners[0][1])
                (tw, th), bl = cv2.getTextSize(lbl, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
                cv2.rectangle(canvas, (x1, y1 - th - bl), (x1 + tw, y1), c, -1)
                cv2.putText(canvas, lbl, (x1, y1 - bl), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    return canvas


def visualize_attach(image: Union[Image.Image, np.ndarray], prediction: Any, **kwargs) -> np.ndarray:
    """可视化连接点检测结果。"""
    canvas = np.array(image.convert("RGB")).copy() if isinstance(image, Image.Image) else image.copy()
    if canvas.ndim == 2:
        canvas = cv2.cvtColor(canvas, cv2.COLOR_GRAY2RGB)
    color, thickness = kwargs.get("color", (0, 255, 0)), kwargs.get("thickness", 2)
    names = ["attach", "cut", "star"]
    for det in (prediction or []):
        pts = det.get("polygon")
        if not pts:
            continue
        cid = det.get("class_id", -1)
        name = names[cid] if 0 <= cid < len(names) else str(cid)
        label = f"{name} {det.get('confidence', 0.0):.2f}"
        pts_np = np.array(pts, dtype=np.int32)
        cv2.polylines(canvas, [pts_np], isClosed=True, color=color, thickness=thickness)
        cv2.putText(canvas, label, tuple(pts_np[0]), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 0, 0), 1)
    return canvas


def visualize_text(image: Union[Image.Image, np.ndarray], prediction: Any, **kwargs) -> np.ndarray:
    """可视化文本 OBB 检测结果。"""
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
    """可视化结合目标检测与实例分割的结果 (兼容历史接口)。"""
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
]
