# -*- coding: utf-8 -*-
"""Pure geometry predicates used by the document pruning pipelines.

These helpers answer "is this box inside that molecule / table / figure?" and are
shared by both the tri-branch and the legacy pruning path, so they live in their
own module instead of being inlined into either pipeline.
"""
from __future__ import annotations

import re
from typing import List

__all__ = [
    "box_containment",
    "is_mol_covered",
    "_box_overlap_ratio",
    "_is_atom_or_bond_noise_in_mol",
    "_is_strictly_inside_mol_core",
    "_is_inside_any_table",
]


def box_containment(box_a: List[int], box_b: List[int], mode: str = "a") -> float:
    """Fraction of box_a (if mode=='a') or box_b contained inside the intersection."""
    ix1, iy1 = max(box_a[0], box_b[0]), max(box_a[1], box_b[1])
    ix2, iy2 = min(box_a[2], box_b[2]), min(box_a[3], box_b[3])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    ref = box_a if mode == "a" else box_b
    return float((ix2 - ix1) * (iy2 - iy1)) / float(max(1, (ref[2] - ref[0]) * (ref[3] - ref[1])))


def _box_overlap_ratio(box_a: List[int], box_b: List[int]) -> float:
    return box_containment(box_b, box_a, mode="a")


def is_mol_covered(mb: List[int], container_bboxes: List[List[int]]) -> bool:
    """Check if molecule bbox mb is covered by at least one container (figure or valid table)."""
    mcx, mcy = (mb[0] + mb[2]) / 2.0, (mb[1] + mb[3]) / 2.0
    return any(box_containment(mb, cb, mode="a") >= 0.55 or (cb[0] <= mcx <= cb[2] and cb[1] <= mcy <= cb[3]) for cb in container_bboxes)


_CHEMICAL_ATOM_OR_NOISE_RE = re.compile(
    r"^(?:[A-Z][a-z]?\d*|OH|NH2?|NO2?|OMe|OEt|OBn|OAc|CF3|CCl3|CH3|CO2[A-Za-z0-9]*|COOH|SO3H|CN|SH|SMe|SEt|NMe2|NEt2|Boc|Cbz|Me|Et|Pr|iPr|Bu|tBu|Ph|Bn|R\d*|X\d*|Ar\d*|\[\d*\*\]|[=~\|\-\–\\/_\.\:\*\+]+)$",
    re.IGNORECASE,
)


def _is_atom_or_bond_noise_in_mol(bbox: List[int], text: str, mol_bboxes: List[List[int]]) -> bool:
    """Filter out atomic labels, terminal groups, and bond fragments detected inside molecular bboxes."""
    if not text or not mol_bboxes or len(bbox) != 4 or not _CHEMICAL_ATOM_OR_NOISE_RE.match(text.strip()):
        return False
    cx, cy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
    return any((mx1 - 2) <= cx <= (mx2 + 2) and (my1 - 2) <= cy <= (my2 + 2) for mx1, my1, mx2, my2 in mol_bboxes)


def _is_strictly_inside_mol_core(bbox: List[int], mol_bboxes: List[List[int]]) -> bool:
    cx, cy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
    bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
    for mx1, my1, mx2, my2 in mol_bboxes:
        mw, mh = mx2 - mx1, my2 - my1
        if mw > 24 and mh > 24 and (mx1 + mw * 0.08) <= cx <= (mx2 - mw * 0.08) and (my1 + mh * 0.08) <= cy <= (my2 - mh * 0.08):
            if bw < mw * 0.75 and bh < mh * 0.5:
                return True
    return False


def _is_inside_any_table(bbox: List[int], tbl_bboxes: List[List[int]]) -> bool:
    if any(box_containment(bbox, tb, mode="a") > 0.5 for tb in tbl_bboxes):
        return True
    tcx, tcy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
    return any(tx1 <= tcx <= tx2 and ty1 <= tcy <= ty2 for tx1, ty1, tx2, ty2 in tbl_bboxes)
