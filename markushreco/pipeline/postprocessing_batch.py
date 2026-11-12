# -*- coding: utf-8 -*-
"""Standalone batch topological postprocessing and formatting.

Decoupled from markush_pipeline.py to maintain architectural modularity (< 300 lines).
Handles:
1. Topological postprocessing to CXSMILES via finalize_mol_pred_to_cxsmiles (with early universal repair)
2. Error handling with fallback to unnormalized predictions
3. Formatting to MolRecBench (carbon dict and smiles record)
4. Prediction caching and asynchronous visualization dispatch
"""

import logging
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

from markushreco.core.exceptions import PipelineExecutionError
from markushreco.core.utils import pred_cache
from markushreco.pipeline.formatters import (
    create_empty_carbon_dict,
    create_empty_smiles_record,
    format_to_molrecbench,
)
from markushreco.pipeline.postprocessor import finalize_mol_pred_to_cxsmiles
from markushreco.pipeline.schemas import (
    MolRecBenchCarbonDict,
    MolRecBenchSmilesRecord,
    PostprocessOptions,
    clone_mol_pred,
)
from markushreco.pipeline.visualizer import PipelineVisualizer

logger = logging.getLogger(__name__)


def _process_batch_postprocess(
    batch_start: int,
    batch_end: int,
    batch_imgs: List[Optional[np.ndarray]],
    image_names: Optional[List[str]],
    bracket_pair_infos: List[Dict[str, Any]],
    bracket_det_results: List[Any],
    attach_det_results: List[Any],
    text_det_results: List[Any],
    early_ocr_maps: List[Dict[str, str]],
    precomputed_subst_ocrs: List[List[Tuple[Any, str]]],
    molecule_predictions: List[Dict[str, Any]],
    text_recognizer: Any,
    unified_detector: Any,
    molecule_recognizer: Any,
    visualizer: PipelineVisualizer,
    dedup_coincident_atoms: Union[bool, PostprocessOptions] = True,
    normalize_explicit_hydrogen: bool = True,
    dedup_thr_px: float = 2.0,
    expand_superatoms: bool = True,
    filter_noise_fragments: bool = True,
    expand_position_variations: bool = True,
    ocr_repair_mode: str = "competitive",
    b_as_element: bool = False,
    cache_dir: Optional[str] = None,
    cache_key: Optional[str] = None,
    prune_placeholders: bool = True,
    connect_position_variations: bool = True,
    include_occupied_ring_atoms: bool = False,
    options: Optional[PostprocessOptions] = None,
) -> Tuple[int, int, List[str], List[MolRecBenchCarbonDict], List[MolRecBenchSmilesRecord]]:
    """Standalone batch topological postprocessing and formatting (concurrency-safe with GPU)."""
    if isinstance(dedup_coincident_atoms, PostprocessOptions):
        options = dedup_coincident_atoms
    elif options is None:
        options = PostprocessOptions(
            dedup_coincident_atoms=dedup_coincident_atoms,
            normalize_explicit_hydrogen=normalize_explicit_hydrogen,
            dedup_thr_px=dedup_thr_px, expand_superatoms=expand_superatoms,
            filter_noise_fragments=filter_noise_fragments,
            expand_position_variations=expand_position_variations,
            ocr_repair_mode=ocr_repair_mode, b_as_element=b_as_element,
            cache_dir=cache_dir, cache_key=cache_key,
            prune_placeholders=prune_placeholders,
            connect_position_variations=connect_position_variations,
            include_occupied_ring_atoms=include_occupied_ring_atoms,
        )

    dedup_coincident_atoms = options.dedup_coincident_atoms
    normalize_explicit_hydrogen = options.normalize_explicit_hydrogen
    dedup_thr_px, expand_superatoms = options.dedup_thr_px, options.expand_superatoms
    filter_noise_fragments = options.filter_noise_fragments
    expand_position_variations = options.expand_position_variations
    ocr_repair_mode, b_as_element = options.ocr_repair_mode, options.b_as_element
    cache_dir, cache_key = options.cache_dir, options.cache_key
    prune_placeholders, connect_position_variations = options.prune_placeholders, options.connect_position_variations
    include_occupied_ring_atoms = options.include_occupied_ring_atoms

    corr_cfg = options.correction_config
    if corr_cfg is None and options.correction_preset:
        from markushreco.corrections.presets import get_preset
        corr_cfg = get_preset(options.correction_preset)

    batch_len = batch_end - batch_start
    b_cxsmi: List[str] = [None] * batch_len  # type: ignore
    b_carbon: List[MolRecBenchCarbonDict] = [None] * batch_len  # type: ignore
    b_smiles: List[MolRecBenchSmilesRecord] = [None] * batch_len  # type: ignore

    mol_idx = 0
    for j, (orig_img, pair_info) in enumerate(zip(batch_imgs, bracket_pair_infos)):
        cur_img_id = image_names[batch_start + j] if image_names else f"img_{batch_start + j}"

        if orig_img is None:
            b_cxsmi[j] = "ERROR: Invalid Input"
            b_carbon[j] = create_empty_carbon_dict(cur_img_id)
            b_smiles[j] = create_empty_smiles_record(cur_img_id)
            continue

        if mol_idx >= len(molecule_predictions):
            mol_pred = {"atoms": [], "bonds": [], "smiles": ""}
        else:
            mol_pred = molecule_predictions[mol_idx]
            mol_idx += 1

        # Preserve raw prediction before repair/normalization for fallback mechanism
        _raw_mol_pred = clone_mol_pred(mol_pred) if (dedup_coincident_atoms or normalize_explicit_hydrogen) else None

        # Topological postprocessing to CXSMILES
        cxsmi = ""
        repeat_units, pos_variations, subst_debug, attachment_points = None, None, {}, []
        try:
            cur_attach = attach_det_results[j] if (attach_det_results and j < len(attach_det_results)) else []
            cxsmi, mol_pred, repeat_units, pos_variations, subst_debug, attachment_points = finalize_mol_pred_to_cxsmiles(
                orig_img, mol_pred, pair_info, cur_attach, early_ocr_maps[j],
                text_recognizer, unified_detector, expand_superatoms,
                filter_noise_fragments, cur_img_id,
                ocr_repair_mode=ocr_repair_mode, b_as_element=b_as_element,
                precomputed_subst_ocr=precomputed_subst_ocrs[j],
                text_det_result=text_det_results[j],
                prune_placeholders=prune_placeholders,
                connect_position_variations=connect_position_variations,
                include_occupied_ring_atoms=include_occupied_ring_atoms,
                dedup_coincident_atoms=dedup_coincident_atoms,
                normalize_explicit_hydrogen=normalize_explicit_hydrogen,
                dedup_thr_px=dedup_thr_px,
                correction_config=corr_cfg,
            )
        except Exception as e:
            cxsmi = f"ERROR: {str(e)}"
            logger.error(f"[Pipeline] Topological postprocessing failed for {cur_img_id}: {e}", exc_info=True)
            print(f"[WARNING] Image {cur_img_id} MolScribe-Markush error: {e}")

        # Fallback to unnormalized prediction if normalization prevents serialization
        if _raw_mol_pred is not None and (not cxsmi or cxsmi.startswith("ERROR")):
            try:
                cur_attach = attach_det_results[j] if (attach_det_results and j < len(attach_det_results)) else []
                _c2, _mp2, _ru2, _pv2, _sd2, _ap2 = finalize_mol_pred_to_cxsmiles(
                    orig_img, _raw_mol_pred, pair_info, cur_attach, early_ocr_maps[j],
                    text_recognizer, unified_detector, expand_superatoms,
                    filter_noise_fragments, cur_img_id,
                    ocr_repair_mode=ocr_repair_mode, b_as_element=b_as_element,
                    precomputed_subst_ocr=precomputed_subst_ocrs[j],
                    text_det_result=text_det_results[j],
                    prune_placeholders=prune_placeholders,
                    connect_position_variations=connect_position_variations,
                    include_occupied_ring_atoms=include_occupied_ring_atoms,
                    dedup_coincident_atoms=False,
                    normalize_explicit_hydrogen=False,
                    correction_config=corr_cfg,
                )
                if _c2 and not _c2.startswith("ERROR"):
                    print(f"[INFO] {cur_img_id} Failed to serialize normalized graph; fell back to raw prediction")
                    cxsmi, mol_pred, repeat_units, pos_variations, subst_debug, attachment_points = (
                        _c2, _mp2, _ru2, _pv2, _sd2, _ap2
                    )
            except Exception as _fb_e:
                logger.warning(f"[Pipeline] Raw prediction fallback also failed for {cur_img_id}: {_fb_e}", exc_info=False)
                print(f"[WARNING] {cur_img_id} Raw fallback also failed: {_fb_e}")

        b_cxsmi[j] = cxsmi

        # Convert to MolRecBench-Wild format
        carbon_dict, smiles_rec = format_to_molrecbench(
            mol_pred=mol_pred, repeat_units=repeat_units,
            pos_variations=pos_variations, attachment_points=attachment_points,
            image_id=cur_img_id, cxsmi=cxsmi,
            expand_position_variations=expand_position_variations,
            image_size=(orig_img.shape[1], orig_img.shape[0]),
        )
        b_carbon[j] = carbon_dict
        b_smiles[j] = smiles_rec

        # Per-image prediction cache
        if cache_dir and cache_key:
            pred_cache.save_record(
                cache_dir, cache_key, cur_img_id, pred_cache.image_hash(orig_img),
                mol_pred=mol_pred, repeat_units=repeat_units,
                position_variations=pos_variations, attachment_points=attachment_points,
                carbon_dict=carbon_dict, smiles_dict=smiles_rec,
            )

        # Async visualization write
        if visualizer.is_enabled():
            visualizer.submit(
                image_name=cur_img_id, orig_img=orig_img,
                unified_detector=unified_detector, molecule_recognizer=molecule_recognizer,
                bracket_det_result=bracket_det_results[j], attach_det_result=attach_det_results[j],
                mol_pred=mol_pred, subst_debug=subst_debug,
                repeat_units=repeat_units, pos_variations=pos_variations,
            )

    return batch_start, batch_end, b_cxsmi, b_carbon, b_smiles


# Backward-compatible public alias
process_batch_postprocess = _process_batch_postprocess

__all__ = ["_process_batch_postprocess", "process_batch_postprocess"]
