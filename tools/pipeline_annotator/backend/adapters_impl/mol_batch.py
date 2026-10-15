"""
Batch OCSR and Feature Detection Module for MolAdapter
Handles batch crop collection, batched model inference, multi-stage adaptive retries,
and bracket/attachment feature pre-extraction.
"""

import copy
import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
import cv2
import numpy as np

from markushreco.vision.adapters.molscribe import (
    parse_bracket_and_attach_annotations,
    predict_scaffold_with_retries,
    unpad_atoms,
)
from markushreco.vision.models import model_loader
from .common import _MOL_INFERENCE_LOCK, _BRACKET_INFERENCE_LOCK
from ..gpu_memory import clean_gpu_memory, clamp_image_resolution, get_dynamic_batch_size, get_free_vram_bytes, smart_clean_gpu_memory

log = logging.getLogger(__name__)


def _get_crop_batch_size(num_crops: int, max_batch: int = 4) -> int:
    free_bytes, _ = get_free_vram_bytes()
    if free_bytes <= 0:
        return min(num_crops, max_batch)
    return min(num_crops, get_dynamic_batch_size("mol", min_batch=1, max_batch=max_batch))


def execute_mol_batch(
    items: List[Dict[str, Any]],
    postprocess_single_crop_fn: Callable[..., Dict[str, Any]],
    retry_fn: Callable[[Any, np.ndarray], Tuple[Dict[str, Any], str]] = predict_scaffold_with_retries,
) -> List[Dict[str, Any]]:
    """真正工业级批处理实现：切片聚合、显存自适应微批次推理与切片组装"""
    if not items:
        return []

    parsed_items = []
    for item in items:
        if isinstance(item, dict):
            td, sd = item.get("task_dir"), item.get("separator_data")
            if sd is None and "boxes" in item: sd = item
            parsed_items.append((Path(td) if td else Path("."), sd or {}))
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            parsed_items.append((Path(item[0]), item[1] or {}))
        else:
            parsed_items.append((Path("."), {}))

    valid_crops = []
    for task_idx, (task_dir, sep_data) in enumerate(parsed_items):
        for box_idx, box in enumerate(sep_data.get("boxes", [])):
            crop_path = box.get("crop_path")
            crop_img = None
            if crop_path and os.path.exists(crop_path):
                crop_img = cv2.imread(crop_path)
            if (crop_img is None or crop_img.size == 0) and box.get("bbox"):
                orig_img_path = sep_data.get("image_path") or box.get("image_path")
                if orig_img_path and os.path.exists(orig_img_path):
                    orig_img = cv2.imread(orig_img_path)
                    if orig_img is not None and orig_img.size > 0:
                        bx = box.get("bbox", [0, 0, 0, 0])
                        if len(bx) == 4:
                            x1, y1, x2, y2 = [int(round(float(v))) for v in bx]
                            x1, y1 = max(0, x1), max(0, y1)
                            x2, y2 = min(orig_img.shape[1], x2), min(orig_img.shape[0], y2)
                            if x2 > x1 and y2 > y1:
                                crop_img = orig_img[y1:y2, x1:x2]
                                crop_dir = Path(task_dir) / "mol_crops"
                                crop_dir.mkdir(parents=True, exist_ok=True)
                                crop_path = str((crop_dir / f"mol_{box_idx:02d}.png").resolve())
                                cv2.imwrite(crop_path, crop_img)
                                box["crop_path"] = crop_path
            if crop_img is None or crop_img.size == 0:
                continue
            crop_img, _ = clamp_image_resolution(crop_img, max_dim=1024)
            valid_crops.append({"task_idx": task_idx, "box_idx": box_idx, "box": box, "crop_path": crop_path, "crop_img": crop_img})

    task_molecules: List[List[Dict[str, Any]]] = [[] for _ in range(len(parsed_items))]
    if not valid_crops:
        return [{"molecules": [], "is_confirmed": False, "has_scaffold": False, "status": "success", "warning": None} for _ in parsed_items]

    mol_rec = model_loader.get_mol_rec()
    try: unified_detector = model_loader.get_unified_obb_det()
    except Exception: unified_detector = None
    try: text_recognizer = model_loader.get_text_rec()
    except Exception: text_recognizer = None

    batch_padded, batch_orig_sizes = [], []
    for c_info in valid_crops:
        img = c_info["crop_img"]
        h, w = img.shape[:2]
        crop_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB) if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
        batch_padded.append(cv2.copyMakeBorder(crop_rgb, 25, 25, 25, 25, cv2.BORDER_CONSTANT, value=[255, 255, 255]))
        batch_orig_sizes.append((w, h))

    sub_bs = _get_crop_batch_size(len(batch_padded), max_batch=4)
    scaffold_results: List[Tuple[Dict[str, Any], str]] = [({}, "initial") for _ in valid_crops]
    raw_preds = []
    try:
        for i in range(0, len(batch_padded), sub_bs):
            chunk = batch_padded[i : i + sub_bs]
            with _MOL_INFERENCE_LOCK:
                chunk_preds = mol_rec.predict(chunk)
            if not isinstance(chunk_preds, list):
                chunk_preds = [chunk_preds]
            raw_preds.extend(chunk_preds)
            smart_clean_gpu_memory(min_free_gb=3.5)

        if len(raw_preds) < len(batch_padded):
            fill = raw_preds[0] if raw_preds else {}
            raw_preds = list(raw_preds) + [copy.deepcopy(fill) for _ in range(len(batch_padded) - len(raw_preds))]

        for k, pred in enumerate(raw_preds):
            w, h = batch_orig_sizes[k]
            if pred and pred.get("atoms"):
                p = copy.deepcopy(pred)
                p["atoms"] = unpad_atoms(p["atoms"], w, h, 25, 25, 1.0)
                scaffold_results[k] = (p, "attempt_1_padded_rgb")
            else:
                with _MOL_INFERENCE_LOCK:
                    scaffold_results[k] = retry_fn(mol_rec, valid_crops[k]["crop_img"])
    except Exception as e:
        log.warning(f"Batch mol_rec.predict failed ({e}), falling back to individual retries.")
        for k, c_info in enumerate(valid_crops):
            with _MOL_INFERENCE_LOCK:
                scaffold_results[k] = retry_fn(mol_rec, c_info["crop_img"])

    bracket_results = [[] for _ in valid_crops]
    attach_results = [[] for _ in valid_crops]
    text_results = [None for _ in valid_crops]

    if unified_detector is not None:
        det_sub_bs = min(4, sub_bs)
        try:
            for i in range(0, len(valid_crops), det_sub_bs):
                chunk_crops = [c["crop_img"] for c in valid_crops[i : i + det_sub_bs]]
                with _BRACKET_INFERENCE_LOCK:
                    b_chunk = unified_detector.predict_brackets(chunk_crops)
                    a_chunk, _ = unified_detector.predict_attach(chunk_crops)
                    t_chunk = unified_detector.predict_text(chunk_crops)
                for j in range(len(chunk_crops)):
                    k = i + j
                    if b_chunk and j < len(b_chunk): bracket_results[k] = b_chunk[j]
                    if a_chunk and j < len(a_chunk): attach_results[k] = a_chunk[j]
                    if t_chunk and j < len(t_chunk): text_results[k] = t_chunk[j]
                smart_clean_gpu_memory(min_free_gb=3.5)
        except Exception as be:
            log.warning(f"Batch Bracket/Text detection failed ({be}), falling back to per-crop.")
            for k, c_info in enumerate(valid_crops):
                try:
                    with _BRACKET_INFERENCE_LOCK:
                        c_img = c_info["crop_img"]
                        b = unified_detector.predict_brackets([c_img])
                        bracket_results[k] = b[0] if b else []
                        a, _ = unified_detector.predict_attach([c_img])
                        attach_results[k] = a[0] if a else []
                        t = unified_detector.predict_text([c_img])
                        text_results[k] = t[0] if t else None
                except Exception:
                    pass

    for k, c_info in enumerate(valid_crops):
        task_idx = c_info["task_idx"]
        pred, attempt_log = scaffold_results[k]
        mol_dict = postprocess_single_crop_fn(
            crop_img=c_info["crop_img"], crop_path=c_info["crop_path"], box=c_info["box"], idx=c_info["box_idx"],
            pred=pred, attempt_log=attempt_log, bracket_dets=bracket_results[k], attach_dets=attach_results[k],
            text_dets=text_results[k], unified_detector=unified_detector, text_recognizer=text_recognizer,
        )
        task_molecules[task_idx].append(mol_dict)

    results = []
    for task_idx in range(len(parsed_items)):
        mols = task_molecules[task_idx]
        has_any_scaffold = any(m.get("has_scaffold", False) for m in mols)
        all_failed = len(mols) > 0 and not has_any_scaffold
        results.append({
            "molecules": mols, "is_confirmed": False, "has_scaffold": has_any_scaffold,
            "status": "failed" if all_failed else "success",
            "warning": "Failed to extract chemical atoms from all molecular crops" if all_failed else None,
        })
    return results
