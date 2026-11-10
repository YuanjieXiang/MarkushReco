"""Pure box geometry for the layout region graph.

Split out of :mod:`markushreco.vision.document.region_graph` so the graph module
stays inside the file-size law; the thresholds live here because they define what
"the same physical region" means.
"""

from __future__ import annotations

from typing import Any, List, Optional, Sequence

# Duplicate detection: two boxes describing the same physical area.
SAME_REGION_IOU = 0.55
SAME_REGION_MUTUAL = 0.80
SAME_REGION_PADDING = 0.92
SAME_REGION_PADDING_RATIO = 1.6

# Nesting: a strictly larger box that contains the smaller one.
PARENT_CONTAINMENT = 0.90
PARENT_AREA_RATIO = 1.25
MOLECULE_CONTAINMENT = 0.60


def _norm(box: Any) -> Optional[List[float]]:
    if box is None or len(box) != 4:
        return None
    try:
        x1, y1, x2, y2 = (float(v) for v in box)
    except (TypeError, ValueError):
        return None
    if x2 <= x1 or y2 <= y1:
        return None
    return [x1, y1, x2, y2]


def _area(box: Sequence[float]) -> float:
    return max(0.0, (box[2] - box[0]) * (box[3] - box[1]))


def _inter(b1: Sequence[float], b2: Sequence[float]) -> float:
    ix1, iy1 = max(b1[0], b2[0]), max(b1[1], b2[1])
    ix2, iy2 = min(b1[2], b2[2]), min(b1[3], b2[3])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    return (ix2 - ix1) * (iy2 - iy1)


def _iou(b1: Sequence[float], b2: Sequence[float]) -> float:
    inter = _inter(b1, b2)
    union = _area(b1) + _area(b2) - inter
    return inter / union if union > 0 else 0.0


def _containment(inner: Sequence[float], outer: Sequence[float]) -> float:
    """Share of ``inner`` covered by ``outer`` (0..1)."""
    area = _area(inner)
    return _inter(inner, outer) / area if area > 0 else 0.0


def _x_overlap_ratio(box: Sequence[float], other: Sequence[float]) -> float:
    """Share of ``box``'s width that overlaps ``other`` horizontally (0..1)."""
    width = max(1.0, box[2] - box[0])
    left, right = max(box[0], other[0]), min(box[2], other[2])
    return max(0.0, right - left) / width


def same_region(a: Sequence[float], b: Sequence[float]) -> bool:
    """True when two layout boxes describe the same physical page area."""
    if _iou(a, b) >= SAME_REGION_IOU:
        return True
    c_ab, c_ba = _containment(a, b), _containment(b, a)
    if c_ab >= SAME_REGION_MUTUAL and c_ba >= SAME_REGION_MUTUAL:
        return True
    area_a, area_b = _area(a), _area(b)
    if area_a <= 0 or area_b <= 0:
        return False
    ratio = max(area_a, area_b) / min(area_a, area_b)
    return max(c_ab, c_ba) >= SAME_REGION_PADDING and ratio <= SAME_REGION_PADDING_RATIO
