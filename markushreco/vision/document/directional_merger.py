# -*- coding: utf-8 -*-
"""Directional Text Box Merging Engine (Transitive Connected Components).

Executes directional text box merging AFTER OCR text recognition:
1. Horizontal Merging (Same line, left-to-right):
   - Vertical overlap ratio >= 40% (min height).
   - Horizontally adjacent (-10px <= x1_right - x2_left <= 25px).
   - Joined with space " ".
2. Vertical Merging (Multi-line, top-to-bottom):
   - Horizontally aligned (horizontal overlap ratio >= 30% or center-x offset <= 0.4 * max_width).
   - Vertically adjacent (-12px <= y1_bot - y2_top <= 22px).
   - Belongs to the same molecule / container / chemical region context.
   - Joined with newline "\n".
3. Transitive Connected Components:
   - Groups text boxes into unified compound cards (e.g. identifier + substituent definitions + bioassays).
   - Lines grouped by reading order (y first, x second).
   - Heuristic Label Designation: First line is designated as the primary identifier,
     while subsequent lines are annotated as properties/bioassays.
"""

from __future__ import annotations

import collections
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_ASSAY_KW_RE = re.compile(
    r"(?i)\b(?:cAMP|EC50|IC50|Ki\b|Kd\b|Inhibition|β-?arrestin|arrestin|t1/2|t_/2|Inactive)\b"
)


def is_assay_text(text: str) -> bool:
    """Check if text represents biological assay data."""
    return bool(_ASSAY_KW_RE.search(text))


def _same_context(b1: Dict[str, Any], b2: Dict[str, Any]) -> bool:
    """Verify that two boxes belong to the same molecule / container."""
    m1 = b1.get("preassigned_mol_id")
    m2 = b2.get("preassigned_mol_id")
    if m1 and m2 and m1 != m2:
        return False

    cb1 = b1.get("chem_bbox")
    cb2 = b2.get("chem_bbox")
    if cb1 and cb2 and cb1 != cb2:
        return False

    c1 = b1.get("container_id")
    c2 = b2.get("container_id")
    if c1 and c2 and c1 != c2:
        return False

    return True


def _can_merge_horizontally(
    b1: List[int],
    b2: List[int],
    v_overlap_min_ratio: float = 0.40,
    h_min_gap: float = -10.0,
    h_max_gap: float = 25.0,
) -> bool:
    """Check if two boxes satisfy horizontal same-line merging."""
    h1, h2 = float(b1[3] - b1[1]), float(b2[3] - b2[1])
    min_h = min(h1, h2)
    if min_h <= 0:
        return False
    v_ov = max(0.0, min(b1[3], b2[3]) - max(b1[1], b2[1]))
    if (v_ov / min_h) < v_overlap_min_ratio:
        return False
    left_b, right_b = (b1, b2) if b1[0] <= b2[0] else (b2, b1)
    h_gap = float(right_b[0] - left_b[2])
    return h_min_gap <= h_gap <= h_max_gap


def _can_merge_vertically(
    b1: List[int],
    b2: List[int],
    h_overlap_min_ratio: float = 0.30,
    center_x_offset_ratio: float = 0.40,
    v_min_gap: float = -12.0,
    v_max_gap: float = 22.0,
) -> bool:
    """Check if two boxes satisfy vertical multi-line merging."""
    w1, w2 = float(b1[2] - b1[0]), float(b2[2] - b2[0])
    min_w = min(w1, w2)
    max_w = max(w1, w2)
    if max_w <= 0:
        return False
    h_ov = max(0.0, min(b1[2], b2[2]) - max(b1[0], b2[0]))
    h_ov_ratio = (h_ov / min_w) if min_w > 0 else 0.0
    cx1 = (b1[0] + b1[2]) / 2.0
    cx2 = (b2[0] + b2[2]) / 2.0
    h_aligned = (h_ov_ratio >= h_overlap_min_ratio) or (abs(cx1 - cx2) <= center_x_offset_ratio * max_w)
    if not h_aligned:
        return False
    top_b, bot_b = (b1, b2) if b1[1] <= b2[1] else (b2, b1)
    v_gap = float(bot_b[1] - top_b[3])
    return v_min_gap <= v_gap <= v_max_gap


def merge_adjacent_text_boxes(
    items: List[Dict[str, Any]],
    h_v_overlap_min_ratio: float = 0.40,
    h_adj_min_gap: float = -10.0,
    h_adj_max_gap: float = 25.0,
    v_h_overlap_min_ratio: float = 0.30,
    v_center_x_offset_ratio: float = 0.40,
    v_adj_min_gap: float = -12.0,
    v_adj_max_gap: float = 22.0,
    **kwargs: Any,
) -> List[Dict[str, Any]]:
    """Merge adjacent text boxes via Transitive Connected Components into compound cards.

    Args:
        items: List of text box dictionaries with 'bbox' [x1, y1, x2, y2] and 'text'.
        h_v_overlap_min_ratio: Minimum vertical overlap ratio for same-line horizontal merge.
        h_adj_min_gap: Minimum horizontal gap in pixels (-10px).
        h_adj_max_gap: Maximum horizontal gap in pixels (+25px).
        v_h_overlap_min_ratio: Minimum horizontal projection overlap ratio for multi-line merge.
        v_center_x_offset_ratio: Maximum center x deviation ratio (0.4 * max_width).
        v_adj_min_gap: Minimum vertical gap in pixels (-12px).
        v_adj_max_gap: Maximum vertical gap in pixels (+22px).

    Returns:
        List of merged compound cards / text box dictionaries.
    """
    valid_items = [dict(it) for it in items if len(it.get("bbox", [])) == 4]
    if len(valid_items) <= 1:
        for it in valid_items:
            txt = str(it.get("text", it.get("content", ""))).strip()
            lines = [l.strip() for l in txt.splitlines() if l.strip()]
            it["primary_label"] = lines[0] if lines else txt
            it["primary_identifier"] = it["primary_label"]
            if len(lines) > 1:
                it["properties_text"] = "\n".join(lines[1:])
        return valid_items

    n = len(valid_items)
    adj: Dict[int, List[int]] = collections.defaultdict(list)

    for i in range(n):
        b1 = valid_items[i]["bbox"]
        for j in range(i + 1, n):
            if not _same_context(valid_items[i], valid_items[j]):
                continue
            b2 = valid_items[j]["bbox"]
            can_h = _can_merge_horizontally(
                b1, b2,
                v_overlap_min_ratio=h_v_overlap_min_ratio,
                h_min_gap=h_adj_min_gap,
                h_max_gap=h_adj_max_gap,
            )
            can_v = _can_merge_vertically(
                b1, b2,
                h_overlap_min_ratio=v_h_overlap_min_ratio,
                center_x_offset_ratio=v_center_x_offset_ratio,
                v_min_gap=v_adj_min_gap,
                v_max_gap=v_adj_max_gap,
            )
            if can_h or can_v:
                adj[i].append(j)
                adj[j].append(i)

    # Find connected components
    visited: set[int] = set()
    components: List[List[Dict[str, Any]]] = []

    for i in range(n):
        if i not in visited:
            queue = [i]
            visited.add(i)
            comp_indices = [i]
            while queue:
                curr = queue.pop(0)
                for neighbor in adj[curr]:
                    if neighbor not in visited:
                        visited.add(neighbor)
                        queue.append(neighbor)
                        comp_indices.append(neighbor)
            components.append([valid_items[idx] for idx in comp_indices])

    merged_results: List[Dict[str, Any]] = []

    for comp in components:
        if len(comp) == 1:
            item = comp[0]
            txt = str(item.get("text", item.get("content", ""))).strip()
            lines = [l.strip() for l in txt.splitlines() if l.strip()]
            item["primary_label"] = lines[0] if lines else txt
            item["primary_identifier"] = item["primary_label"]
            if len(lines) > 1:
                item["properties_text"] = "\n".join(lines[1:])
            merged_results.append(item)
            continue

        # Sort component boxes by vertical center to cluster into lines
        sorted_by_y = sorted(comp, key=lambda it: (it["bbox"][1] + it["bbox"][3]) / 2.0)
        lines: List[List[Dict[str, Any]]] = []

        for box_item in sorted_by_y:
            bx = box_item["bbox"]
            cy = (bx[1] + bx[3]) / 2.0
            bh = max(1.0, float(bx[3] - bx[1]))
            placed = False
            for line in lines:
                line_cy = sum((b["bbox"][1] + b["bbox"][3]) / 2.0 for b in line) / len(line)
                line_h = sum(float(b["bbox"][3] - b["bbox"][1]) for b in line) / len(line)
                if abs(cy - line_cy) <= 0.40 * min(bh, line_h):
                    line.append(box_item)
                    placed = True
                    break
            if not placed:
                lines.append([box_item])

        # For each line, sort horizontally by x1 (reading order: left to right)
        line_strings: List[str] = []
        for line in lines:
            line.sort(key=lambda it: it["bbox"][0])
            line_strings.append(" ".join(str(b.get("text", b.get("content", ""))).strip() for b in line))

        full_text = "\n".join(s for s in line_strings if s).strip()

        # Compute union bounding box
        all_boxes = [b["bbox"] for b in comp]
        union_box = [
            min(b[0] for b in all_boxes),
            min(b[1] for b in all_boxes),
            max(b[2] for b in all_boxes),
            max(b[3] for b in all_boxes),
        ]

        # Use top-left item as template to inherit IDs and flags
        top_left_item = min(comp, key=lambda it: (it["bbox"][1], it["bbox"][0]))
        merged_item = dict(top_left_item)
        merged_item["bbox"] = union_box
        merged_item["text"] = full_text
        merged_item["content"] = full_text
        merged_item["score"] = max(float(it.get("score", 0.90)) for it in comp)
        merged_item["polygon"] = [
            [union_box[0], union_box[1]],
            [union_box[2], union_box[1]],
            [union_box[2], union_box[3]],
            [union_box[0], union_box[3]],
        ]

        # Heuristic Label Designation
        txt_lines = [l.strip() for l in full_text.splitlines() if l.strip()]
        primary_id = txt_lines[0] if txt_lines else full_text
        merged_item["primary_label"] = primary_id
        merged_item["primary_identifier"] = primary_id
        if len(txt_lines) > 1:
            merged_item["properties_text"] = "\n".join(txt_lines[1:])

        # Preserve preassigned mol ID and chem bbox if any member had it
        for it in comp:
            if it.get("preassigned_mol_id"):
                merged_item["preassigned_mol_id"] = it["preassigned_mol_id"]
                merged_item["is_preassigned"] = True
                break
        for it in comp:
            if it.get("chem_bbox"):
                merged_item["chem_bbox"] = it["chem_bbox"]
                break

        merged_results.append(merged_item)

    # Sort final entities in reading order (y first, x second)
    merged_results.sort(key=lambda it: (it["bbox"][1], it["bbox"][0]))
    return merged_results
