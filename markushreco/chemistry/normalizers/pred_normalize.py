# -*- coding: utf-8 -*-
"""Compatibility Facade for Chemical Normalization of Model Predictions.

Maintains 100% backward compatibility for call sites using dedup_coincident_atoms,
normalize_explicit_hydrogen, normalize_chirality, and normalize_prediction.
"""

from typing import Any, Dict, Tuple

from markushreco.chemistry.normalizers.chem_normalizer import (
    _H_NORMALIZABLE_ELEMENTS,
    dedup_coincident_atoms,
    normalize_chirality,
    normalize_explicit_hydrogen,
)


def normalize_prediction(
    mol_pred: Dict[str, Any],
    image_shape=None,
    dedup: bool = True,
    normalize_h: bool = True,
    normalize_chiral: bool = True,
    dedup_thr_px: float = 2.0,
) -> Tuple[Dict[str, Any], Dict[str, int]]:
    """Execute deduplication, chirality normalization, and explicit hydrogen normalization sequentially.

    Returns (mol_pred, stats_dict).
    """
    stats = {"deduped": 0, "chiral_normalized": 0, "h_normalized": 0}
    if not isinstance(mol_pred, dict):
        return mol_pred, stats
    if dedup:
        mol_pred, n = dedup_coincident_atoms(mol_pred, image_shape=image_shape, thr_px=dedup_thr_px)
        stats["deduped"] = n
    if normalize_chiral:
        mol_pred, n = normalize_chirality(mol_pred)
        stats["chiral_normalized"] = n
    if normalize_h:
        mol_pred, n = normalize_explicit_hydrogen(mol_pred)
        stats["h_normalized"] = n
    return mol_pred, stats


__all__ = [
    "dedup_coincident_atoms",
    "normalize_explicit_hydrogen",
    "normalize_chirality",
    "normalize_prediction",
    "_H_NORMALIZABLE_ELEMENTS",
]
