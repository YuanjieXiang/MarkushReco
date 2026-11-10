# -*- coding: utf-8 -*-
"""Topological Layout Pruner ("去大留小" TopoPruner).

Performs positive filtering and container decomposition on raw layout detections:
1. Retains positive targets: 'Chemical Structure' and 'Table'.
2. Identifies outer containers (e.g. Picture, compound schemes) enclosing chemical structures.
3. Decomposes containers: discards the outer container box ("去大") while retaining ALL internal
   sub-boxes (Chemical Structure, Text, Caption, Table, etc.) ("留小").
4. Boundary clipping: clips any internal sub-box slightly protruding outside container boundaries.
5. Drops standalone non-chemical / non-table noise (body text, empty pictures, headers/footers).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Set, Tuple

logger = logging.getLogger(__name__)

# Categories that represent core positive targets
POSITIVE_TARGET_LABELS: Set[str] = {"Chemical Structure", "Table", "chemical structure", "table"}

# Body-text categories. Only kept when the caller explicitly asks for them
# (``include_text=True``), e.g. the document-reading pipeline. Headers/footers are
# deliberately excluded: they are running noise, not page content.
BODY_TEXT_LABELS: Set[str] = {"Text", "text", "Title", "title", "Caption", "caption", "Footnote", "footnote"}


def box_area(box: List[int]) -> int:
    """Compute area of [x1, y1, x2, y2]."""
    w = max(0, box[2] - box[0])
    h = max(0, box[3] - box[1])
    return w * h


def box_intersection_area(b1: List[int], b2: List[int]) -> int:
    """Compute intersection area between two [x1, y1, x2, y2] boxes."""
    ix1, iy1 = max(b1[0], b2[0]), max(b1[1], b2[1])
    ix2, iy2 = min(b1[2], b2[2]), min(b1[3], b2[3])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0
    return (ix2 - ix1) * (iy2 - iy1)


def box_iou(b1: List[int], b2: List[int]) -> float:
    """Compute Intersection-over-Union between two boxes."""
    inter = box_intersection_area(b1, b2)
    union = box_area(b1) + box_area(b2) - inter
    return inter / float(max(1, union))


def box_containment_ratio(inner: List[int], outer: List[int]) -> float:
    """Compute what fraction of the inner box's area is covered by the outer box."""
    a_inner = box_area(inner)
    if a_inner == 0:
        return 0.0
    return box_intersection_area(inner, outer) / float(a_inner)


def is_box_inside_container(
    inner_box: List[int],
    container_box: List[int],
    containment_threshold: float = 0.40,
) -> bool:
    """Check if inner_box is geometrically inside container_box."""
    cov = box_containment_ratio(inner_box, container_box)
    if cov >= containment_threshold:
        return True
    # Center-point check
    cx = (inner_box[0] + inner_box[2]) / 2.0
    cy = (inner_box[1] + inner_box[3]) / 2.0
    return (
        container_box[0] <= cx <= container_box[2]
        and container_box[1] <= cy <= container_box[3]
    )


def clip_box_to_container(inner_box: List[int], container_box: List[int]) -> List[int]:
    """Clip inner_box to stay strictly within container_box boundaries."""
    return [
        max(container_box[0], inner_box[0]),
        max(container_box[1], inner_box[1]),
        min(container_box[2], inner_box[2]),
        min(container_box[3], inner_box[3]),
    ]


def topo_prune_layout_boxes(
    boxes: List[Dict[str, Any]],
    image_width: int,
    image_height: int,
    conf_threshold: float = 0.25,
    nms_iou_threshold: float = 0.85,
    min_box_size: int = 4,
    include_text: bool = False,
    keep_containers: bool = False,
) -> List[Dict[str, Any]]:
    """Execute Positive Retention and Container Decomposition ("去大留小") on raw layout detections.

    Args:
        boxes: List of raw detection dicts with 'bbox' [x1, y1, x2, y2], 'label', 'score'.
        image_width: Page image width in pixels.
        image_height: Page image height in pixels.
        conf_threshold: Minimum confidence score to consider.
        nms_iou_threshold: IoU threshold for deduplicating overlapping detections.
        min_box_size: Minimum width and height for a box.
        include_text: Keep body text blocks (Text/Title/Caption/Footnote) as positive
            entities. Molecule-oriented callers keep it ``False`` (body text is noise
            there); document-reading callers must enable it, otherwise the page is
            pruned down to chemical structures and tables only and every paragraph is
            lost before OCR ever sees it.
        keep_containers: Keep the outer container boxes themselves (marked
            ``is_container``/``role='container'``) so the nesting they describe stays
            resolvable. Without them ``container_id`` dangles: a document router cannot
            tell which structure a text or table belongs to, and sub-boxes were clipped
            against a container that then vanished.

    Returns:
        List of retained and pruned boxes, with containers decomposed, sub-boxes clipped,
        and irrelevant body noise eliminated.
    """
    if not boxes:
        return []

    # 1. Validation and coordinate boundary clamping
    valid_boxes: List[Dict[str, Any]] = []
    for idx, b in enumerate(boxes):
        score = float(b.get("score", 1.0))
        if score < conf_threshold:
            continue
        raw_b = b.get("bbox", [0, 0, 0, 0])
        x1 = max(0, min(image_width, int(round(float(raw_b[0])))))
        y1 = max(0, min(image_height, int(round(float(raw_b[1])))))
        x2 = max(0, min(image_width, int(round(float(raw_b[2])))))
        y2 = max(0, min(image_height, int(round(float(raw_b[3])))))
        if (x2 - x1) < min_box_size or (y2 - y1) < min_box_size:
            continue

        item = dict(b)
        item["id"] = b.get("id", f"box_{idx}")
        item["bbox"] = [x1, y1, x2, y2]
        item["score"] = score
        valid_boxes.append(item)

    if not valid_boxes:
        return []

    # 2. Duplicate suppression (keep higher scoring detection for identical areas)
    valid_boxes.sort(key=lambda x: x["score"], reverse=True)
    deduped_boxes: List[Dict[str, Any]] = []
    for b in valid_boxes:
        is_dup = False
        for ex in deduped_boxes:
            if box_iou(b["bbox"], ex["bbox"]) >= nms_iou_threshold:
                # If labels differ and one is Chemical Structure, prefer Chemical Structure
                if ex["label"] != "Chemical Structure" and b["label"] == "Chemical Structure":
                    ex["label"] = "Chemical Structure"
                is_dup = True
                break
        if not is_dup:
            deduped_boxes.append(b)
    valid_boxes = deduped_boxes

    # 3. Locate chemical structure indices
    chem_indices = [
        i for i, b in enumerate(valid_boxes)
        if b["label"] in ("Chemical Structure", "chemical structure")
    ]

    # 4. Identify outer container boxes enclosing chemical structures
    # A container box is a non-Table box enclosing smaller chemical structures
    container_indices: Set[int] = set()
    for i, b_outer in enumerate(valid_boxes):
        if b_outer["label"] in ("Table", "table"):
            # Tables are self-contained positive entities, never discarded as outer containers
            continue
        outer_area = box_area(b_outer["bbox"])
        for c_idx in chem_indices:
            if i == c_idx:
                continue
            b_inner = valid_boxes[c_idx]
            inner_area = box_area(b_inner["bbox"])
            if outer_area > 1.25 * inner_area:
                if is_box_inside_container(b_inner["bbox"], b_outer["bbox"], containment_threshold=0.45):
                    container_indices.add(i)
                    break

    # 5. Decompose containers ("去大留小") and clip sub-boxes
    internal_indices: Set[int] = set()
    for c_i in container_indices:
        c_box = valid_boxes[c_i]["bbox"]
        c_area = box_area(c_box)
        for j, b_sub in enumerate(valid_boxes):
            if j == c_i or j in container_indices:
                continue
            sub_area = box_area(b_sub["bbox"])
            if sub_area < 0.90 * c_area:
                if is_box_inside_container(b_sub["bbox"], c_box, containment_threshold=0.40):
                    internal_indices.add(j)
                    if not keep_containers:
                        # Clipping only makes sense while the container body is dropped.
                        # When the container is kept, the child keeps its own geometry so
                        # the nesting (parent/child) stays consistent.
                        b_sub["bbox"] = clip_box_to_container(b_sub["bbox"], c_box)
                    b_sub["enclosed_in_container"] = True
                    b_sub["container_id"] = valid_boxes[c_i].get("id")

    # 6. Apply Positive Retention Criteria
    # Retain:
    #   - Table boxes
    #   - Chemical Structure boxes (not discarded as containers)
    #   - All internal sub-boxes within containers containing Chemical Structures
    retained: List[Dict[str, Any]] = []
    for i, b in enumerate(valid_boxes):
        if i in container_indices:
            if keep_containers:
                # Keep the scope itself so its children stay resolvable (parent_id/child
                # sets), instead of deleting the only box that describes the nesting.
                b["is_container"] = True
                b["role"] = "container"
                retained.append(b)
            continue
        lbl = b["label"]
        is_positive = lbl in ("Chemical Structure", "chemical structure", "Table", "table")
        if include_text and lbl in BODY_TEXT_LABELS:
            is_positive = True
        if is_positive or (i in internal_indices):
            retained.append(b)

    logger.debug(
        "[TopoPruner] Raw: %d -> Discarded Containers: %d -> Retained: %d",
        len(boxes), len(container_indices), len(retained)
    )
    return retained
