"""Geometry and polygon algorithm utility module.

Contains polygon area calculation, Sutherland-Hodgman clipping, IoU/containment, and cropping/masking.
"""

from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import cv2
import numpy as np


def polygon_area(corners: np.ndarray) -> float:
    """Calculate polygon absolute area using the Shoelace formula."""
    x, y = corners[:, 0], corners[:, 1]
    return 0.5 * float(abs(sum(x * np.roll(y, 1) - y * np.roll(x, 1))))


def signed_area(corners: np.ndarray) -> float:
    """Calculate signed polygon area."""
    x, y = corners[:, 0], corners[:, 1]
    return 0.5 * float(sum(x * np.roll(y, 1) - y * np.roll(x, 1)))


def ensure_cw(corners: np.ndarray) -> np.ndarray:
    """Ensure polygon vertices are ordered clockwise."""
    if signed_area(corners) > 0.0:
        return corners[::-1].copy()
    return corners


def left_of(pt, e1, edge) -> bool:
    """Determine whether point pt is to the left of directed segment (e1 -> e1+edge)."""
    return (edge[0] * (pt[1] - e1[1]) - edge[1] * (pt[0] - e1[0])) >= -1e-12


def line_intersect(p1, p2, e1, e2) -> List[float]:
    """Compute intersection point between two line segments / rays."""
    x1, y1 = p1; x2, y2 = p2; x3, y3 = e1; x4, y4 = e2
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-12:
        return [float(p1[0]), float(p1[1])]
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
    return [float(x1 + t * (x2 - x1)), float(y1 + t * (y2 - y1))]


def point_to_segment_dist(
    pt: Sequence[Union[int, float]],
    s1: Sequence[Union[int, float]],
    s2: Sequence[Union[int, float]],
) -> float:
    """Calculate minimum Euclidean distance from a 2D point to a line segment."""
    px, py = float(pt[0]), float(pt[1])
    x1, y1 = float(s1[0]), float(s1[1])
    x2, y2 = float(s2[0]), float(s2[1])
    dx, dy = x2 - x1, y2 - y1
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-12:
        return float(np.hypot(px - x1, py - y1))
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg_len_sq))
    return float(np.hypot(px - (x1 + t * dx), py - (y1 + t * dy)))


def dist_segment_to_segment(
    p1: Sequence[Union[int, float]],
    p2: Sequence[Union[int, float]],
    q1: Sequence[Union[int, float]],
    q2: Sequence[Union[int, float]],
) -> float:
    """Calculate minimum Euclidean distance between two 2D line segments."""
    p1_pt, p2_pt = (float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1]))
    q1_pt, q2_pt = (float(q1[0]), float(q1[1])), (float(q2[0]), float(q2[1]))

    def _ccw(a: Tuple[float, float], b: Tuple[float, float], c: Tuple[float, float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def _on_seg(p: Tuple[float, float], a: Tuple[float, float], b: Tuple[float, float]) -> bool:
        return (min(a[0], b[0]) - 1e-9 <= p[0] <= max(a[0], b[0]) + 1e-9 and
                min(a[1], b[1]) - 1e-9 <= p[1] <= max(a[1], b[1]) + 1e-9)

    d1, d2 = _ccw(q1_pt, q2_pt, p1_pt), _ccw(q1_pt, q2_pt, p2_pt)
    d3, d4 = _ccw(p1_pt, p2_pt, q1_pt), _ccw(p1_pt, p2_pt, q2_pt)

    if (((d1 > 1e-9 and d2 < -1e-9) or (d1 < -1e-9 and d2 > 1e-9)) and
            ((d3 > 1e-9 and d4 < -1e-9) or (d3 < -1e-9 and d4 > 1e-9))):
        return 0.0

    if ((abs(d1) <= 1e-9 and _on_seg(p1_pt, q1_pt, q2_pt)) or
            (abs(d2) <= 1e-9 and _on_seg(p2_pt, q1_pt, q2_pt)) or
            (abs(d3) <= 1e-9 and _on_seg(q1_pt, p1_pt, p2_pt)) or
            (abs(d4) <= 1e-9 and _on_seg(q2_pt, p1_pt, p2_pt))):
        return 0.0

    return min(
        point_to_segment_dist(p1_pt, q1_pt, q2_pt),
        point_to_segment_dist(p2_pt, q1_pt, q2_pt),
        point_to_segment_dist(q1_pt, p1_pt, p2_pt),
        point_to_segment_dist(q2_pt, p1_pt, p2_pt),
    )


def sutherland_hodgman(subject: np.ndarray, clip: np.ndarray) -> np.ndarray:
    """Compute polygon intersection via Sutherland-Hodgman clipping algorithm."""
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
    """Calculate Intersection over Union (IoU) of two convex polygons or OBBs."""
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
    """Calculate overlap containment between two polygons: inter_area / min(area1, area2)."""
    c1, c2 = ensure_cw(corners1), ensure_cw(corners2)
    area1, area2 = polygon_area(c1), polygon_area(c2)
    if area1 <= 0.0 or area2 <= 0.0:
        return 0.0
    inter = sutherland_hodgman(c1, c2)
    if len(inter) < 3:
        return 0.0
    return float(polygon_area(inter) / min(area1, area2))


def box_iou(b1: Sequence[Union[int, float]], b2: Sequence[Union[int, float]]) -> float:
    """Calculate Intersection over Union (IoU) of two axis-aligned bounding boxes (AABB)."""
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
    """Calculate overlap containment of two AABB bounding boxes.
    mode:
      - 'min': inter_area / min(area1, area2) (smaller box containment)
      - 'b1':  inter_area / area1 (fraction of b1 inside b2)
      - 'b2':  inter_area / area2 (fraction of b2 inside b1)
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
    """Adaptive box expansion: avoid overlapping adjacent text while preserving outer chemical bonds.
    Supports expanding by fixed pixel padding (expand_px) or relative ratio (expand_ratio).
    Clamped strictly within image boundaries if w, h provided.
    """
    x1, y1, x2, y2 = [int(round(float(v))) for v in bbox[:4]]
    bw, bh = max(1, x2 - x1), max(1, y2 - y1)
    if expand_px is not None:
        pad_x = pad_y = int(expand_px)
    else:
        pad_x, pad_y = max(min_pad, int(round(bw * expand_ratio))), max(min_pad, int(round(bh * expand_ratio)))
    nx1, ny1 = max(0, x1 - pad_x), max(0, y1 - pad_y)
    nx2 = min(w, x2 + pad_x) if w is not None else x2 + pad_x
    ny2 = min(h, y2 + pad_y) if h is not None else y2 + pad_y
    return [nx1, ny1, nx2, ny2]


def is_box_inside_boxes(
    bbox: Sequence[Union[int, float]],
    target_bboxes: Sequence[Sequence[Union[int, float]]],
    min_overlap: float = 0.40,
    check_center: bool = False,
) -> bool:
    """Determine if bbox significantly falls inside any box in target_bboxes."""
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
    """Remove highly overlapping duplicate bounding boxes (NMS) and decouple adjacent boxes."""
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
    """Crop target region from image (supports polygon contour or bounding box)."""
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
    """Batch crop all target regions from a list of structures."""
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
    """Mask all detected structure regions with fill_color on original image (eliminate interference)."""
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


# Backward-compatible alias exports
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
    """Normalize bounding box to standard [x1, y1, x2, y2] coordinates."""
    coords = None
    if isinstance(box, dict):
        for keys in (("x_min", "y_min", "x_max", "y_max"), ("xmin", "ymin", "xmax", "ymax")):
            if all(k in box for k in keys):
                coords = [box[k] for k in keys]
                break
        if coords is None and isinstance(box.get("bbox"), (list, tuple)) and len(box["bbox"]) >= 4:
            coords = list(box["bbox"][:4])
    elif isinstance(box, (list, tuple)) and len(box) >= 4:
        coords = list(box[:4])

    if coords is None:
        return [0, 0, int(round(float(bounds[0]))), int(round(float(bounds[1])))] if bounds is not None else None

    if bounds is not None:
        try:
            x1, y1, x2, y2 = [int(round(float(v))) for v in coords]
            return [max(0, x1), max(0, y1), max(x1 + 1, x2), max(y1 + 1, y2)]
        except (ValueError, TypeError):
            return [0, 0, int(round(float(bounds[0]))), int(round(float(bounds[1])))]

    try:
        return [float(v) for v in coords]
    except (ValueError, TypeError):
        return None


_normalize_bbox = normalize_bbox
_normalize_box = normalize_bbox


def expand_bbox_for_crop(
    bbox: Sequence[Union[int, float]],
    image_shape: Tuple[int, int],
    ratio: float = 0.05,
    min_pad_px: int = 2,
    small_size_threshold: float = 8.0,
) -> Tuple[int, int, int, int]:
    """Expand crop bounding box (x1, y1, x2, y2) around perimeter by ratio (default 5%).
    For small dimensions (<= 8px), guarantees at least min_pad_px (default 2px).

    Args:
        bbox: (xmin, ymin, xmax, ymax)
        image_shape: (height, width)
        ratio: Expansion ratio relative to width/height (default 0.05, i.e., 5%)
        min_pad_px: Minimum absolute padding in pixels for small objects (default 2px)
        small_size_threshold: Short-edge threshold for small crops (default 8.0px)

    Returns:
        (c_xmin, c_ymin, c_xmax, c_ymax) integer coordinates clamped to image boundary.
    """
    h, w = image_shape[:2]
    xmin, ymin, xmax, ymax = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    bw = max(0.0, xmax - xmin)
    bh = max(0.0, ymax - ymin)

    # Minimum padding min_pad_px for small subscripts (short edge <= 8px)
    if min(bw, bh) <= small_size_threshold:
        pad_x = max(int(round(bw * ratio)), int(min_pad_px))
        pad_y = max(int(round(bh * ratio)), int(min_pad_px))
    else:
        pad_x = int(bw * ratio)
        pad_y = int(bh * ratio)

    c_xmin = max(0, int(np.floor(xmin - pad_x)))
    c_ymin = max(0, int(np.floor(ymin - pad_y)))
    c_xmax = min(w, int(np.ceil(xmax + pad_x)))
    c_ymax = min(h, int(np.ceil(ymax + pad_y)))
    return c_xmin, c_ymin, c_xmax, c_ymax

