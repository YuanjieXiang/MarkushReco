"""Markush Topological Postprocessing Assembly Module (Post-processor).

Assembles and normalizes molecular graphs across 4 core stages:
- Step 1: Universal Repair (early execution: dedup, noise filter, NC fix, element pruning, explicit H, chirality)
- Step 2: OCR Competition & Label Normalization
- Step 3: Position Variations & Placeholder Pruning
- Step 4: Repeat Units & Composite Parsing

Endpoint: outputs canonical single-source-of-truth mol_pred, driving visualizations and pure read-only CXSMILES.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

from markushreco.pipeline.schemas import (
    MolPredDict,
    RepeatUnitDict,
    PositionVariationDict,
    AttachmentPointDict,
)
from markushreco.chemistry.variations import position_variation, frequency_variation
from markushreco.chemistry.variations.fragment_filter import filter_noise_fragments as _filter_noise_fragments
from markushreco.chemistry.variations.substituent_variation import apply_substituent_variations
from markushreco.chemistry.serialization.convert2cxsmiles import convert_to_cxsmiles
from markushreco.chemistry.serialization.cxsmiles_helpers import _parse_superatom_repeat_variation
from markushreco.core.constants import is_markush_rgroup_label
from markushreco.pipeline.subscript_ocr import (
    _normalize_subscript_case,
    _normalize_box,
    _trim_subscript_by_position,
    _run_early_subscript_ocr,
    _process_subscript_ocr,
    _extract_atom_text_anchors,
)
from markushreco.vision.adapters.molscribe import (
    fix_molscribe_nc_misrecognition,
    _fix_ocsr_nc_misrecognition,
)
from markushreco.pipeline.universal_repair import apply_universal_repairs, has_markush_features
from markushreco.pipeline.attach_matcher import match_attach_polygons_to_terminal_atoms

logger = logging.getLogger(__name__)

_RE_PREFIX_DIGITS = re.compile(r'^(\d+)(.+)$')

# Backward compatibility alias export
_match_attach_polygons_to_terminal_carbons = match_attach_polygons_to_terminal_atoms


def normalize_atom_labels_and_attachments(
    mol_pred: MolPredDict,
    attachment_points: List[AttachmentPointDict],
) -> Tuple[MolPredDict, List[AttachmentPointDict]]:
    """Step 2.3: Standardize atom symbols and attachment labels.

    1. Strip leading digits (e.g. 1R1 -> R1, 1* -> *, 1R -> R);
    2. Set atom_symbol of true attachment atoms to '*' and label to normalized string;
    3. Degree guard: if atom is marked _AP/AP but degree != 1, fall back to carbon 'C';
    4. Filter attachment_points list, pruning invalid points with degree != 1 or OCR-overridden atoms.
    """
    atoms = mol_pred.get("atoms", [])
    bonds = mol_pred.get("bonds", [])
    if not atoms:
        return mol_pred, []

    # Compute atom degrees
    atom_degrees = [0] * len(atoms)
    for b in bonds:
        ep = b.get("endpoint_atoms", (b.get("source"), b.get("target")))
        try:
            u, v = int(ep[0]), int(ep[1])
        except (TypeError, ValueError, IndexError):
            continue
        if 0 <= u < len(atoms):
            atom_degrees[u] += 1
        if 0 <= v < len(atoms):
            atom_degrees[v] += 1

    # Build attachment index mapping (skipping generic _AP on OCR-overridden non-AP atoms)
    ap_by_idx: Dict[int, str] = {}
    valid_aps: List[AttachmentPointDict] = []
    for ap in attachment_points:
        idx = ap.get("atom_idx")
        if idx is not None and 0 <= idx < len(atoms):
            raw_lbl = str(ap.get("label", "_AP")).strip("[]").strip()
            if atoms[idx].get("ocr_overridden") and raw_lbl in ("_AP", "AP", "*"):
                cur_sym = str(atoms[idx].get("atom_symbol", "")).strip("[]").strip()
                if cur_sym not in ("", "*", "_AP", "AP"):
                    continue
            if atom_degrees[idx] == 1 or raw_lbl not in ("_AP", "AP"):
                ap_by_idx[idx] = raw_lbl
                valid_aps.append({"atom_idx": idx, "label": raw_lbl})

    # Normalize atom symbols and labels
    for i, a in enumerate(atoms):
        raw_sym = str(a.get("atom_symbol", a.get("symbol", ""))).strip()
        raw_lbl = str(a.get("label", "")).strip()

        inner_sym = raw_sym[1:-1] if raw_sym.startswith("[") and raw_sym.endswith("]") else raw_sym
        inner_lbl = raw_lbl[1:-1] if raw_lbl.startswith("[") and raw_lbl.endswith("]") else raw_lbl

        # 1* -> R1
        if inner_sym.endswith("*") and inner_sym[:-1].isdigit():
            inner_sym = "R" + inner_sym[:-1]
        if inner_lbl.endswith("*") and inner_lbl[:-1].isdigit():
            inner_lbl = "R" + inner_lbl[:-1]

        # Strip prefix digits 1R1 -> R1
        m_sym = _RE_PREFIX_DIGITS.match(inner_sym)
        if m_sym and is_markush_rgroup_label(m_sym.group(2)):
            inner_sym = m_sym.group(2)
        m_lbl = _RE_PREFIX_DIGITS.match(inner_lbl)
        if m_lbl and is_markush_rgroup_label(m_lbl.group(2)):
            inner_lbl = m_lbl.group(2)

        # Attachment matching
        if i in ap_by_idx:
            ap_lbl = ap_by_idx[i]
            cand_r = inner_lbl or (inner_sym if is_markush_rgroup_label(inner_sym) else "")
            a["atom_symbol"] = "*"
            if ap_lbl not in ("*", "_AP"):
                a["label"] = ap_lbl
            elif cand_r and is_markush_rgroup_label(cand_r):
                a["label"] = cand_r
                for vap in valid_aps:
                    if vap.get("atom_idx") == i:
                        vap["label"] = cand_r
            else:
                a["label"] = "_AP"
            a["attachment_point"] = True
            continue

        # Degree guard: if marked _AP/AP but degree != 1, fall back to C
        if (inner_lbl in ("_AP", "AP") or inner_sym == "_AP") and atom_degrees[i] != 1:
            a["atom_symbol"] = "C"
            if "symbol" in a:
                a["symbol"] = "C"
            a["label"] = ""
            a["attachment_point"] = False
            continue

        # Standard Markush variable label (e.g. R1, X); trivalent B (degree >= 3) is Boron element
        effective_lbl = inner_lbl or (inner_sym if is_markush_rgroup_label(inner_sym) else "")
        if effective_lbl == "B" and atom_degrees[i] >= 3:
            a["atom_symbol"] = "B"
            a["label"] = ""
            a["attachment_point"] = False
            continue

        if effective_lbl and is_markush_rgroup_label(effective_lbl):
            a["atom_symbol"] = "*"
            a["label"] = effective_lbl
            a["attachment_point"] = True
        elif inner_sym == "*":
            a["atom_symbol"] = "*"
            a["label"] = effective_lbl or "_AP"
            a["attachment_point"] = True
        else:
            if inner_lbl:
                a["label"] = inner_lbl

    return mol_pred, valid_aps


def apply_position_variations_stage(
    orig_img: np.ndarray,
    mol_pred: MolPredDict,
    prune_placeholders: bool = False,
    repeat_units: Optional[List[RepeatUnitDict]] = None,
    attachment_points: Optional[List[AttachmentPointDict]] = None,
) -> Tuple[MolPredDict, List[PositionVariationDict], Optional[List[RepeatUnitDict]], Optional[List[AttachmentPointDict]]]:
    """Step 3: Extract position variations and execute physical placeholder pruning."""
    pos_variations = position_variation.extract_position_variations(orig_img, mol_pred)
    if not pos_variations and mol_pred.get("position_variations"):
        pos_variations = mol_pred["position_variations"]
    if not pos_variations:
        return mol_pred, [], repeat_units, attachment_points

    # Calculate ring candidate vacancies
    for pv in pos_variations:
        pv["candidate_atoms"] = position_variation.calculate_ring_vacancies(
            mol_pred.get("atoms", []),
            mol_pred.get("bonds", []),
            pv.get("ring_atoms", []),
            pv.get("branch_nodes", []),
        )

    # Prune in-ring placeholder carbon atoms (if prune_placeholders enabled)
    if prune_placeholders:
        mol_pred["atoms"], mol_pred["bonds"], pos_variations, _, repeat_units = (
            position_variation.prune_position_variation_placeholders(
                mol_pred.get("atoms", []),
                mol_pred.get("bonds", []),
                pos_variations,
                repeat_units=repeat_units,
                attachment_points=attachment_points,
            )
        )
        mol_pred["_placeholders_pruned"] = True

    return mol_pred, pos_variations, repeat_units, attachment_points


def apply_repeat_units_stage(
    orig_img: np.ndarray,
    mol_pred: MolPredDict,
    pair_info: Dict[str, Any],
    text_recognizer: Any,
    early_ocr_map: Optional[Dict[str, str]] = None,
    position_variations: Optional[List[PositionVariationDict]] = None,
) -> Tuple[MolPredDict, List[RepeatUnitDict]]:
    """Step 4: Extract repeat units and expand condensed composite atoms (e.g. (CH2)3, (Ra)1)."""
    repeat_units = frequency_variation.extract_repeat_units(
        orig_img, mol_pred, pair_info, position_variations=position_variations
    )

    # Bracket subscript OCR
    repeat_units = _process_subscript_ocr(
        orig_img, pair_info, repeat_units, text_recognizer,
        early_ocr_map=early_ocr_map,
    )

    # Expand condensed composite atoms (e.g. (CH2)3, [(CH2)m])
    for i, a in enumerate(mol_pred.get("atoms", [])):
        raw_sym = str(a.get("atom_symbol", a.get("symbol", ""))).strip()
        raw_lbl = str(a.get("label", "") or "").strip()
        cand_sym = raw_lbl if (raw_sym in ("*", "[*]") and raw_lbl) else raw_sym
        repeat_var = _parse_superatom_repeat_variation(cand_sym)
        if repeat_var is not None:
            inner_formula, subscript_label = repeat_var
            if inner_formula.upper() in ("CH2", "C", "[CH2]", "CH") and subscript_label.isalpha():
                a["atom_symbol"] = "C"
                a["label"] = None
                a["attachment_point"] = False
            else:
                a["atom_symbol"] = "*"
                a["label"] = inner_formula
                a["attachment_point"] = True
            repeat_units.append({
                "inside_atoms": [i],
                "subscript_label": subscript_label,
                "bracket_type": "SRU",
            })

    return mol_pred, repeat_units


def postprocess_mol_pred(
    orig_img: np.ndarray,
    mol_pred: MolPredDict,
    pair_info: Optional[Dict[str, Any]] = None,
    attach_polys: Optional[Sequence[Any]] = None,
    early_ocr_map: Optional[Dict[str, str]] = None,
    text_recognizer: Any = None,
    unified_detector: Any = None,
    ocr_repair_mode: str = "competitive",
    precomputed_subst_ocr: Optional[List[Dict[str, Any]]] = None,
    text_det_result: Optional[Any] = None,
    filter_noise_fragments: bool = True,
    prune_placeholders: bool = False,
    connect_position_variations: bool = False,
    b_as_element: bool = False,
    dedup_coincident_atoms: bool = True,
    normalize_explicit_hydrogen: bool = True,
    dedup_thr_px: float = 2.0,
    image_name: str = "",
) -> Tuple[
    MolPredDict,
    List[RepeatUnitDict],
    List[PositionVariationDict],
    Dict[str, Any],
    List[AttachmentPointDict],
]:
    """Master orchestrator: executes 4 core stages, producing single-truth canonical mol_pred."""
    # Step 1: Universal repair (early execution; small carbon noise filter deferred after PV)
    mol_pred, repair_stats = apply_universal_repairs(
        mol_pred,
        image_shape=orig_img.shape[:2] if orig_img is not None else None,
        dedup_coincident_atoms_flag=dedup_coincident_atoms,
        dedup_thr_px=dedup_thr_px,
        filter_noise_fragments_flag=False,
        normalize_explicit_hydrogen_flag=normalize_explicit_hydrogen,
        normalize_chiral=True,
        prune_heavy_elements_flag=True,
    )
    if isinstance(mol_pred, dict):
        mol_pred["_repair_stats"] = repair_stats
    if repair_stats.get("deduped") or repair_stats.get("h_normalized"):
        img_label = f"{image_name} " if image_name else ""
        print(f"[INFO] {img_label}Postprocessing: merged {repair_stats.get('deduped', 0)} coincident atoms / {repair_stats.get('h_normalized', 0)} explicit H")

    brackets_arg = (
        pair_info.get("bracket_boxes")
        if (isinstance(pair_info, dict) and "bracket_boxes" in pair_info)
        else pair_info
    )
    text_dets_arg = text_det_result if text_det_result is not None else precomputed_subst_ocr

    # Fast-exit branch for standard single molecules
    if not has_markush_features(
        mol_pred,
        brackets=brackets_arg,
        attach_polys=attach_polys,
        text_detections=text_dets_arg,
        orig_img=orig_img,
    ):
        if filter_noise_fragments:
            mol_pred, _, _ = _filter_noise_fragments(mol_pred, [])
        mol_pred["position_variations"] = []
        mol_pred["repeat_units"] = []
        mol_pred["attachment_points"] = []
        return mol_pred, [], [], {}, []

    # Step 2: OCR competition and label normalization (OCR runs before attachment matching so reindexing is safe)
    subst_debug = {}
    if ocr_repair_mode != "off" and orig_img is not None and (
        precomputed_subst_ocr is not None or (unified_detector and text_recognizer)
    ):
        mol_pred, subst_debug = apply_substituent_variations(
            orig_img, mol_pred, unified_detector, text_recognizer,
            return_debug=True,
            repeat_units=[],
            position_variations=[],
            repair_mode=ocr_repair_mode,
            raw_ocr_boxes=precomputed_subst_ocr,
            text_det_result=text_det_result,
        )

    attachment_points = _match_attach_polygons_to_terminal_carbons(
        polygons=attach_polys or [],
        mol_pred=mol_pred,
        image_shape=orig_img.shape[:2] if orig_img is not None else (1000, 1000),
    )

    mol_pred, attachment_points = normalize_atom_labels_and_attachments(
        mol_pred, attachment_points
    )

    # Step 3: Position variations and placeholder pruning
    mol_pred, pos_variations, _, attachment_points = apply_position_variations_stage(
        orig_img, mol_pred,
        prune_placeholders=prune_placeholders,
        repeat_units=None,
        attachment_points=attachment_points,
    )
    if filter_noise_fragments:
        mol_pred, pos_variations, _ = _filter_noise_fragments(mol_pred, pos_variations)

    # Step 4: Repeat units and composite parsing
    mol_pred, repeat_units = apply_repeat_units_stage(
        orig_img, mol_pred,
        pair_info=pair_info or {},
        text_recognizer=text_recognizer,
        early_ocr_map=early_ocr_map,
        position_variations=pos_variations,
    )

    # Persist results into mol_pred dictionary itself
    mol_pred["position_variations"] = pos_variations
    mol_pred["repeat_units"] = repeat_units
    mol_pred["attachment_points"] = attachment_points

    return mol_pred, repeat_units, pos_variations, subst_debug, attachment_points


def finalize_mol_pred_to_cxsmiles(
    orig_img: np.ndarray,
    mol_pred: MolPredDict,
    pair_info: Dict[str, Any],
    attach_polys: Sequence[Any],
    early_ocr_map: Optional[Dict[str, str]],
    text_recognizer: Any,
    unified_detector: Any,
    expand_superatoms: bool,
    filter_noise_fragments: bool = True,
    image_name: str = "",
    ocr_repair_mode: str = "competitive",
    b_as_element: bool = True,
    precomputed_subst_ocr: Optional[List[Dict[str, Any]]] = None,
    text_det_result: Optional[Any] = None,
    prune_placeholders: bool = False,
    connect_position_variations: bool = False,
    include_occupied_ring_atoms: bool = False,
    dedup_coincident_atoms: bool = True,
    normalize_explicit_hydrogen: bool = True,
    dedup_thr_px: float = 2.0,
) -> Tuple[
    str,
    MolPredDict,
    Optional[List[RepeatUnitDict]],
    Optional[List[PositionVariationDict]],
    Dict[str, Any],
    List[AttachmentPointDict],
]:
    """Primary facade: executes 4-stage postprocessing and outputs CXSMILES in read-only mode.

    :return: (cxsmi, mol_pred, repeat_units, pos_variations, subst_debug, attachment_points)
    """
    mol_pred, repeat_units, pos_variations, subst_debug, attachment_points = postprocess_mol_pred(
        orig_img=orig_img,
        mol_pred=mol_pred,
        pair_info=pair_info,
        attach_polys=attach_polys,
        early_ocr_map=early_ocr_map,
        text_recognizer=text_recognizer,
        unified_detector=unified_detector,
        ocr_repair_mode=ocr_repair_mode,
        precomputed_subst_ocr=precomputed_subst_ocr,
        text_det_result=text_det_result,
        filter_noise_fragments=filter_noise_fragments,
        prune_placeholders=prune_placeholders,
        connect_position_variations=connect_position_variations,
        b_as_element=b_as_element,
        dedup_coincident_atoms=dedup_coincident_atoms,
        normalize_explicit_hydrogen=normalize_explicit_hydrogen,
        dedup_thr_px=dedup_thr_px,
        image_name=image_name,
    )

    # Pure read-only serialization
    cxsmi = convert_to_cxsmiles(
        mol_pred,
        repeat_units=repeat_units,
        position_variations=pos_variations,
        attachment_points=attachment_points,
        expand_superatoms=expand_superatoms,
        b_as_element=b_as_element,
        prune_placeholders=prune_placeholders,
        connect_position_variations=connect_position_variations,
        include_occupied_ring_atoms=include_occupied_ring_atoms,
    )

    return cxsmi, mol_pred, repeat_units, pos_variations, subst_debug, attachment_points


# Backward compatibility alias
_finalize_mol_pred_to_cxsmiles = finalize_mol_pred_to_cxsmiles
