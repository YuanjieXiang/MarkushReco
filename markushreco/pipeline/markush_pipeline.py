"""Markush Unified Inference Scheduling and Pipeline Orchestrator.

Core facade orchestrator of the system, responsible for:
1. Batch processing and aggregated OCR scheduling
2. Model lifecycle and unified inference orchestration (MolScribe-Markush, BracketText-OBB)
3. Prediction caching and retrieval (Prediction Cache)
4. Double-buffered asynchronous postprocessing and streaming prefetch scheduling
5. Exposing backward-compatible public APIs
"""

import concurrent.futures
import csv
import gc
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np
from tqdm import tqdm

logger = logging.getLogger(__name__)

# Dynamic dependency bootstrap for MolScribe
from markushreco.core.utils.dependency_resolver import ensure_molscribe_available
ensure_molscribe_available(required=False)

from markushreco.core.config import settings
from markushreco.pipeline.schemas import (
    AtomDict, BondDict, MolPredDict, RepeatUnitDict, PositionVariationDict,
    AttachmentPointDict, MolRecBenchCarbonDict, MolRecBenchSmilesRecord,
    SubstituentDebugDict, PostprocessOptions, validate_mol_pred, clone_mol_pred,
)
from markushreco.vision.models import model_loader
from markushreco.chemistry.variations.bracket_matching import pair_brackets
from markushreco.chemistry.normalizers.pred_normalize import normalize_prediction
from markushreco.core.utils import pred_cache

# Decoupled batch postprocessing submodule with backward-compatible re-exports
from .postprocessing_batch import _process_batch_postprocess, process_batch_postprocess
from markushreco.pipeline.batch_ocr import run_batch_aggregated_ocr, _run_batch_aggregated_ocr
from markushreco.pipeline.postprocessor import (
    finalize_mol_pred_to_cxsmiles, _finalize_mol_pred_to_cxsmiles, _fix_ocsr_nc_misrecognition,
    _process_subscript_ocr, _match_attach_polygons_to_terminal_carbons, _extract_atom_text_anchors,
    _run_early_subscript_ocr, _normalize_box, _normalize_subscript_case, _trim_subscript_by_position,
)
from markushreco.pipeline.formatters import (
    format_to_molrecbench, create_empty_carbon_dict,
    create_empty_smiles_record, try_build_from_cache, _try_build_from_cache,
)
from markushreco.pipeline.visualizer import (
    PipelineVisualizer, _vis_executor,
    _make_visualization_grid, make_visualization_grid,
)
from markushreco.api.lifecycle import get_dynamic_batch_size, smart_clean_gpu_memory


def process_markush_images_to_molrecbench(
    original_images: List[np.ndarray],
    image_names: Optional[List[str]] = None,
    vis_save_dir: Optional[str] = None,
    batch_size: Optional[int] = None,
    expand_superatoms: Optional[bool] = None, filter_noise_fragments: Optional[bool] = None,
    expand_position_variations: Optional[bool] = None, ocr_repair_mode: Optional[str] = None,
    dedup_coincident_atoms: Optional[bool] = None, normalize_explicit_hydrogen: Optional[bool] = None,
    dedup_thr_px: Optional[float] = None, b_as_element: Optional[bool] = None,
    cache_dir: Optional[str] = None, cache_key: Optional[str] = None,
    use_fp16: Optional[bool] = None, async_postprocess: bool = True,
    **kwargs: Any,
) -> Tuple[List[MolRecBenchCarbonDict], List[MolRecBenchSmilesRecord], List[str]]:
    """Full Markush recognition generating MolRecBench format (CARBON graph & SMILES) and CXSMILES."""
    if not original_images:
        return [], [], []

    cfg = settings.pipeline
    batch_size = batch_size if batch_size is not None else cfg.batch_size
    expand_superatoms = expand_superatoms if expand_superatoms is not None else cfg.expand_superatoms
    filter_noise_fragments = filter_noise_fragments if filter_noise_fragments is not None else cfg.filter_noise_fragments
    expand_position_variations = expand_position_variations if expand_position_variations is not None else cfg.expand_position_variations
    ocr_repair_mode = ocr_repair_mode if ocr_repair_mode is not None else cfg.ocr_repair_mode
    dedup_coincident_atoms = dedup_coincident_atoms if dedup_coincident_atoms is not None else cfg.dedup_coincident_atoms
    normalize_explicit_hydrogen = normalize_explicit_hydrogen if normalize_explicit_hydrogen is not None else cfg.normalize_explicit_hydrogen
    dedup_thr_px = dedup_thr_px if dedup_thr_px is not None else cfg.dedup_thr_px
    b_as_element = b_as_element if b_as_element is not None else cfg.b_as_element
    use_fp16 = use_fp16 if use_fp16 is not None else cfg.use_fp16
    if cache_dir is None and getattr(cfg, "cache_enabled", True):
        cache_dir = getattr(cfg, "cache_dir", None) or str(settings.paths.cache_dir)
    prune_placeholders = kwargs.get("prune_placeholders", getattr(cfg, "prune_placeholders", True))
    connect_position_variations = kwargs.get("connect_position_variations", getattr(cfg, "connect_position_variations", True))
    include_occupied_ring_atoms = kwargs.get("include_occupied_ring_atoms", getattr(cfg, "include_occupied_ring_atoms", False))
    correction_preset = kwargs.get("correction_preset", getattr(cfg, "correction_preset", None))
    correction_config = kwargs.get("correction_config", getattr(cfg, "correction_config", None))

    _cached = try_build_from_cache(
        original_images, image_names, cache_dir, cache_key,
        expand_superatoms, b_as_element, expand_position_variations,
        prune_placeholders=prune_placeholders,
        connect_position_variations=connect_position_variations,
        include_occupied_ring_atoms=include_occupied_ring_atoms,
    )
    if _cached is not None:
        return _cached

    print(f"[INFO] 1. Loading and initializing models... (Batch Size: {batch_size}, OBB: BracketText-OBB)")
    molecule_recognizer = model_loader.get_mol_rec()
    unified_detector = model_loader.get_unified_obb_det()
    text_recognizer = model_loader.get_text_rec()

    if use_fp16 is not None:
        for m in (molecule_recognizer, unified_detector):
            if hasattr(m, "config") and m.config.use_fp16 != use_fp16:
                object.__setattr__(m.config, "use_fp16", bool(use_fp16))

    total_images = len(original_images)
    cxsmiles_results: List[str] = [None] * total_images  # type: ignore
    carbon_results: List[MolRecBenchCarbonDict] = [None] * total_images  # type: ignore
    smiles_results: List[MolRecBenchSmilesRecord] = [None] * total_images  # type: ignore

    visualizer = PipelineVisualizer(vis_save_dir=vis_save_dir)

    def _commit_batch_results(fut_or_res):
        b_start, b_end, b_cxsmi, b_carbon, b_smiles = fut_or_res.result() if hasattr(fut_or_res, "result") else fut_or_res
        for idx_rel, idx_abs in enumerate(range(b_start, b_end)):
            cxsmiles_results[idx_abs] = b_cxsmi[idx_rel]
            carbon_results[idx_abs] = b_carbon[idx_rel]
            smiles_results[idx_abs] = b_smiles[idx_rel]

    postprocess_opts = PostprocessOptions(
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
        correction_preset=correction_preset,
        correction_config=correction_config,
    )

    postprocess_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1) if async_postprocess else None
    pending_future = None

    for i in tqdm(range(0, total_images, batch_size), desc="Processing Batches"):
        batch_end = min(i + batch_size, total_images)
        batch_imgs = original_images[i:batch_end]

        try:
            # Stage 1: Detect brackets, attachment points, and text candidates (BracketText-OBB)
            if hasattr(unified_detector, "predict_all_unified"):
                bracket_det_results, attach_det_results, text_det_results = unified_detector.predict_all_unified(batch_imgs)
            else:
                bracket_det_results = unified_detector.predict_brackets(batch_imgs)
                attach_det_results, _ = unified_detector.predict_attach(batch_imgs)
                text_det_results = unified_detector.predict_text(batch_imgs)

            bracket_pair_infos = [
                pair_brackets(det)[0] if img is not None else {}
                for img, det in zip(batch_imgs, bracket_det_results)
            ]

            # Batch aggregated text crop OCR
            early_ocr_maps, precomputed_subst_ocrs = run_batch_aggregated_ocr(
                batch_imgs=batch_imgs,
                bracket_pair_infos=bracket_pair_infos,
                text_det_results=text_det_results,
                text_recognizer=text_recognizer,
            )

            # Stage 2: Molecule recognition (MolScribe-Markush forward inference on raw image)
            valid_imgs = [img for img in batch_imgs if img is not None]
            molecule_predictions = molecule_recognizer.predict(valid_imgs) if valid_imgs else []

            # Stage 3: Double-buffered asynchronous or synchronous postprocessing
            postprocess_args = (
                i, batch_end, batch_imgs, image_names,
                bracket_pair_infos, bracket_det_results, attach_det_results, text_det_results,
                early_ocr_maps, precomputed_subst_ocrs, molecule_predictions,
                text_recognizer, unified_detector, molecule_recognizer, visualizer,
            )

            if postprocess_executor is not None:
                if pending_future is not None:
                    _commit_batch_results(pending_future)
                pending_future = postprocess_executor.submit(
                    _process_batch_postprocess, *postprocess_args, options=postprocess_opts
                )
            else:
                batch_res = _process_batch_postprocess(*postprocess_args, options=postprocess_opts)
                _commit_batch_results(batch_res)

            smart_clean_gpu_memory(min_free_gb=3.5)

        except Exception as e:
            smart_clean_gpu_memory(is_idle=True)
            print(f"\n[ERROR] Batch {i}-{batch_end} processing failed: {e}")
            for k in range(i, batch_end):
                cur_id = image_names[k] if image_names else f"img_{k}"
                if cxsmiles_results[k] is None:
                    cxsmiles_results[k] = f"ERROR: {str(e)}"
                if carbon_results[k] is None:
                    carbon_results[k] = create_empty_carbon_dict(cur_id)
                if smiles_results[k] is None:
                    smiles_results[k] = create_empty_smiles_record(cur_id)

    # Final synchronization and resource cleanup
    if pending_future is not None:
        _commit_batch_results(pending_future)
    if postprocess_executor is not None:
        postprocess_executor.shutdown(wait=True)

    gc.collect()
    visualizer.wait_all()
    print("[INFO] All images processed successfully!")
    return carbon_results, smiles_results, cxsmiles_results


def process_markush_images_to_cxsmiles(
    original_images: List[np.ndarray],
    image_names: Optional[List[str]] = None,
    vis_save_dir: Optional[str] = None,
    batch_size: Optional[int] = None,
    expand_superatoms: Optional[bool] = None, filter_noise_fragments: Optional[bool] = None,
    ocr_repair_mode: Optional[str] = None, dedup_coincident_atoms: Optional[bool] = None,
    normalize_explicit_hydrogen: Optional[bool] = None, dedup_thr_px: Optional[float] = None,
    b_as_element: Optional[bool] = None, cache_dir: Optional[str] = None,
    cache_key: Optional[str] = None, **kwargs: Any,
) -> List[str]:
    """Backward compatibility interface: returns list of CXSMILES strings."""
    _, _, cxsmiles_results = process_markush_images_to_molrecbench(
        original_images=original_images, image_names=image_names,
        vis_save_dir=vis_save_dir, batch_size=batch_size,
        expand_superatoms=expand_superatoms, filter_noise_fragments=filter_noise_fragments,
        ocr_repair_mode=ocr_repair_mode, dedup_coincident_atoms=dedup_coincident_atoms,
        normalize_explicit_hydrogen=normalize_explicit_hydrogen, dedup_thr_px=dedup_thr_px,
        b_as_element=b_as_element, cache_dir=cache_dir, cache_key=cache_key,
        **kwargs,
    )
    return cxsmiles_results


def stream_markush_images_to_cxsmiles(
    images: Sequence[Union[str, Path, np.ndarray]],
    image_names: Optional[Sequence[str]] = None,
    batch_size: Optional[int] = None,
    **kwargs: Any,
) -> Iterator[Tuple[str, str]]:
    """Yield (image_name, cxsmiles) tuples lazily using asynchronous prefetching."""
    from .batch_prefetcher import StreamingBatchLoader

    if not images:
        return

    cfg = settings.pipeline
    eff_batch_size = batch_size if batch_size is not None else cfg.batch_size

    loader = StreamingBatchLoader(
        image_sources=images,
        image_names=image_names,
        batch_size=eff_batch_size,
    )
    try:
        for start_idx, end_idx, batch_imgs, batch_subnames in loader:
            valid_indices = [idx for idx, img in enumerate(batch_imgs) if img is not None]
            if not valid_indices:
                for name in batch_subnames:
                    yield (name, "ERROR: Invalid Input")
                continue

            valid_imgs = [batch_imgs[idx] for idx in valid_indices]
            valid_names = [batch_subnames[idx] for idx in valid_indices]

            cxsmi_list = process_markush_images_to_cxsmiles(
                original_images=valid_imgs,
                image_names=valid_names,
                batch_size=len(valid_imgs),
                **kwargs,
            )

            res_map = dict(zip(valid_names, cxsmi_list))
            for name in batch_subnames:
                yield (name, res_map.get(name, "ERROR: Invalid Input"))
    finally:
        loader.close()


if __name__ == "__main__":
    from markushreco.core.utils.image_loader import ImageLoader
    repo_root = Path(__file__).resolve().parents[2]
    dataset_name = "uspto_markush"
    image_dir = repo_root / "data" / dataset_name
    output_csv = repo_root / "experiments" / "run" / f"{dataset_name}_output_molscribe_finetuned.csv"
    vis_dir = repo_root / "experiments" / "run" / "vis" / f"{dataset_name}_molscribe_finetuned"

    if image_dir.exists():
        names = [f for f in os.listdir(str(image_dir)) if f.lower().endswith(('.png', '.jpg', '.jpeg', '.tif'))]
        loader = ImageLoader()
        imgs = [img for name in names if (img := loader.load_cv_img(str(image_dir / name))) is not None]
        output_csv.parent.mkdir(parents=True, exist_ok=True)
        results = process_markush_images_to_cxsmiles(original_images=imgs, image_names=names, vis_save_dir=str(vis_dir), batch_size=8)
        with open(output_csv, mode='w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            writer.writerow(['image_name', 'cxsmiles'])
            writer.writerows(zip(names, results))
        print(f"[INFO] Successfully saved to: {output_csv}")
