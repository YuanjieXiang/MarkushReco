"""Substituent Text Detection, Geometric Coordinate Projection, Hit Testing, and Matching Module."""

import logging
from typing import Any, Dict, List, Tuple, Optional

import cv2
import numpy as np

logger = logging.getLogger(__name__)


def extract_text_boxes_and_crops(
    image: np.ndarray,
    det: Any,
) -> Tuple[List[Tuple[float, float, float, float]], List[np.ndarray]]:
    """Extract valid text bounding boxes (xmin, ymin, xmax, ymax) and image crops from detections."""
    if image is None or det is None:
        return [], []
    obb = getattr(det, 'obb', None)
    if obb is None or getattr(obb, 'xyxyxyxy', None) is None or len(obb.xyxyxyxy) == 0:
        return [], []

    try:
        corners_arr = obb.xyxyxyxy.cpu().numpy()
    except AttributeError:
        corners_arr = np.asarray(obb.xyxyxyxy)

    h, w = image.shape[:2]
    boxes: List[Tuple[float, float, float, float]] = []
    crops: List[np.ndarray] = []

    from markushreco.core.utils.geometry import expand_bbox_for_crop

    for corners in corners_arr:
        xs = corners[:, 0]
        ys = corners[:, 1]
        xmin = int(max(0, np.floor(xs.min())))
        ymin = int(max(0, np.floor(ys.min())))
        xmax = int(min(w, np.ceil(xs.max())))
        ymax = int(min(h, np.ceil(ys.max())))
        if xmax <= xmin or ymax <= ymin:
            continue
        c_xmin, c_ymin, c_xmax, c_ymax = expand_bbox_for_crop((xmin, ymin, xmax, ymax), (h, w), ratio=0.05, min_pad_px=2)
        crop = image[c_ymin:c_ymax, c_xmin:c_xmax]
        if crop.size == 0:
            continue
        boxes.append((float(xmin), float(ymin), float(xmax), float(ymax)))
        crops.append(crop)
    return boxes, crops


def _run_ocr(
    image: np.ndarray,
    text_detector,
    text_recognizer,
    return_det: bool = False,
) -> Any:
    """Execute two-stage OCR detection and recognition pipeline."""
    if image is None:
        return ([], None) if return_det else []
    try:
        if image.ndim == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        elif image.shape[2] == 4:
            image = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
        elif image.shape[2] == 1:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        det_results = text_detector.predict([image])
    except Exception as e:
        logger.warning("text_detector.predict failed: %s", e)
        return ([], None) if return_det else []

    if not det_results:
        return ([], None) if return_det else []

    det = det_results[0]
    boxes, crops = extract_text_boxes_and_crops(image, det)
    if not crops:
        return ([], det) if return_det else []

    try:
        rec_results = text_recognizer.predict(crops)
    except Exception as e:
        logger.warning("text_recognizer.predict failed: %s", e)
        return ([], det) if return_det else []

    out: List[Tuple[Tuple[float, float, float, float], str]] = []
    for bbox, rec in zip(boxes, rec_results or []):
        parsing_list = (rec or {}).get('parsing_res_list', []) if isinstance(rec, dict) else []
        content = str(parsing_list[0].get('content', '') or '') if parsing_list else ''
        out.append((bbox, content))
    return (out, det) if return_det else out


def _atoms_inside_box(
    atom_pixels: List[Tuple[float, float]],
    bbox: Tuple[float, float, float, float],
    margin_px: float = 0.0,
) -> List[int]:
    xmin, ymin, xmax, ymax = bbox
    if margin_px > 0.0:
        xmin -= margin_px
        ymin -= margin_px
        xmax += margin_px
        ymax += margin_px
    return [i for i, (px, py) in enumerate(atom_pixels) if xmin <= px <= xmax and ymin <= py <= ymax]


def _expand_box(
    bbox: Tuple[float, float, float, float],
    short_side_ratio: float,
    img_w: int,
    img_h: int,
) -> Tuple[float, float, float, float]:
    xmin, ymin, xmax, ymax = bbox
    expand = min(xmax - xmin, ymax - ymin) * short_side_ratio
    return (
        max(0.0, xmin - expand),
        max(0.0, ymin - expand),
        min(float(img_w), xmax + expand),
        min(float(img_h), ymax + expand),
    )


def _compute_atom_degrees(
    atoms: List[Dict[str, Any]],
    bonds: List[Dict[str, Any]],
) -> List[int]:
    n = len(atoms)
    deg = [0] * n
    for b in bonds:
        ep = b.get("endpoint_atoms")
        if ep is None:
            continue
        u, v = int(ep[0]), int(ep[1])
        if 0 <= u < n:
            deg[u] += 1
        if 0 <= v < n:
            deg[v] += 1
    return deg


def _in_same_component(adj_list: Dict[int, List[int]], u: int, v: int) -> bool:
    """BFS check if two nodes in molecular graph belong to the same connected component."""
    if u == v:
        return True
    visited, q = {u}, [u]
    while q:
        curr = q.pop(0)
        if curr == v:
            return True
        for nbr in adj_list.get(curr, []):
            if nbr not in visited:
                visited.add(nbr)
                q.append(nbr)
    return False


def _find_endpoint_candidate(
    bbox: Tuple[float, float, float, float],
    atom_pixels: List[Tuple[float, float]],
    atoms: List[Dict[str, Any]],
    atom_degrees: List[int],
    filtered_text: str,
    img_w: int,
    img_h: int,
) -> Optional[int]:
    """Expand short edge by 100% to locate nearest candidate terminal atom (degree=1) when no atoms lie inside box."""
    expanded_bbox = _expand_box(bbox, 1.0, img_w, img_h)
    nearby_indices = _atoms_inside_box(atom_pixels, expanded_bbox)
    candidate_indices = [
        i for i in nearby_indices
        if atoms[i].get('atom_symbol', '').strip('[]').strip() != 'C'
        or (filtered_text == "*" and atom_degrees[i] == 1)
    ]
    if len(candidate_indices) == 1:
        return candidate_indices[0]
    return None


def _ensure_bgr(img: np.ndarray) -> np.ndarray:
    if img is None:
        return np.zeros((1, 1, 3), dtype=np.uint8)
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.ndim == 3 and img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return img


def _put_label(
    img: np.ndarray,
    text: str,
    top_left: Tuple[int, int],
    color: Tuple[int, int, int],
) -> None:
    x, y = top_left
    font, scale, thickness = cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1
    (tw, th), baseline = cv2.getTextSize(text, font, scale, thickness)
    ty_top = max(0, y - th - baseline - 2)
    cv2.rectangle(
        img,
        (x, ty_top),
        (min(img.shape[1] - 1, x + tw + 2), ty_top + th + baseline + 2),
        color,
        -1,
    )
    cv2.putText(
        img,
        text,
        (x + 1, ty_top + th + 1),
        font,
        scale,
        (255, 255, 255),
        thickness,
        cv2.LINE_AA,
    )
