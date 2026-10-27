# -*- coding: utf-8 -*-
"""Universal Repair Stage (Step 1).

Core principle: apply general chemical/geometric fixes as early as possible.
All context-free geometric and chemical repairs (coincident atom dedup, noise filtering,
NC misrecognition repair, heavy element pruning, explicit H and chirality normalization)
are executed immediately upon graph decoding, ensuring downstream stages consume clean graphs.
"""

from __future__ import annotations

import copy
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from markushreco.core.constants import (
    EXCLUDED_HEAVY_RADIOACTIVE_ELEMENTS,
    is_markush_rgroup_label,
)
from markushreco.chemistry.normalizers.chem_normalizer import (
    dedup_coincident_atoms,
    normalize_chirality,
    normalize_explicit_hydrogen,
)
from markushreco.chemistry.variations.fragment_filter import (
    filter_noise_fragments as _filter_noise_fragments,
)
from markushreco.vision.adapters.molscribe import _fix_ocsr_nc_misrecognition

logger = logging.getLogger(__name__)


def prune_excluded_heavy_elements(mol_pred: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    """Prune and remap impossible radioactive/actinide/lanthanide elements in drug Markush scaffolds.
    
    Rules:
    1. If symbol is 'Ra', 'U', etc., representing Markush variables ($R_a$, $U$),
       normalize to Markush placeholders to prevent RDKit parser failure on Radium/Uranium;
    2. Otherwise restore unparseable radioactive heavy atoms to base carbon 'C'.
    """
    atoms = mol_pred.get("atoms", [])
    if not atoms:
        return mol_pred, 0

    count = 0
    for a in atoms:
        raw_sym = str(a.get("atom_symbol", a.get("symbol", ""))).strip("[]").strip()
        raw_lbl = str(a.get("label", "")).strip("[]").strip()
        target_sym = raw_lbl or raw_sym

        if target_sym in EXCLUDED_HEAVY_RADIOACTIVE_ELEMENTS:
            count += 1
            if is_markush_rgroup_label(target_sym):
                # Legitimate Markush variable (e.g. Ra substituent, U variable)
                a["atom_symbol"] = "*"
                a["label"] = target_sym
                a["attachment_point"] = True
                logger.debug("Heavy element pruning: remap %s to Markush variable (*, label=%s)", target_sym, target_sym)
            else:
                # Isolated noise heavy atom, fallback to carbon
                a["atom_symbol"] = "C"
                if "symbol" in a:
                    a["symbol"] = "C"
                a["label"] = ""
                logger.debug("Heavy element pruning: fallback impossible heavy element %s to C", target_sym)

    return mol_pred, count


def has_markush_features(
    mol_pred: Dict[str, Any],
    brackets: Optional[Sequence[Any]] = None,
    attach_polys: Optional[Sequence[Any]] = None,
    text_detections: Optional[Sequence[Any]] = None,
    orig_img: Optional[np.ndarray] = None,
) -> bool:
    """Quick check whether molecular prediction contains Markush variation features.
    
    If no Markush features exist, molecule is a standard single structure ready for serialization.
    """
    if brackets:
        try:
            if len(brackets) > 0:
                return True
        except TypeError:
            return True
    if attach_polys:
        try:
            if len(attach_polys) > 0:
                return True
        except TypeError:
            return True
    if text_detections is not None:
        boxes = getattr(text_detections, "boxes", None)
        if boxes is not None:
            if len(boxes) > 0:
                return True
        else:
            try:
                if len(text_detections) > 0:
                    return True
            except TypeError:
                return True

    atoms = mol_pred.get("atoms", [])
    for a in atoms:
        sym = str(a.get("atom_symbol", a.get("symbol", ""))).strip("[]").strip()
        lbl = str(a.get("label", "")).strip("[]").strip()
        if sym in ("*", "_AP", "AP") or lbl in ("*", "_AP", "AP"):
            return True
        if is_markush_rgroup_label(sym) or is_markush_rgroup_label(lbl):
            return True
        if "(" in sym or ")" in sym:
            return True

    if mol_pred.get("position_variations"):
        return True
    if mol_pred.get("repeat_units"):
        return True

    # Check potential geometric position variations
    try:
        from markushreco.chemistry.variations.position_variation import extract_position_variations
        pvs = extract_position_variations(orig_img, mol_pred)
        mol_pred["position_variations"] = pvs
        mol_pred["_pv_extracted_with_img"] = (orig_img is not None)
        if pvs:
            return True
    except Exception:
        pass

    return False


def apply_universal_repairs(
    mol_pred: Dict[str, Any],
    image_shape: Optional[Tuple[int, int]] = None,
    dedup_coincident_atoms_flag: bool = True,
    dedup_thr_px: float = 2.0,
    filter_noise_fragments_flag: bool = True,
    normalize_explicit_hydrogen_flag: bool = True,
    normalize_chiral: bool = True,
    prune_heavy_elements_flag: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Step 1: Execute universal repairs early.
    
    Executed sequentially:
    1. NC misrecognition fix (_fix_ocsr_nc_misrecognition)
    2. Coincident atom deduplication (dedup_coincident_atoms)
    3. Noisy small carbon fragment filter (filter_noise_fragments)
    4. Heavy element pruning (prune_excluded_heavy_elements)
    5. Explicit hydrogen normalization (normalize_explicit_hydrogen)
    6. Chirality normalization (normalize_chirality)
    
    :return: (mol_pred, repair_stats)
    """
    stats: Dict[str, Any] = {
        "deduped": 0,
        "noise_removed": 0,
        "heavy_pruned": 0,
        "h_normalized": 0,
        "chiral_normalized": 0,
    }

    if not isinstance(mol_pred, dict) or not mol_pred.get("atoms"):
        return mol_pred, stats

    # 1. NC misrecognition fix
    if not mol_pred.get("_nc_fixed"):
        mol_pred = _fix_ocsr_nc_misrecognition(mol_pred)
        mol_pred["_nc_fixed"] = True

    # 2. Coincident atom deduplication
    if dedup_coincident_atoms_flag:
        atoms_len = len(mol_pred.get("atoms", []))
        dedup_sig = (atoms_len, image_shape, dedup_thr_px)
        if mol_pred.get("_dedup_sig") == dedup_sig:
            n_dedup = 0
        else:
            mol_pred, n_dedup = dedup_coincident_atoms(
                mol_pred, image_shape=image_shape, thr_px=dedup_thr_px
            )
            mol_pred["_dedup_sig"] = (len(mol_pred.get("atoms", [])), image_shape, dedup_thr_px)
        stats["deduped"] = n_dedup

    # 3. Noisy carbon fragment filter
    if filter_noise_fragments_flag:
        pos_vars = mol_pred.get("position_variations", [])
        mol_pred, _, filter_debug = _filter_noise_fragments(mol_pred, pos_vars)
        if filter_debug:
            stats["noise_removed"] = filter_debug.get("removed_atom_count", 0)

    # 4. Heavy element pruning
    if prune_heavy_elements_flag:
        mol_pred, n_heavy = prune_excluded_heavy_elements(mol_pred)
        stats["heavy_pruned"] = n_heavy

    # 5. Explicit hydrogen normalization
    if normalize_explicit_hydrogen_flag:
        mol_pred, n_h = normalize_explicit_hydrogen(mol_pred)
        stats["h_normalized"] = n_h

    # 6. Chirality normalization
    if normalize_chiral:
        mol_pred, n_chiral = normalize_chirality(mol_pred)
        stats["chiral_normalized"] = n_chiral

    return mol_pred, stats
