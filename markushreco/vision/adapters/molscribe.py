# -*- coding: utf-8 -*-
"""MolScribe-specific adapter layer for MarkushReco."""

import logging
import threading
from typing import Any, Dict, List, Optional, Tuple
import cv2
import numpy as np

from markushreco.chemistry.normalizers.chem_normalizer import dedup_coincident_atoms
from markushreco.chemistry.variations.bracket_matching import pair_brackets

logger = logging.getLogger(__name__)
_MOL_INFERENCE_LOCK = threading.Lock()


def cropwhite_box(img_rgb: np.ndarray, pad: int = 5) -> Tuple[float, float, float, float]:
    """Compute crop coordinates identical to CropWhite(pad)."""
    h, w = img_rgb.shape[:2]
    nonwhite = (img_rgb != 255).any(axis=2)
    if not nonwhite.any():
        return float(w), float(h), 0.0, 0.0

    rows, cols = nonwhite.sum(axis=1), nonwhite.sum(axis=0)
    top = next((i for i in range(h) if rows[i] > 0), 0)
    bottom = next((i for i in range(h - 1, -1, -1) if rows[i] > 0), h - 1) + 1
    left = next((i for i in range(w) if cols[i] > 0), 0)
    right = next((i for i in range(w - 1, -1, -1) if cols[i] > 0), w - 1) + 1
    return float((right - left) + 2 * pad), float((bottom - top) + 2 * pad), float(left - pad), float(top - pad)


def undo_crop_white(atoms: List[Dict[str, Any]], img_rgb: np.ndarray, pad: int = 5) -> List[Dict[str, Any]]:
    """Map normalized coordinates from CropWhite(pad) back to original image space."""
    if not atoms:
        return atoms
    h_orig, w_orig = img_rgb.shape[:2]
    crop_w, crop_h, off_x, off_y = cropwhite_box(img_rgb, pad=pad)
    coords = np.array([[a["x"], a["y"]] for a in atoms], dtype=np.float32)
    px = coords * np.array([crop_w, crop_h], dtype=np.float32) + np.array([off_x, off_y], dtype=np.float32)
    px[:, 0] = np.clip(px[:, 0] / max(1.0, float(w_orig)), 0.0, 1.0)
    px[:, 1] = np.clip(px[:, 1] / max(1.0, float(h_orig)), 0.0, 1.0)
    for i, atom in enumerate(atoms):
        atom["x"], atom["y"] = float(px[i, 0]), float(px[i, 1])
    return atoms


def unpad_atoms(
    atoms: List[Dict[str, Any]], orig_w: int, orig_h: int, pad_x: int, pad_y: int, scale: float = 1.0
) -> List[Dict[str, Any]]:
    """Inverse transform normalized atom coordinates from padded/scaled image back to original image [0, 1]."""
    cur_w, cur_h = orig_w * scale + 2 * pad_x, orig_h * scale + 2 * pad_y
    out = []
    for a in atoms:
        ax = (float(a.get("x", 0.0)) * cur_w - pad_x) / max(1.0, orig_w * scale)
        ay = (float(a.get("y", 0.0)) * cur_h - pad_y) / max(1.0, orig_h * scale)
        new_a = dict(a)
        new_a["x"], new_a["y"] = float(np.clip(ax, 0.0, 1.0)), float(np.clip(ay, 0.0, 1.0))
        out.append(new_a)
    return out




def fix_molscribe_nc_misrecognition(mol_pred: Dict[str, Any]) -> Dict[str, Any]:
    """Fix MolScribe misidentification of CN as displaced N+C- structure."""
    atoms, bonds = mol_pred.get("atoms", []), mol_pred.get("bonds", [])
    if not atoms:
        return mol_pred

    degrees, neighbors = [0] * len(atoms), {i: [] for i in range(len(atoms))}
    for b in bonds:
        ep = b.get("endpoint_atoms") or (b.get("source"), b.get("target"))
        try:
            u, v = int(ep[0]), int(ep[1])
        except (TypeError, ValueError):
            continue
        if 0 <= u < len(atoms) and 0 <= v < len(atoms):
            degrees[u] += 1
            degrees[v] += 1
            neighbors[u].append(v)
            neighbors[v].append(u)

    for i, a in enumerate(atoms):
        if degrees[i] == 1 and str(a.get("atom_symbol", "")).strip("[]") == "C-":
            nbrs = neighbors.get(i, [])
            if len(nbrs) == 1:
                nbr_sym = str(atoms[nbrs[0]].get("atom_symbol", "")).strip("[]")
                if nbr_sym in ("N", "N+"):
                    a["atom_symbol"] = "N"
                    atoms[nbrs[0]]["atom_symbol"] = "C"

    return mol_pred


def predict_scaffold_with_retries(mol_rec: Any, crop_img: np.ndarray) -> Tuple[Dict[str, Any], str]:
    """Multi-stage adaptive image preprocessing and fault-tolerant inference."""
    if crop_img is None or crop_img.size == 0:
        return {}, "invalid_empty_image"

    h, w = crop_img.shape[:2]
    crop_rgb = cv2.cvtColor(crop_img, cv2.COLOR_BGR2RGB) if crop_img.ndim == 3 else cv2.cvtColor(crop_img, cv2.COLOR_GRAY2RGB)

    # 4-stage retry strategy: (name, img_feed, px, py, sc)
    attempts = [("attempt_1_padded_rgb", cv2.copyMakeBorder(crop_rgb, 25, 25, 25, 25, cv2.BORDER_CONSTANT, value=[255, 255, 255]), 25, 25, 1.0)]
    s = max(1.5, 384.0 / max(1, min(h, w))) if min(h, w) < 320 else (1024.0 / max(h, w) if max(h, w) > 1600 else 1.0)
    interp = cv2.INTER_CUBIC if s > 1.0 else cv2.INTER_AREA
    resized = cv2.resize(crop_rgb, (max(10, int(round(w * s))), max(10, int(round(h * s)))), interpolation=interp) if s != 1.0 else crop_rgb
    attempts.append((f"attempt_2_scaled_{s:.2f}x", cv2.copyMakeBorder(resized, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=[255, 255, 255]), 30, 30, s))
    gray = cv2.cvtColor(crop_rgb, cv2.COLOR_RGB2GRAY)
    if np.mean(gray) < 127: gray = 255 - gray
    enh = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    attempts.append(("attempt_3_clahe_contrast", cv2.copyMakeBorder(cv2.cvtColor(enh, cv2.COLOR_GRAY2RGB), 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=[255, 255, 255]), 30, 30, 1.0))
    attempts.append(("attempt_4_raw_direct", crop_img, 0, 0, 1.0))

    for name, img_feed, px, py, sc in attempts:
        try:
            with _MOL_INFERENCE_LOCK:
                preds = mol_rec.predict([img_feed])
            if preds and preds[0].get("atoms"):
                p = preds[0]
                if px > 0 or py > 0 or sc != 1.0:
                    p["atoms"] = unpad_atoms(p["atoms"], w, h, px, py, sc)
                return p, name
        except Exception as e:
            logger.warning("MolAdapter %s failed: %s", name, e)

    return {}, "all_attempts_failed_zero_atoms"


def parse_bracket_and_attach_annotations(
    bracket_dets: Any, attach_dets: Any
) -> Tuple[List[Dict[str, Any]], Dict[str, Any], List[Any]]:
    """Parse bracket and attachment detection results into structured lists and pairing dicts."""
    brackets, pair_info, attach_polys = [], {}, []
    try:
        if bracket_dets:
            if not hasattr(bracket_dets, "obb") and isinstance(bracket_dets, list):
                try:
                    import torch
                    from markushreco.vision.models.common import SimpleOBBData, SimpleResults
                    c_map = {"left": 1, "left_bracket": 1, 0: 1, 1: 1, "right": 2, "right_bracket": 2, 2: 2, "subscript": 3, "bracket_subscript": 3, 3: 3}
                    c_list = [np.array(itm.get("corners", itm.get("polygon", np.zeros((4, 2)))), dtype=np.float32) for itm in bracket_dets]
                    cls_list = [c_map.get(itm.get("label", itm.get("type", itm.get("cls", 1))), 1) for itm in bracket_dets]
                    conf_list = [float(itm.get("confidence", itm.get("conf", 1.0))) for itm in bracket_dets]
                    if c_list:
                        obb = SimpleOBBData(torch.from_numpy(np.array(c_list, dtype=np.float32)), torch.tensor(cls_list, dtype=torch.int64), torch.tensor(conf_list, dtype=torch.float32))
                        bracket_dets = SimpleResults(obb, {1: "left_bracket", 2: "right_bracket", 3: "bracket_subscript"})
                except Exception as conv_err:
                    logger.debug("Failed to convert bracket_dets to SimpleResults: %s", conv_err)

            if hasattr(bracket_dets, "obb"):
                pair_info, _ = pair_brackets(bracket_dets)
                b_id = 0
                for p_name, p_data in pair_info.items():
                    gid = int(p_name.split("_")[-1]) + 1 if "_" in p_name else 1
                    for side in ("left", "right"):
                        it = p_data.get(side)
                        if it is not None:
                            c = it.get("corners", [])
                            brackets.append({"id": b_id, "group_id": gid, "type": side, "polygon": c.tolist() if isinstance(c, np.ndarray) else c})
                            b_id += 1
                    for s_item in p_data.get("subscripts", []):
                        c = s_item.get("corners", [])
                        brackets.append({"id": b_id, "group_id": gid, "type": "subscript", "polygon": c.tolist() if isinstance(c, np.ndarray) else c, "text": s_item.get("text", "n")})
                        b_id += 1

        if attach_dets:
            attach_polys = [det["polygon"] for det in attach_dets if det.get("polygon")]
    except Exception as e:
        logger.warning("Bracket/Attachment parsing failed gracefully: %s", e)

    return brackets, pair_info, attach_polys


def adapt_molscribe_prediction(
    mol_pred: Dict[str, Any],
    img_rgb: Optional[np.ndarray] = None,
    pad: int = 5,
    dedup: bool = True,
    fix_nc: bool = True,
    image_shape: Optional[Tuple[int, int]] = None,
    dedup_thr_px: float = 2.0,
) -> Dict[str, Any]:
    """Unified adapter and postprocessing pipeline for native MolScribe predictions."""
    if not isinstance(mol_pred, dict):
        return mol_pred
    if img_rgb is not None and mol_pred.get("atoms"):
        mol_pred["atoms"] = undo_crop_white(mol_pred["atoms"], img_rgb, pad=pad)
    if dedup:
        shape = image_shape if image_shape is not None else (img_rgb.shape[:2] if img_rgb is not None else None)
        mol_pred, _ = dedup_coincident_atoms(mol_pred, image_shape=shape, thr_px=dedup_thr_px)
        mol_pred["_dedup_sig"] = (len(mol_pred.get("atoms", [])), shape, dedup_thr_px)
    if fix_nc:
        mol_pred = fix_molscribe_nc_misrecognition(mol_pred)
        mol_pred["_nc_fixed"] = True
    return mol_pred


# Backward-compatible aliases
_cropwhite_box = cropwhite_box
_undo_crop_white = undo_crop_white
_fix_ocsr_nc_misrecognition = fix_molscribe_nc_misrecognition
