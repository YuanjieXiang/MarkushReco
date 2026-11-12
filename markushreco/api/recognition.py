# -*- coding: utf-8 -*-
"""
Markush Molecular Structure Recognition API.
Provides standardized single-image and batched molecular recognition returning
the format-agnostic MolGraph representation.
"""

from __future__ import annotations
import copy
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
import cv2
import numpy as np
from PIL import Image

from markushreco.api.schema import MolGraph, PositionVariationData
from markushreco.chemistry.variations import frequency_variation, position_variation
from markushreco.chemistry.variations.fragment_filter import filter_noise_fragments as _filter_noise_fragments
from markushreco.chemistry.variations.substituent_variation import apply_substituent_variations
from markushreco.vision.models import model_loader
from markushreco.pipeline.markush_pipeline import (
    _fix_ocsr_nc_misrecognition,
    _match_attach_polygons_to_terminal_carbons,
    _process_subscript_ocr,
)
from markushreco.pipeline.schemas import clone_mol_pred
from markushreco.chemistry.normalizers.pred_normalize import normalize_prediction
from markushreco.vision.adapters.molscribe import (
    parse_bracket_and_attach_annotations,
    predict_scaffold_with_retries,
    unpad_atoms,
)

log = logging.getLogger(__name__)


from markushreco.core.utils.image_loader import ensure_bgr_image

_load_image_mat = ensure_bgr_image


def recognize_molecule(
    image: Union[np.ndarray, Image.Image, str, Path],
    filter_noise: bool = True,
    ocr_repair: bool = True,
    normalize_h: Optional[bool] = None,
) -> MolGraph:
    """
    Top-level API for single-crop molecular recognition.
    Inputs molecule image (path, PIL, or numpy array) and outputs decoupled MolGraph object.
    """
    results = recognize_molecule_batch([image], filter_noise=filter_noise, ocr_repair=ocr_repair, normalize_h=normalize_h)
    return results[0] if results else MolGraph()


def recognize_molecule_batch(
    images: List[Union[np.ndarray, Image.Image, str, Path]],
    filter_noise: bool = True,
    ocr_repair: bool = True,
    normalize_h: Optional[bool] = None,
) -> List[MolGraph]:
    """
    Production-grade batch molecular structure recognition API.
    Batch inference for OCSR and detection models, outputting standard MolGraph list.
    """
    if not images:
        return []

    if normalize_h is None:
        try:
            from markushreco.core.config import cfg
            normalize_h = getattr(cfg.pipeline, "normalize_explicit_hydrogen", False)
        except Exception:
            normalize_h = False

    np_images = [_load_image_mat(img) for img in images]
    from markushreco.core.assets import AssetError

    mol_rec = model_loader.get_mol_rec()
    unified_detector = model_loader.get_unified_obb_det()
    text_recognizer = model_loader.get_text_rec() if ocr_repair else None

    # 1. Batch padding and backbone inference
    batch_padded = []
    batch_orig_sizes = []
    for mat in np_images:
        h, w = mat.shape[:2]
        crop_rgb = cv2.cvtColor(mat, cv2.COLOR_BGR2RGB) if mat.ndim == 3 else cv2.cvtColor(mat, cv2.COLOR_GRAY2RGB)
        batch_padded.append(cv2.copyMakeBorder(crop_rgb, 25, 25, 25, 25, cv2.BORDER_CONSTANT, value=[255, 255, 255]))
        batch_orig_sizes.append((w, h))

    scaffold_results: List[Tuple[Dict[str, Any], str]] = [({}, "initial") for _ in np_images]
    try:
        raw_preds = mol_rec.predict(batch_padded)
        if not isinstance(raw_preds, list):
            raw_preds = [raw_preds]
        if len(raw_preds) < len(batch_padded):
            fill = raw_preds[0] if raw_preds else {}
            raw_preds = list(raw_preds) + [clone_mol_pred(fill) for _ in range(len(batch_padded) - len(raw_preds))]

        for k, pred in enumerate(raw_preds):
            w, h = batch_orig_sizes[k]
            if pred and pred.get("atoms"):
                p = clone_mol_pred(pred)
                p["atoms"] = unpad_atoms(p["atoms"], w, h, 25, 25, 1.0)
                scaffold_results[k] = (p, "attempt_1_padded_rgb")
            else:
                scaffold_results[k] = predict_scaffold_with_retries(mol_rec, np_images[k])
    except Exception as e:
        log.warning(f"Batch mol_rec.predict failed: {e}, falling back to per-crop retry.")
        for k in range(len(np_images)):
            scaffold_results[k] = predict_scaffold_with_retries(mol_rec, np_images[k])

    # 2. Bracket, attachment, and text detection
    bracket_results = [[] for _ in np_images]
    attach_results = [[] for _ in np_images]
    text_results = [None for _ in np_images]

    if unified_detector is not None:
        try:
            if hasattr(unified_detector, "predict_all_unified"):
                b_res, a_res, t_res = unified_detector.predict_all_unified(np_images)
            else:
                b_res = unified_detector.predict_brackets(np_images)
                a_res, _ = unified_detector.predict_attach(np_images)
                t_res = unified_detector.predict_text(np_images)
            for k in range(len(np_images)):
                if b_res and k < len(b_res):
                    bracket_results[k] = b_res[k]
                if a_res and k < len(a_res):
                    attach_results[k] = a_res[k]
                if t_res and k < len(t_res):
                    text_results[k] = t_res[k]
        except AssetError:
            raise
        except Exception as det_err:
            log.warning(f"Batch unified detector failed ({det_err}), retrying per-crop.")
            for k, mat in enumerate(np_images):
                if hasattr(unified_detector, "predict_all_unified"):
                    b_one, a_one, t_one = unified_detector.predict_all_unified([mat])
                    bracket_results[k] = b_one[0] if b_one else []
                    attach_results[k] = a_one[0] if a_one else []
                    text_results[k] = t_one[0] if t_one else None
                else:
                    b_one = unified_detector.predict_brackets([mat])
                    a_one, _ = unified_detector.predict_attach([mat])
                    t_one = unified_detector.predict_text([mat])
                    bracket_results[k] = b_one[0] if b_one else []
                    attach_results[k] = a_one[0] if a_one else []
                    text_results[k] = t_one[0] if t_one else None

    # 3. Parse annotations and run batch aggregated OCR across crops
    parsed_annotations = [
        parse_bracket_and_attach_annotations(bracket_results[k], attach_results[k])
        for k in range(len(np_images))
    ]
    bracket_pair_infos = [item[1] for item in parsed_annotations]

    if ocr_repair and text_recognizer is not None:
        try:
            from markushreco.pipeline.batch_ocr import run_batch_aggregated_ocr
            early_ocr_maps, precomputed_subst_ocrs = run_batch_aggregated_ocr(
                batch_imgs=np_images,
                bracket_pair_infos=bracket_pair_infos,
                text_det_results=text_results,
                text_recognizer=text_recognizer,
            )
        except AssetError:
            raise
        except Exception as ocr_err:
            log.warning(f"Batch aggregated OCR failed, falling back to per-crop OCR: {ocr_err}")
            early_ocr_maps = [None] * len(np_images)
            precomputed_subst_ocrs = [None] * len(np_images)
    else:
        early_ocr_maps = [None] * len(np_images)
        precomputed_subst_ocrs = [None] * len(np_images)

    # 4. Assemble standard MolGraph per crop
    out_graphs: List[MolGraph] = []
    for k, mat in enumerate(np_images):
        ch, cw = mat.shape[:2]
        pred, attempt_log = scaffold_results[k]
        brackets, pair_info, attach_polys = parsed_annotations[k]

        atoms_raw = pred.get("atoms", [])
        if not atoms_raw:
            # Return blank graph with brackets if backbone empty
            out_graphs.append(MolGraph.from_pred(
                pred={"atoms": [], "bonds": []},
                image_shape=(ch, cw),
                brackets=brackets,
                position_variations=[],
                repeat_units=[],
                metadata={"status": "failed_no_atoms", "attempt_log": attempt_log},
            ))
            continue

        try:
            from markushreco.pipeline.postprocessor import postprocess_mol_pred
            mol_pred, repeat_units, pos_variations, _, _ = postprocess_mol_pred(
                orig_img=mat,
                mol_pred=clone_mol_pred(pred),
                pair_info=pair_info,
                attach_polys=attach_polys,
                early_ocr_map=early_ocr_maps[k],
                precomputed_subst_ocr=precomputed_subst_ocrs[k],
                text_recognizer=text_recognizer,
                unified_detector=unified_detector,
                ocr_repair_mode="competitive" if ocr_repair else "off",
                filter_noise_fragments=filter_noise,
                prune_placeholders=False,
                dedup_coincident_atoms=True,
                normalize_explicit_hydrogen=bool(normalize_h),
                text_det_result=text_results[k] if (k < len(text_results)) else None,
            )

            meta_data = {
                "status": "success",
                "attempt_log": attempt_log,
                "text_results": text_results[k] if (k < len(text_results)) else None,
            }
            graph = MolGraph.from_pred(
                pred=mol_pred,
                image_shape=(ch, cw),
                brackets=brackets,
                position_variations=pos_variations,
                repeat_units=repeat_units,
                metadata=meta_data,
            )
            out_graphs.append(graph)

        except Exception as proc_err:
            log.exception(f"Error postprocessing molecule on image #{k}: {proc_err}")
            out_graphs.append(MolGraph.from_pred(
                pred=pred,
                image_shape=(ch, cw),
                brackets=brackets,
                position_variations=[],
                repeat_units=[],
                metadata={"status": "error", "error": str(proc_err)},
            ))

    return out_graphs
