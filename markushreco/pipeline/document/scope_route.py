# -*- coding: utf-8 -*-
"""Per-scope routing shared by every branch.

Branch 1 ("one molecule in the box") and Branch 2 ("several molecules in the
box") are the *same* operation: crop the scope, detect its local text, keep the
text that belongs to a skeleton, and attach it to that skeleton.  With a single
molecule the attachment is trivial -- there is only one candidate -- so the
"fast track" is a degenerate case of the relation model, not a separate branch.
This module therefore routes a scope by molecule count, never by branch name:

* ``n == 0``: nothing to route (callers skip empty scopes);
* ``n == 1``: one skeleton in the crop, its label is bound to it (branch 1);
* ``n > 1``: several skeletons, labels are bound by the same directional rules
  (branch 2), and a scope may nest inside another scope because the caller
  passes one scope at a time.

Keeping one code path means a wide box that holds several structures (p10's
``region_7``) is routed exactly like any other multi-molecule scope, and a
single-molecule box benefits from the very same filter and binding logic.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from markushreco.api.atom_space import atoms_crop_px, crop_origin
from markushreco.pipeline.document.tri_branch_extractor import (
    extract_local_texts,
    extract_obb_bracket_attach_boxes,
)

logger = logging.getLogger(__name__)

# Branch 2 keeps a tighter crop: a scheme row is wide, and padding it by the full
# safe margin made neighbouring rows leak into the crop.
SCHEME_PADDING = 2


@dataclass
class TriBranchRoutingResult:
    """Output container for tri-branch molecular routing."""

    placeholders: List[Dict[str, Any]] = field(default_factory=list)
    text_boxes: List[Dict[str, Any]] = field(default_factory=list)
    tables: List[Dict[str, Any]] = field(default_factory=list)
    preassigned_bindings: Dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ScopeModels:
    """Optional models used while routing one scope (all may be ``None``)."""

    text_det: Any = None
    text_rec: Any = None
    obb: Any = None
    mol_rec: Any = None


def _clamp(box: Sequence[float], pad: int, width: int, height: int) -> List[int]:
    x1, y1, x2, y2 = (float(v) for v in box[:4])
    return [
        max(0, int(round(x1)) - pad),
        max(0, int(round(y1)) - pad),
        min(width, int(round(x2)) + pad),
        min(height, int(round(y2)) + pad),
    ]


def _struct_box(struct: Dict[str, Any]) -> List[int]:
    box = struct.get("bbox") or struct.get("crop_box") or [0, 0, 10, 10]
    return [int(round(float(v))) for v in box[:4]]


def _atoms_in_crop(struct: Dict[str, Any], origin_x: int, origin_y: int) -> List[Tuple[float, float]]:
    """Upstream atoms (crop_box pixels) shifted into the scope-crop frame."""
    mol_x, mol_y = crop_origin(struct)
    return [
        (float(mol_x) + ax - float(origin_x), float(mol_y) + ay - float(origin_y))
        for ax, ay in atoms_crop_px(struct)
    ]


def _mol_rec_atoms(model: Any, crop: np.ndarray, offset: Tuple[int, int]) -> List[Tuple[float, float]]:
    """Atom coordinates from a fresh MolScribe pass, relative to the scope crop."""
    if model is None or crop.size == 0:
        return []
    try:
        preds = model.predict([crop])
    except Exception as exc:  # pragma: no cover - model failure is logged, not fatal
        logger.warning("[ScopeRoute] mol_rec atom extraction failed: %s", exc)
        return []
    if not preds or not isinstance(preds[0], dict):
        return []
    height, width = float(crop.shape[0]), float(crop.shape[1])
    atoms: List[Tuple[float, float]] = []
    for atom in preds[0].get("atoms", []) or []:
        ax = float(atom.get("x", 0.0))
        ay = float(atom.get("y", 0.0))
        ax = ax * width if 0.0 <= ax <= 1.0 else ax
        ay = ay * height if 0.0 <= ay <= 1.0 else ay
        atoms.append((ax + float(offset[0]), ay + float(offset[1])))
    return atoms


def route_scope_units(
    image: np.ndarray,
    units: Sequence[Tuple[Dict[str, Any], List[int]]],
    structs: Sequence[Dict[str, Any]],
    result: TriBranchRoutingResult,
    models: ScopeModels,
    safe_padding: int = 4,
    min_crop_size: int = 8,
) -> None:
    """Route every scope unit, appending placeholders and text bindings."""
    height, width = image.shape[:2]
    scope_boxes = [_clamp(scope["bbox"], 0, width, height) for scope, _indices in units]
    for index, (scope_box, indices) in enumerate(units):
        _route_one_scope(
            image=image,
            scope_box=scope_box,
            scope_index=index,
            scope_boxes=scope_boxes,
            indices=list(indices),
            structs=structs,
            result=result,
            models=models,
            height=height,
            width=width,
            safe_padding=safe_padding,
            min_crop_size=min_crop_size,
        )


def _area(box: Sequence[int]) -> float:
    return max(1.0, float(box[2] - box[0]) * float(box[3] - box[1]))


def _owned_by_deeper_scope(box: Sequence[int], index: int, scope_boxes: Sequence[Sequence[int]]) -> bool:
    """True when a smaller scope also contains ``box``.

    Overlapping layout boxes make the same label visible from several scopes (p10:
    a wide box over two structures *and* the tight box of the second one).  It must
    be bound once, by the innermost scope that sees it -- otherwise whichever scope
    happens to be routed first decides the owner, and the outer one has no skeleton
    under the label.
    """
    if not box or len(box) != 4:
        return False
    cx = (float(box[0]) + float(box[2])) / 2.0
    cy = (float(box[1]) + float(box[3])) / 2.0
    own_area = _area(scope_boxes[index])
    for other_index, other in enumerate(scope_boxes):
        if other_index == index or _area(other) >= own_area:
            continue
        if other[0] <= cx <= other[2] and other[1] <= cy <= other[3]:
            return True
    return False


def _route_one_scope(
    *,
    image: np.ndarray,
    scope_box: Dict[str, Any],
    scope_index: int,
    scope_boxes: Sequence[Sequence[int]],
    indices: List[int],
    structs: Sequence[Dict[str, Any]],
    result: TriBranchRoutingResult,
    models: ScopeModels,
    height: int,
    width: int,
    safe_padding: int,
    min_crop_size: int,
) -> None:
    if not indices:
        return
    branch = 1 if len(indices) == 1 else 2
    pad = safe_padding if branch == 1 else SCHEME_PADDING
    rx1, ry1, rx2, ry2 = _clamp(scope_box["bbox"], pad, width, height)
    scope_crop = image[ry1:ry2, rx1:rx2]
    if scope_crop.shape[0] < min_crop_size or scope_crop.shape[1] < min_crop_size:
        return

    boxes_crop: List[List[int]] = []
    atoms_by_box: Dict[int, List[Tuple[float, float]]] = {}
    mol_ids: List[str] = []
    for struct_index in indices:
        struct = structs[struct_index]
        mx1, my1, mx2, my2 = _clamp(_struct_box(struct), pad, width, height)
        mol_crop = image[my1:my2, mx1:mx2]
        if mol_crop.shape[0] < min_crop_size or mol_crop.shape[1] < min_crop_size:
            if branch != 1:
                # A tiny skeleton in a wide scope simply gets no card of its own.
                continue
            mx1, my1, mx2, my2 = rx1, ry1, rx2, ry2
            mol_crop = scope_crop.copy()

        mol_id = str(struct.get("id") or "") or f"mol_{len(result.placeholders)}"
        result.placeholders.append(
            {
                "id": mol_id,
                "bbox": [mx1, my1, mx2, my2],
                "chem_bbox": [rx1, ry1, rx2, ry2],
                "polygon": struct.get("polygon"),
                "crop": mol_crop,
                "branch": branch,
                "source": "branch1_single" if branch == 1 else "branch2_scheme",
                "score": float(scope_box.get("score", 0.95) if branch == 1 else struct.get("score", 0.90)),
            }
        )

        boxes_crop.append([mx1 - rx1, my1 - ry1, mx2 - rx1, my2 - ry1])
        mol_ids.append(mol_id)
        atoms = _atoms_in_crop(struct, rx1, ry1)
        if not atoms and branch == 1:
            # No upstream atoms: re-read this single structure so the label filter
            # can still tell a printed label from an atom glyph.
            atoms = _mol_rec_atoms(models.mol_rec, mol_crop, (mx1 - rx1, my1 - ry1))
        if atoms:
            atoms_by_box[len(boxes_crop) - 1] = atoms

    if models.text_det is None or not boxes_crop:
        return

    mine: List[Dict[str, Any]] = []
    extract_local_texts(
        text_det_model=models.text_det,
        text_rec_model=models.text_rec,
        crop=scope_crop,
        offset=(rx1, ry1),
        chem_bbox=[rx1, ry1, rx2, ry2],
        mol_box_crop=boxes_crop[0] if branch == 1 else None,
        atom_coords=atoms_by_box.get(0) if branch == 1 else None,
        preassigned_mol_id=mol_ids[0] if branch == 1 else None,
        source="branch1_local_det" if branch == 1 else "branch2_local_det",
        start_text_idx=len(result.text_boxes),
        target_list=mine,
        bindings_map=None,
        bracket_boxes=extract_obb_bracket_attach_boxes(models.obb, scope_crop),
        mol_boxes_crop=boxes_crop,
        atoms_by_box=atoms_by_box,
        mol_ids=mol_ids,
    )

    # The same printed label is visible from every scope that contains it; the
    # innermost one owns it, so the outer scope must not claim (and later win the
    # de-duplication for) a label whose skeleton lives deeper.
    kept = [
        box
        for box in mine
        if not _owned_by_deeper_scope(list(box.get("bbox") or []), scope_index, scope_boxes)
    ]
    base = len(result.text_boxes)
    for offset, text_box in enumerate(kept):
        # ``extract_local_texts`` numbers its ids from the *pre-merge* count, so two
        # scopes can end up sharing an id; renumber here before anything keys on it.
        text_box["id"] = f"text_{base + offset}"
        # The domain that owns this scope: a text whose own box holds no molecule
        # falls back to the structures of that domain (``label_linker``).
        text_box["domain_bbox"] = scope_box.get("domain_bbox")
        result.text_boxes.append(text_box)
        owner = text_box.get("preassigned_mol_id")
        if owner:
            result.preassigned_bindings[str(text_box["id"])] = str(owner)

    # Labels sit *under* their skeleton, i.e. just outside the detection box, so
    # containment alone cannot attribute them.  That attribution is now the doc
    # stage's job (``label_linker``): a single-structure scope links every text,
    # a reaction scope goes to the coreference model as a whole.  Guessing here
    # would pre-empt the model with a geometric answer it cannot override.
