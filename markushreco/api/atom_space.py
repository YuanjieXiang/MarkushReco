# -*- coding: utf-8 -*-
"""Coordinate space of ``molecules[].atoms`` — one declaration, one interpreter.

The bug this module removes
---------------------------
``tools/pipeline_annotator/backend/adapters_impl/mol.py`` builds a ``MolGraph`` with
``image_shape=(ch, cw)`` (the *crop* size), and ``MolGraph.from_pred`` converts the
model's normalised output into **crop pixels** before it is serialised.  The document
pipeline (``tri_branch_router``) then read those numbers as if they were normalised
0..1 ratios and multiplied them by the box size again — a 150 px atom landed around
30 000 px, so atom/label collision filtering never fired and atom glyphs ("O", "Cl",
"CF3" ...) were kept as labels.

Stored convention (what producers must write)
---------------------------------------------
``molecules[].atoms[i]["x"|"y"]`` are **pixels relative to ``crop_box``** (top-left
origin), and the payload declares ``atom_space: "crop_px"``.  Normalised payloads are
still understood: ``atom_space: "normalized"`` means 0..1 ratios of ``crop_box``.

Legacy payloads (written before the declaration existed) carry no ``atom_space`` key;
they are recognised by range — an atom coordinate above 1.0 cannot be a ratio.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

ATOM_SPACE_KEY = "atom_space"
ATOM_SPACE_CROP_PX = "crop_px"
ATOM_SPACE_NORMALIZED = "normalized"
ATOM_SPACES = (ATOM_SPACE_CROP_PX, ATOM_SPACE_NORMALIZED)

__all__ = [
    "ATOM_SPACE_KEY",
    "ATOM_SPACE_CROP_PX",
    "ATOM_SPACE_NORMALIZED",
    "ATOM_SPACES",
    "atom_space_of",
    "atoms_crop_px",
    "crop_origin",
    "crop_size",
    "mark_crop_px",
]


def _box_of(mol: Optional[Dict[str, Any]], key: str) -> Optional[List[float]]:
    if not isinstance(mol, dict):
        return None
    box = mol.get(key)
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        return [float(v) for v in box]
    except (TypeError, ValueError):
        return None


def crop_origin(mol: Optional[Dict[str, Any]]) -> Tuple[float, float]:
    """Top-left corner of the box the atom coordinates are relative to."""
    for key in ("crop_box", "bbox"):
        box = _box_of(mol, key)
        if box is not None:
            return box[0], box[1]
    return 0.0, 0.0


def crop_size(mol: Optional[Dict[str, Any]]) -> Tuple[float, float]:
    """Width/height of the crop box, falling back to the bbox, then to its extent."""
    for key in ("crop_box", "bbox"):
        box = _box_of(mol, key)
        if box is not None and box[2] > box[0] and box[3] > box[1]:
            return box[2] - box[0], box[3] - box[1]
    box = _box_of(mol, "bbox")
    if box is not None:
        return box[2], box[3]
    return 1.0, 1.0


def _coords(mol: Optional[Dict[str, Any]]) -> List[Tuple[float, float]]:
    atoms = (mol or {}).get("atoms") or []
    out: List[Tuple[float, float]] = []
    for atom in atoms:
        if not isinstance(atom, dict):
            continue
        try:
            out.append((float(atom.get("x", 0.0) or 0.0), float(atom.get("y", 0.0) or 0.0)))
        except (TypeError, ValueError):
            continue
    return out


def atom_space_of(mol: Optional[Dict[str, Any]]) -> str:
    """Declared space, else inferred from the value range (legacy payloads)."""
    declared = (mol or {}).get(ATOM_SPACE_KEY) if isinstance(mol, dict) else None
    if declared in ATOM_SPACES:
        return str(declared)
    coords = _coords(mol)
    if not coords:
        return ATOM_SPACE_CROP_PX
    if all(0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 for x, y in coords):
        return ATOM_SPACE_NORMALIZED
    return ATOM_SPACE_CROP_PX


def atoms_crop_px(mol: Optional[Dict[str, Any]]) -> List[Tuple[float, float]]:
    """Atom coordinates in ``crop_box`` pixels, whatever the payload declared."""
    coords = _coords(mol)
    if not coords:
        return []
    if atom_space_of(mol) == ATOM_SPACE_NORMALIZED:
        w, h = crop_size(mol)
        return [(x * w, y * h) for x, y in coords]
    return coords


def mark_crop_px(mol: Dict[str, Any]) -> Dict[str, Any]:
    """Stamp a freshly produced molecule payload with its coordinate space."""
    if isinstance(mol, dict):
        mol[ATOM_SPACE_KEY] = ATOM_SPACE_CROP_PX
    return mol
