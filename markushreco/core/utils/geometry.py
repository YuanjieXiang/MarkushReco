"""几何与多边形算法工具模块。

包含多边形面积、Sutherland-Hodgman 求交、IoU / 包含度计算、区域裁剪与擦除。
"""

from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import cv2
import numpy as np


def polygon_area(corners: np.ndarray) -> float:
    """计算多边形绝对面积 (Shoelace 算法)。"""
    x, y = corners[:, 0], corners[:, 1]
    return 0.5 * float(abs(sum(x * np.roll(y, 1) - y * np.roll(x, 1))))


def signed_area(corners: np.ndarray) -> float:
    """计算多边形有向面积。"""
    x, y = corners[:, 0], corners[:, 1]
    return 0.5 * float(sum(x * np.roll(y, 1) - y * np.roll(x, 1)))


def ensure_cw(corners: np.ndarray) -> np.ndarray:
    """确保多边形顶点为顺时针排列。"""
    if signed_area(corners) > 0.0:
        return corners[::-1].copy()
    return corners


def left_of(pt, e1, edge) -> bool:
    """判断点 pt 是否在有向线段 (e1 -> e1+edge) 的左侧。"""
    return (edge[0] * (pt[1] - e1[1]) - edge[1] * (pt[0] - e1[0])) >= -1e-12


def line_intersect(p1, p2, e1, e2) -> List[float]:
    """计算两线段/直线相交交点坐标。"""
    x1, y1 = p1; x2, y2 = p2; x3, y3 = e1; x4, y4 = e2
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-12:
        return [float(p1[0]), float(p1[1])]
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
    return [float(x1 + t * (x2 - x1)), float(y1 + t * (y2 - y1))]


def sutherland_hodgman(subject: np.ndarray, clip: np.ndarray) -> np.ndarray:
    """Sutherland-Hodgman 多边形裁剪算法求交集多边形。"""
    output = subject.tolist()
    clip_list = clip.tolist()
    n = len(clip_list)
    for i in range(n):
        if not output:
            return np.empty((0, 2), dtype=np.float64)
        e1 = clip_list[i]
        e2 = clip_list[(i + 1) % n]
        edge = (float(e2[0] - e1[0]), float(e2[1] - e1[1]))
        input_list = output
        output = []
        for j, cur in enumerate(input_list):
            prev = input_list[j - 1]
            cur_inside = left_of(cur, e1, edge)
            prev_inside = left_of(prev, e1, edge)
            if cur_inside:
                if not prev_inside:
                    output.append(line_intersect(prev, cur, e1, e2))
                output.append(cur)
            elif prev_inside:
                output.append(line_intersect(prev, cur, e1, e2))
    if not output:
        return np.empty((0, 2), dtype=np.float64)
    return np.array(output, dtype=np.float64)


def polygon_iou(corners1: np.ndarray, corners2: np.ndarray) -> float:
    """计算两凸多边形或 OBB 的交并比 (IoU)。"""
    c1, c2 = ensure_cw(corners1), ensure_cw(corners2)
    area1, area2 = polygon_area(c1), polygon_area(c2)
    if area1 <= 0.0 or area2 <= 0.0:
        return 0.0
    inter = sutherland_hodgman(c1, c2)
    if len(inter) < 3:
        return 0.0
    inter_area = polygon_area(inter)
    union = area1 + area2 - inter_area
    return float(inter_area / union) if union > 0.0 else 0.0


def polygon_containment(corners1: np.ndarray, corners2: np.ndarray) -> float:
    """计算两多边形的重叠包含度 (inter_area / min(area1, area2))。"""
    c1, c2 = ensure_cw(corners1), ensure_cw(corners2)
    area1, area2 = polygon_area(c1), polygon_area(c2)
    if area1 <= 0.0 or area2 <= 0.0:
        return 0.0
    inter = sutherland_hodgman(c1, c2)
    if len(inter) < 3:
        return 0.0
    return float(polygon_area(inter) / min(area1, area2))


def box_iou(b1: Sequence[Union[int, float]], b2: Sequence[Union[int, float]]) -> float:
    """计算两个轴对齐边界框 (AABB) [x1, y1, x2, y2] 的交并比 (IoU)。"""
    if not b1 or not b2 or len(b1) < 4 or len(b2) < 4:
        return 0.0
    ix1, iy1 = max(float(b1[0]), float(b2[0])), max(float(b1[1]), float(b2[1]))
    ix2, iy2 = min(float(b1[2]), float(b2[2])), min(float(b1[3]), float(b2[3]))
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    a1 = max(0.0, float(b1[2]) - float(b1[0])) * max(0.0, float(b1[3]) - float(b1[1]))
    a2 = max(0.0, float(b2[2]) - float(b2[0])) * max(0.0, float(b2[3]) - float(b2[1]))
    union = a1 + a2 - inter
    return float(inter / union) if union > 0.0 else 0.0


def box_containment(
    b1: Sequence[Union[int, float]],
    b2: Sequence[Union[int, float]],
    mode: str = "min",
) -> float:
    """计算两 AABB 边界框的重叠包含度。
    mode:
      - 'min': inter_area / min(area1, area2) (判定较小框被包含程度)
      - 'b1':  inter_area / area1 (判定 b1 被 b2 包含程度)
      - 'b2':  inter_area / area2 (判定 b2 被 b1 包含程度)
    """
    if not b1 or not b2 or len(b1) < 4 or len(b2) < 4:
        return 0.0
    ix1, iy1 = max(float(b1[0]), float(b2[0])), max(float(b1[1]), float(b2[1]))
    ix2, iy2 = min(float(b1[2]), float(b2[2])), min(float(b1[3]), float(b2[3]))
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    a1 = max(1e-6, (float(b1[2]) - float(b1[0])) * (float(b1[3]) - float(b1[1])))
    a2 = max(1e-6, (float(b2[2]) - float(b2[0])) * (float(b2[3]) - float(b2[1])))
    if mode == "b1":
        return float(inter / a1)
    elif mode == "b2":
        return float(inter / a2)
    return float(inter / min(a1, a2))


def expand_bbox(
    bbox: Sequence[Union[int, float]],
    w: Optional[int] = None,
    h: Optional[int] = None,
    expand_ratio: float = 0.035,
    min_pad: int = 4,
    expand_px: Optional[int] = None,
) -> List[int]:
    """边界自适应外扩：防止外延到其它文本，同时避免切断外缘化学键。
    支持通过 expand_px 指定固定像素外扩，或通过 expand_ratio 指定比例外扩。
    若传入 w, h 则严格限制在图像边界内。
    """
    x1, y1, x2, y2 = [int(round(float(v))) for v in bbox[:4]]
    bw = max(1, x2 - x1)
    bh = max(1, y2 - y1)
    if expand_px is not None:
        pad_x = pad_y = int(expand_px)
    else:
        pad_x = max(min_pad, int(round(bw * expand_ratio)))
        pad_y = max(min_pad, int(round(bh * expand_ratio)))
    nx1 = max(0, x1 - pad_x)
    ny1 = max(0, y1 - pad_y)
    nx2 = min(w, x2 + pad_x) if w is not None else x2 + pad_x
    ny2 = min(h, y2 + pad_y) if h is not None else y2 + pad_y
    return [nx1, ny1, nx2, ny2]


def is_box_inside_boxes(
    bbox: Sequence[Union[int, float]],
    target_bboxes: Sequence[Sequence[Union[int, float]]],
    min_overlap: float = 0.40,
    check_center: bool = False,
) -> bool:
    """判定 bbox 是否显著落在 target_bboxes 集合中的任意一个框内。"""
    if not target_bboxes or len(bbox) < 4:
        return False
    tx1, ty1, tx2, ty2 = [float(v) for v in bbox[:4]]
    t_area = max(1e-6, (tx2 - tx1) * (ty2 - ty1))
    tcx, tcy = (tx1 + tx2) / 2.0, (ty1 + ty2) / 2.0
    for target in target_bboxes:
        if len(target) < 4:
            continue
        mx1, my1, mx2, my2 = [float(v) for v in target[:4]]
        if check_center and (mx1 <= tcx <= mx2 and my1 <= tcy <= my2):
            return True
        ix1, iy1 = max(tx1, mx1), max(ty1, my1)
        ix2, iy2 = min(tx2, mx2), min(ty2, my2)
        if ix2 > ix1 and iy2 > iy1:
            inter = (ix2 - ix1) * (iy2 - iy1)
            if (inter / t_area) >= min_overlap:
                return True
    return False


def dedup_boxes(
    boxes: List[Dict[str, Any]],
    iou_thresh: float = 0.55,
    containment_thresh: float = 0.85,
) -> List[Dict[str, Any]]:
    """去除重叠度过高的重复检测框 (NMS 去重) 并智能解离相邻融合框。"""
    if len(boxes) <= 1:
        return boxes
    sorted_boxes = sorted(boxes, key=lambda b: float(b.get("score", 1.0)), reverse=True)
    kept: List[Dict[str, Any]] = []
    for b in sorted_boxes:
        dup = False
        bx = b["bbox"]
        for k in kept:
            kx = k["bbox"]
            iou = box_iou(bx, kx)
            containment = box_containment(bx, kx, mode="min")
            if iou >= iou_thresh or containment >= containment_thresh:
                dup = True
                break
            inter_w = min(bx[2], kx[2]) - max(bx[0], kx[0])
            bw = bx[2] - bx[0]
            kw = kx[2] - kx[0]
            if containment >= 0.35 and inter_w > 0 and (inter_w / float(min(bw, kw))) >= 0.35:
                if bw > 1.3 * kw:
                    if bx[0] < kx[0] and bx[2] > kx[0]:
                        bx[2] = max(bx[0] + 20, kx[0] + 4)
                        b["bbox"] = bx
                        b["polygon"] = [[bx[0], bx[1]], [bx[2], bx[1]], [bx[2], bx[3]], [bx[0], bx[3]]]
                    elif bx[0] < kx[2] and bx[2] > kx[2]:
                        bx[0] = min(bx[2] - 20, kx[2] - 4)
                        b["bbox"] = bx
                        b["polygon"] = [[bx[0], bx[1]], [bx[2], bx[1]], [bx[2], bx[3]], [bx[0], bx[3]]]
                elif kw > 1.3 * bw:
                    if kx[0] < bx[0] and kx[2] > bx[0]:
                        kx[2] = max(kx[0] + 20, bx[0] + 4)
                        k["bbox"] = kx
                        k["polygon"] = [[kx[0], kx[1]], [kx[2], kx[1]], [kx[2], kx[3]], [kx[0], kx[3]]]
        if not dup:
            kept.append(b)
    return kept


def crop_region(
    image: np.ndarray,
    polygon: Optional[List[List[int]]] = None,
    bbox: Optional[Union[List[int], Tuple[int, ...]]] = None,
    pad: int = 0,
    tight_mask: bool = False,
    fill_color: Union[int, Tuple[int, int, int]] = (255, 255, 255),
) -> np.ndarray:
    """从图像中裁剪目标区域（支持多边形轮廓或矩形包围盒）。"""
    h, w = image.shape[:2]
    pts: Optional[np.ndarray] = None
    if polygon is not None and len(polygon) >= 3:
        pts = np.asarray(polygon, dtype=np.int32)
        x_min, y_min = pts.min(axis=0)
        x_max, y_max = pts.max(axis=0)
    elif bbox is not None and len(bbox) == 4:
        x1, y1, x2, y2 = [int(round(float(v))) for v in bbox]
        x_min, y_min, x_max, y_max = x1, y1, x2, y2
        pts = np.array([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], dtype=np.int32)
    else:
        return np.empty((0, 0, image.shape[2] if image.ndim == 3 else 1), dtype=image.dtype)

    x1, y1 = max(0, int(x_min) - pad), max(0, int(y_min) - pad)
    x2, y2 = min(w, int(x_max) + pad), min(h, int(y_max) + pad)
    if x2 <= x1 or y2 <= y1:
        return np.empty((0, 0, image.shape[2] if image.ndim == 3 else 1), dtype=image.dtype)

    crop = image[y1:y2, x1:x2].copy()
    if tight_mask and pts is not None and len(pts) >= 3:
        local_pts = pts - np.array([x1, y1], dtype=np.int32)
        local_mask = np.zeros(crop.shape[:2], dtype=np.uint8)
        cv2.fillPoly(local_mask, [local_pts], 255)
        if crop.ndim == 3:
            fill_tuple = fill_color if isinstance(fill_color, tuple) else (fill_color, fill_color, fill_color)
            for c in range(crop.shape[2]):
                crop[:, :, c] = np.where(local_mask > 0, crop[:, :, c], fill_tuple[c] if len(fill_tuple) > c else 255)
        else:
            crop = np.where(local_mask > 0, crop, fill_color if isinstance(fill_color, int) else 255)
    return crop


def crop_all(
    image: np.ndarray,
    structures: List[Dict[str, Any]],
    pad: int = 0,
    tight_mask: bool = False,
    fill_color: Union[int, Tuple[int, int, int]] = (255, 255, 255),
) -> List[np.ndarray]:
    """批量裁剪结构列表中的所有目标区域。"""
    crops: List[np.ndarray] = []
    for s in structures:
        poly = s.get("polygon")
        bbox = s.get("bbox")
        if not poly and not bbox and s.get("mask") is not None and s["mask"].any():
            coords = np.where(s["mask"] > 0)
            if coords[0].size > 0 and coords[1].size > 0:
                y_min, y_max = coords[0].min(), coords[0].max() + 1
                x_min, x_max = coords[1].min(), coords[1].max() + 1
                bbox = [int(x_min), int(y_min), int(x_max), int(y_max)]
                poly = [[bbox[0], bbox[1]], [bbox[2], bbox[1]], [bbox[2], bbox[3]], [bbox[0], bbox[3]]]
        crops.append(crop_region(image, polygon=poly, bbox=bbox, pad=pad, tight_mask=tight_mask, fill_color=fill_color))
    return crops


def blank_image(
    image: np.ndarray,
    structures: List[Dict[str, Any]],
    fill_color: Union[int, Tuple[int, int, int]] = (255, 255, 255),
) -> np.ndarray:
    """在原图上将所有检测到的结构区域置为填充色（消除目标干扰）。"""
    doc_img = image.copy()
    for s in structures:
        poly = s.get("polygon")
        if poly and len(poly) >= 3:
            pts = np.asarray(poly, dtype=np.int32)
            cv2.fillPoly(doc_img, [pts], fill_color)
        elif "bbox" in s and s["bbox"] is not None:
            x1, y1, x2, y2 = [int(round(float(v))) for v in s["bbox"]]
            cv2.rectangle(doc_img, (x1, y1), (x2, y2), fill_color, -1)
        elif "mask" in s and s["mask"] is not None and s["mask"].any():
            fill_val = fill_color if image.ndim == 3 else (255 if isinstance(fill_color, tuple) else fill_color)
            doc_img[s["mask"].astype(bool)] = fill_val
    return doc_img


# 向后兼容别名导出
_polygon_area = polygon_area
_signed_area = signed_area
_ensure_cw = ensure_cw
_left_of = left_of
_line_intersect = line_intersect
_sutherland_hodgman = sutherland_hodgman
_obb_iou = polygon_iou


def normalize_bbox(
    box: Any,
    bounds: Optional[Sequence[float]] = None,
) -> Optional[List[Union[int, float]]]:
    """归一化边界框为标准 [x1, y1, x2, y2] 坐标。

    Args:
        box: 可以为 dict (包含 x_min/y_min/x_max/y_max 或 xmin/ymin/xmax/ymax 或 bbox),
             或者 sequence (长度 >= 4)。
        bounds: 可选 (width, height) 画布尺寸边界。若提供，则将结果转换为整数并保证
                [max(0, x1), max(0, y1), max(x1 + 1, x2), max(y1 + 1, y2)]，
                若 box 无效则兜底返回 [0, 0, int(w), int(h)]。
                若 bounds 为 None 且 box 无效，则返回 None。
    """
    coords = None
    if isinstance(box, dict):
        if "x_min" in box and "y_min" in box and "x_max" in box and "y_max" in box:
            coords = [box["x_min"], box["y_min"], box["x_max"], box["y_max"]]
        elif "xmin" in box and "ymin" in box and "xmax" in box and "ymax" in box:
            coords = [box["xmin"], box["ymin"], box["xmax"], box["ymax"]]
        elif "bbox" in box and isinstance(box["bbox"], (list, tuple)) and len(box["bbox"]) >= 4:
            coords = list(box["bbox"][:4])
    elif isinstance(box, (list, tuple)) and len(box) >= 4:
        coords = list(box[:4])

    if coords is None:
        if bounds is not None:
            w, h = bounds[0], bounds[1]
            return [0, 0, int(round(float(w))), int(round(float(h)))]
        return None

    if bounds is not None:
        try:
            x1, y1, x2, y2 = [int(round(float(v))) for v in coords]
            return [max(0, x1), max(0, y1), max(x1 + 1, x2), max(y1 + 1, y2)]
        except (ValueError, TypeError):
            w, h = bounds[0], bounds[1]
            return [0, 0, int(round(float(w))), int(round(float(h)))]

    try:
        return [float(v) for v in coords]
    except (ValueError, TypeError):
        return None


_normalize_bbox = normalize_bbox
_normalize_box = normalize_bbox
