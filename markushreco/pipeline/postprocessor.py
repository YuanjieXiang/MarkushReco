# -*- coding: utf-8 -*-
"""Markush Unified Postprocessing Pipeline Orchestrator.

Architecture:
1. Category 1: Default Postprocessing + Chemical Heuristics (MolRecognition.default_postprocess)
2. Category 3: Multimodal Corrections (CorrectionPipeline: OCR Competition & Wavy Cleavage Snapping)
3. Category 2: Markush Structure Integration (MarkushIntegrator: Brackets, Crossing Bonds, Position Variations)
4. Serialization: Read-only canonical CXSMILES and MolRecBench generation
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

from markushreco.pipeline.schemas import (
    MolPredDict,
    RepeatUnitDict,
    PositionVariationDict,
    AttachmentPointDict,
)
from markushreco.vision.models.MolRecognition import MolRecognition
from markushreco.corrections import (
    CorrectionConfig,
    CorrectionPipeline,
    normalize_atom_labels_and_attachments,
)
from markushreco.markush import (
    MarkushIntegrator,
    integrate_position_variations,
    extract_brackets_and_repeat_units,
)
from markushreco.chemistry.serialization.convert2cxsmiles import convert_to_cxsmiles
from markushreco.pipeline.universal_repair import apply_universal_repairs, has_markush_features
from markushreco.pipeline.attach_matcher import match_attach_polygons_to_terminal_atoms
from markushreco.vision.adapters.molscribe import fix_molscribe_nc_misrecognition
from markushreco.chemistry.variations.fragment_filter import filter_noise_fragments as _filter_noise_fragments

from markushreco.pipeline.subscript_ocr import (
    _normalize_subscript_case,
    _normalize_box,
    _trim_subscript_by_position,
    _run_early_subscript_ocr,
    _process_subscript_ocr,
    _extract_atom_text_anchors,
)

logger = logging.getLogger(__name__)

# Backward compatibility aliases
_match_attach_polygons_to_terminal_carbons = match_attach_polygons_to_terminal_atoms
_fix_ocsr_nc_misrecognition = fix_molscribe_nc_misrecognition
apply_position_variations_stage = integrate_position_variations
apply_repeat_units_stage = extract_brackets_and_repeat_units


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
    correction_config: Optional[CorrectionConfig] = None,
) -> Tuple[
    MolPredDict,
    List[RepeatUnitDict],
    List[PositionVariationDict],
    Dict[str, Any],
    List[AttachmentPointDict],
]:
    """Master orchestrator executing default processing, multimodal corrections, and Markush integration."""
    # Stage 1: Default Postprocessing + Chemical Heuristics (pure single-molecule rules)
    shape = orig_img.shape[:2] if orig_img is not None else None
    mol_pred, universal_stats = apply_universal_repairs(
        mol_pred,
        image_shape=shape,
        dedup_coincident_atoms_flag=dedup_coincident_atoms,
        dedup_thr_px=dedup_thr_px,
        filter_noise_fragments_flag=False,
        normalize_explicit_hydrogen_flag=normalize_explicit_hydrogen,
    )
    mol_pred = MolRecognition.default_postprocess(
        mol_pred,
        img_rgb=orig_img,
        image_shape=shape,
        dedup_thr_px=dedup_thr_px,
    )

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
        if isinstance(mol_pred, dict):
            from markushreco.corrections import CorrectionStats
            dumped = CorrectionStats().model_dump()
            dumped.update(universal_stats)
            mol_pred["_correction_stats"] = dumped
            mol_pred["_repair_stats"] = dumped
        return mol_pred, [], [], {}, []

    # Stage 2: Multimodal Corrections (OCR text competition & wavy cleavage snapping)
    cfg = correction_config or CorrectionConfig(
        ocr_repair_mode=ocr_repair_mode,
        enable_wavy_snapping=True,
        enable_dashed_snapping=True,
        enable_terminal_snapping=True,
        normalize_r_labels=True,
        filter_noise_fragments=False,
    )
    pipeline = CorrectionPipeline(cfg)
    mol_pred, attachment_points, subst_debug, stats = pipeline.apply(
        mol_pred=mol_pred,
        orig_img=orig_img,
        attach_polys=attach_polys,
        text_recognizer=text_recognizer,
        unified_detector=unified_detector,
        precomputed_subst_ocr=precomputed_subst_ocr,
        text_det_result=text_det_result,
    )
    if isinstance(mol_pred, dict):
        dumped = stats.model_dump()
        dumped.update(universal_stats)
        mol_pred["_correction_stats"] = dumped
        mol_pred["_repair_stats"] = dumped

    # Stage 3: Markush Structure Integration (Brackets, Crossing Bonds, Position Variations)
    mol_pred, repeat_units, pos_variations, attachment_points = MarkushIntegrator.integrate(
        mol_pred=mol_pred,
        orig_img=orig_img,
        pair_info=pair_info,
        attachment_points=attachment_points,
        text_recognizer=text_recognizer,
        early_ocr_map=early_ocr_map,
        prune_placeholders=prune_placeholders,
        filter_noise_fragments=filter_noise_fragments,
    )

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
    correction_config: Optional[CorrectionConfig] = None,
) -> Tuple[
    str,
    MolPredDict,
    Optional[List[RepeatUnitDict]],
    Optional[List[PositionVariationDict]],
    Dict[str, Any],
    List[AttachmentPointDict],
]:
    """Primary facade: executes postprocessing stages and serializes to CXSMILES in read-only mode."""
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
        correction_config=correction_config,
    )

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
