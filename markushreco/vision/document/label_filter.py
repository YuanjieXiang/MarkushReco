# -*- coding: utf-8 -*-
"""Geometric Label Box Filter ("Filter-First, Recognize-Second").

Performs geometric filtering on text detection boxes BEFORE running OCR
text recognition on chemical crops:
1. Rule 1 (Bounded Atom Collision):
   - Boxes outside mol_bbox are left alone (retained as external label candidates).
   - Only boxes inside mol_bbox are evaluated: keeps at most one candidate closest
     to the bottom vertical center-axis, checks atom coordinate collision with
     MolScribe atom coordinates located inside mol_bbox (pad = 6px). Boxes with
     atom collisions or off-center are discarded. Discards all other internal candidates.
2. Rule 2 (BracketText-OBB AND-Filtering):
   - Rejects candidate boxes overlapping bracket / subscript / attach detections
     (IoU >= 0.25 or containment >= 0.40).
   - Rejects standalone charge symbols (e.g. '+', '-').
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any, Dict, List, Optional, Tuple, Union

logger = logging.getLogger(__name__)

_STANDALONE_CHARGE_RE = re.compile(r"^[+\-±−–\s]+$")


def _point_to_box_distance(px: float, py: float, bx: List[int]) -> float:
    """Compute exact 2D Euclidean distance from point (px, py) to rectangular box [x1, y1, x2, y2]."""
    dx = max(0.0, max(float(bx[0]) - px, px - float(bx[2])))
    dy = max(0.0, max(float(bx[1]) - py, py - float(bx[3])))
    return math.hypot(dx, dy)


def is_standalone_charge_symbol(text: str) -> bool:
    """Check if text consists solely of charge symbols (e.g. '+', '-', '±')."""
    s = (text or "").strip()
    if not s:
        return False
    return bool(_STANDALONE_CHARGE_RE.match(s) or s in ("+", "-", "±", "−", "–"))


def _extract_box(item: Any) -> Optional[List[int]]:
    """Extract [x1, y1, x2, y2] integers from dict or sequence."""
    if isinstance(item, dict):
        b = item.get("bbox") or item.get("box")
    elif isinstance(item, (list, tuple)):
        b = item
    else:
        return None
    if not b or len(b) != 4:
        return None
    return [int(round(float(v))) for v in b]


def overlaps_bracket_or_attach(
    cand_box: List[int],
    bracket_boxes: Optional[List[Any]],
    iou_thresh: float = 0.25,
    containment_thresh: float = 0.40,
) -> bool:
    """Check if candidate box overlaps with any bracket/subscript/attach detection."""
    if not bracket_boxes:
        return False
    x1, y1, x2, y2 = cand_box
    area_c = max(1.0, float((x2 - x1) * (y2 - y1)))

    for b in bracket_boxes:
        bbx = _extract_box(b)
        if bbx is None:
            continue
        bx1, by1, bx2, by2 = bbx
        ix1 = max(x1, bx1)
        iy1 = max(y1, by1)
        ix2 = min(x2, bx2)
        iy2 = min(y2, by2)
        if ix2 > ix1 and iy2 > iy1:
            inter = float((ix2 - ix1) * (iy2 - iy1))
            area_b = max(1.0, float((bx2 - bx1) * (by2 - by1)))
            union = area_c + area_b - inter
            iou = inter / max(1.0, union)
            cont_c = inter / area_c
            cont_min = inter / min(area_c, area_b)
            if iou >= iou_thresh or cont_c >= containment_thresh or cont_min >= containment_thresh:
                return True
    return False


def filter_candidate_label_boxes(
    boxes: List[Any],
    mol_bbox: Optional[Union[List[int], Tuple[int, int, int, int]]] = None,
    atom_coords: Optional[List[Tuple[float, float]]] = None,
    alpha: float = 1.0,
    beta: float = 1.0,
    atom_pad: int = 6,
    return_discarded: bool = False,
    bracket_boxes: Optional[List[Any]] = None,
) -> Union[List[Any], Tuple[List[Any], List[Any]]]:
    """Geometrically filter text detection boxes before OCR recognition.

    Design contract: a *layout* chemical-structure box often encloses its label, but a
    *molecule detection* box only rarely does - and when it does, the label sits in the
    one plausible spot: the bottom-centre window just above the box's lower edge.
    Everything else inside the box is an atom glyph or a bond annotation, so at most one
    in-box candidate survives and there is no "try the next one" fallback: re-scanning
    the whole box for a second candidate is how ``O``/``Cl``/``CF3`` became labels.

    Args:
        boxes: List of candidate box dicts or [x1, y1, x2, y2] sequences.
        mol_bbox: Optional molecule skeleton bounding box [mx1, my1, mx2, my2].
        atom_coords: Optional list of predicted atom coordinates [(x, y), ...].
        alpha: Weight for horizontal center offset penalty.
        beta: Weight for distance from bottom edge penalty.
        atom_pad: Spatial padding around text box for atom collision checks (default: 6px).
        return_discarded: If True, returns (retained, discarded) tuple.
        bracket_boxes: Optional list of bracket/subscript/attach detections for AND-filtering.

    Returns:
        List of retained boxes (or tuple of (retained, discarded)).
    """
    if not boxes:
        return ([], []) if return_discarded else []

    retained: List[Any] = []
    discarded: List[Any] = []

    # Parse and validate mol_bbox if provided
    has_valid_mol = False
    mx1, my1, mx2, my2 = 0.0, 0.0, 0.0, 0.0
    x_mid, y_bottom, mh = 0.0, 0.0, 0.0
    if mol_bbox is not None and len(mol_bbox) == 4:
        mx1, my1, mx2, my2 = [float(v) for v in mol_bbox]
        if mx2 > mx1 and my2 > my1:
            has_valid_mol = True
            x_mid = (mx1 + mx2) / 2.0
            y_bottom = my2
            mh = my2 - my1

    internal_candidates: List[Tuple[float, Any, List[int]]] = []

    for item in boxes:
        bx = _extract_box(item)
        if bx is None or bx[2] <= bx[0] or bx[3] <= bx[1]:
            discarded.append(item)
            continue

        # Rule 2a: Standalone charge symbol filtering
        item_txt = ""
        if isinstance(item, dict):
            item_txt = str(item.get("text") or item.get("content") or item.get("label") or "").strip()
        if item_txt and is_standalone_charge_symbol(item_txt):
            discarded.append(item)
            continue

        # Rule 2b: BracketText-OBB AND-Filtering (bracket, subscript, attach)
        if bracket_boxes and overlaps_bracket_or_attach(bx, bracket_boxes):
            discarded.append(item)
            continue

        if not has_valid_mol:
            retained.append(item)
            continue

        cx = (bx[0] + bx[2]) / 2.0
        cy = (bx[1] + bx[3]) / 2.0

        # Rule 1: Check if candidate box center is INSIDE mol_bbox
        is_inside = (mx1 <= cx <= mx2) and (my1 <= cy <= my2)

        if not is_inside:
            # OUTSIDE mol_bbox: Leave it alone! Do not filter as an atom of this molecule
            retained.append(item)
        else:
            # INSIDE mol_bbox: Candidate for embedded label
            dist_d = alpha * abs(cx - x_mid) + beta * max(0.0, y_bottom - cy)
            internal_candidates.append((dist_d, item, bx))

    # Evaluate internal candidates: Keep at most ONE closest to bottom center-axis
    if internal_candidates:
        internal_candidates.sort(key=lambda it: it[0])

        def _is_acceptable(cand_bx: List[int]) -> bool:
            cand_cx = (cand_bx[0] + cand_bx[2]) / 2.0
            cand_cy = (cand_bx[1] + cand_bx[3]) / 2.0
            mw = mx2 - mx1
            # Only the bottom-centre window is a plausible label position inside a
            # molecule box; a glyph higher up or off to the side is part of the drawing.
            if abs(cand_cx - x_mid) > max(20.0, mw * 0.30):
                return False
            if (y_bottom - cand_cy) > max(12.0, mh * 0.12):
                return False
            if not atom_coords:
                return True
            pad_limit = float(atom_pad)
            for ax, ay in atom_coords:
                if mx1 <= ax <= mx2 and my1 <= ay <= my2:
                    if _point_to_box_distance(ax, ay, cand_bx) <= pad_limit:
                        return False
            return True

        _, best_item, best_bx = internal_candidates[0]

        # Discard all other internal candidates as skeleton noise
        for _, other_item, _ in internal_candidates[1:]:
            discarded.append(other_item)

        if not _is_acceptable(best_bx):
            # Upper/middle skeleton noise, off-centre glyph, or atom collision -> discard
            discarded.append(best_item)
        else:
            # Zero atom collision & in the bottom-centre window -> the embedded label
            retained.append(best_item)

    if return_discarded:
        return retained, discarded
    return retained
