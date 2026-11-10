# -*- coding: utf-8 -*-
"""Multi-molecule (Branch 2) candidate filtering: one skeleton, several molecules.

Branch 1 filters labels against a single molecule box. A reaction scheme / matrix
block however contains N skeletons inside one layout "Chemical Structure" box, so
the same rules must be applied *per skeleton*: text outside every skeleton is a
real scheme label, while glyphs inside a skeleton are atoms unless they are the
single bottom-centre label of that skeleton.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from .label_filter import filter_candidate_label_boxes


def _box_of(item: Any) -> Optional[List[int]]:
    if isinstance(item, dict):
        b = item.get("bbox") or item.get("box")
    elif isinstance(item, (list, tuple)):
        b = item
    else:
        return None
    if not b or len(b) != 4:
        return None
    return [int(round(float(v))) for v in b]


def _center_inside(box: List[int], container: Sequence[int]) -> bool:
    cx = (box[0] + box[2]) / 2.0
    cy = (box[1] + box[3]) / 2.0
    return container[0] <= cx <= container[2] and container[1] <= cy <= container[3]


def filter_candidates_multi(
    boxes: List[Any],
    mol_boxes: Optional[List[Sequence[int]]] = None,
    atoms_by_box: Optional[Dict[int, List[Tuple[float, float]]]] = None,
    atom_pad: int = 6,
    bracket_boxes: Optional[List[Any]] = None,
    return_discarded: bool = False,
) -> Union[List[Any], Tuple[List[Any], List[Any]]]:
    """Filter text candidates for a block that holds several molecules.

    Args:
        boxes: Text detection candidates (dicts or ``[x1, y1, x2, y2]``).
        mol_boxes: Skeleton boxes in the same coordinate frame as ``boxes``.
        atoms_by_box: Optional ``{mol_box_index: [(x, y), ...]}`` atom coordinates.
        atom_pad: Atom collision padding in pixels.
        bracket_boxes: Bracket / subscript / attach detections for AND-filtering.
        return_discarded: Return ``(retained, discarded)`` instead of just retained.

    Returns:
        Retained candidates, ordered as ``outside`` first then per skeleton.
    """
    if not boxes:
        return ([], []) if return_discarded else []

    clean_boxes = [(item, _box_of(item)) for item in boxes]
    usable = [(item, bx) for item, bx in clean_boxes if bx is not None and bx[2] > bx[0] and bx[3] > bx[1]]
    invalid = [item for item, bx in clean_boxes if bx is None or bx[2] <= bx[0] or bx[3] <= bx[1]]

    if not mol_boxes:
        retained = filter_candidate_label_boxes(
            [it for it, _ in usable], bracket_boxes=bracket_boxes, return_discarded=False
        )
        if return_discarded:
            return list(retained) + invalid, []
        return list(retained) + invalid

    retained: List[Any] = []
    discarded: List[Any] = list(invalid)

    inside_map: Dict[int, List[Any]] = {k: [] for k in range(len(mol_boxes))}
    outside: List[Any] = []
    for item, bx in usable:
        owner = next((k for k, mb in enumerate(mol_boxes) if _center_inside(bx, mb)), None)
        if owner is None:
            outside.append(item)
        else:
            inside_map[owner].append(item)

    # Outside candidates are real scheme labels; still reject charge symbols and
    # bracket/subscript overlaps, otherwise OBB-filtering would only work inside
    # skeletons and bracket glyphs would be OCR'd as labels.
    retained.extend(filter_candidate_label_boxes(outside, bracket_boxes=bracket_boxes))

    for k, candidates in inside_map.items():
        if not candidates:
            continue
        atoms = (atoms_by_box or {}).get(k)
        kept, dropped = filter_candidate_label_boxes(
            candidates,
            mol_bbox=list(mol_boxes[k]),
            atom_coords=atoms,
            atom_pad=atom_pad,
            bracket_boxes=bracket_boxes,
            return_discarded=True,
        )
        retained.extend(kept)
        discarded.extend(dropped)

    if return_discarded:
        return retained, discarded
    return retained
