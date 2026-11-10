# -*- coding: utf-8 -*-
"""Text Extraction & Directional Processing Helpers for Tri-Branch Router."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from markushreco.vision.document.directional_merger import merge_adjacent_text_boxes
from markushreco.vision.document.label_filter import (
    filter_candidate_label_boxes,
    is_standalone_charge_symbol,
)
from markushreco.vision.document.label_filter_multi import filter_candidates_multi
from markushreco.vision.document.text_noise import clean_scheme_text

logger = logging.getLogger(__name__)


def _parse_text_item(item: Any) -> str:
    """Normalise one recognizer output item into plain text."""
    if isinstance(item, dict):
        prl = item.get("parsing_res_list")
        if prl:
            return str(prl[0].get("content", prl[0].get("text", ""))).strip()
        return str(item.get("text", item.get("content", ""))).strip()
    return str(item).strip()


def rec_crop_text(model: Optional[Any], crop: np.ndarray) -> str:
    """Predict text content from a cropped line image."""
    if model is None or crop is None or crop.size == 0 or crop.shape[0] < 2 or crop.shape[1] < 2:
        return ""
    try:
        r = model.predict([crop])
        if isinstance(r, list) and r:
            return _parse_text_item(r[0])
    except Exception as e:
        logger.warning("[TriBranchExtractor] OCR prediction failed: %s", e)
    return ""


def rec_crops_text(model: Optional[Any], crops: List[Any]) -> List[str]:
    """Recognise many line crops with ONE recognizer call.

    Page text needs tens of line crops per page; calling the recognizer per line turns a
    page into tens of sequential GPU round-trips. Batching keeps a page at one call.
    Falls back to per-crop calls only when the recognizer misbehaves.
    """
    results: List[str] = ["" for _ in crops]
    valid_idx: List[int] = []
    valid_crops: List[Any] = []
    for i, c in enumerate(crops):
        if c is not None and getattr(c, "size", 0) and c.shape[0] >= 2 and c.shape[1] >= 2:
            valid_idx.append(i)
            valid_crops.append(c)
    if model is None or not valid_crops:
        return results
    try:
        preds = model.predict(valid_crops)
        if isinstance(preds, list) and len(preds) == len(valid_crops):
            for i, item in zip(valid_idx, preds):
                results[i] = _parse_text_item(item)
            return results
        logger.warning(
            "[TriBranchExtractor] batched OCR returned %d results for %d crops; falling back to per-line",
            len(preds) if isinstance(preds, list) else 1,
            len(valid_crops),
        )
    except Exception as e:
        logger.warning("[TriBranchExtractor] batched OCR prediction failed: %s", e)
    for i in valid_idx:
        results[i] = rec_crop_text(model, crops[i])
    return results


def extract_obb_bracket_attach_boxes(unified_obb_model: Optional[Any], crop: np.ndarray) -> List[List[int]]:
    """Detect bracket, subscript, and attachment boxes via BracketText-OBB / UnifiedOBB."""
    boxes: List[List[int]] = []
    if unified_obb_model is None or crop is None or crop.size == 0:
        return boxes
    try:
        if hasattr(unified_obb_model, "predict_all_unified"):
            b_res, a_res, _ = unified_obb_model.predict_all_unified([crop])
            if b_res and hasattr(b_res[0], "obb") and b_res[0].obb is not None:
                corners = b_res[0].obb.xyxyxyxy
                if hasattr(corners, "cpu"):
                    corners = corners.cpu().numpy()
                for c in corners:
                    if len(c) >= 4:
                        x1, y1 = float(np.min(c[:, 0])), float(np.min(c[:, 1]))
                        x2, y2 = float(np.max(c[:, 0])), float(np.max(c[:, 1]))
                        boxes.append([int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))])
            if a_res and a_res[0]:
                for it in a_res[0]:
                    poly = np.array(it.get("polygon", []))
                    if len(poly) >= 3:
                        x1, y1 = float(np.min(poly[:, 0])), float(np.min(poly[:, 1]))
                        x2, y2 = float(np.max(poly[:, 0])), float(np.max(poly[:, 1]))
                        boxes.append([int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))])
        elif hasattr(unified_obb_model, "predict_brackets"):
            b_res = unified_obb_model.predict_brackets([crop])
            if b_res and hasattr(b_res[0], "obb") and b_res[0].obb is not None:
                corners = b_res[0].obb.xyxyxyxy
                if hasattr(corners, "cpu"):
                    corners = corners.cpu().numpy()
                for c in corners:
                    if len(c) >= 4:
                        x1, y1 = float(np.min(c[:, 0])), float(np.min(c[:, 1]))
                        x2, y2 = float(np.max(c[:, 0])), float(np.max(c[:, 1]))
                        boxes.append([int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))])
    except Exception as e:
        logger.warning("[TriBranchExtractor] OBB bracket/attach detection failed: %s", e)
    return boxes


def deduplicate_text_boxes(
    text_boxes: List[Dict[str, Any]],
    iou_thresh: float = 0.50,
    containment_thresh: float = 0.70,
) -> List[Dict[str, Any]]:
    """Deduplicate overlapping caption/container boxes and chemical structure local boxes."""
    if len(text_boxes) <= 1:
        return text_boxes

    def _box_priority(b: Dict[str, Any]) -> int:
        src = str(b.get("source", ""))
        if "local_det" in src:
            return 3
        if "container_line" in src:
            return 2
        return 1

    sorted_boxes = sorted(
        text_boxes,
        key=lambda b: (_box_priority(b), float(b.get("score", 0.8))),
        reverse=True,
    )

    kept: List[Dict[str, Any]] = []
    for cand in sorted_boxes:
        cbx = cand.get("bbox", [])
        if len(cbx) != 4:
            continue
        cx1, cy1, cx2, cy2 = cbx
        c_area = max(1.0, float((cx2 - cx1) * (cy2 - cy1)))

        is_dup = False
        for k in kept:
            kbx = k.get("bbox", [])
            kx1, ky1, kx2, ky2 = kbx
            k_area = max(1.0, float((kx2 - kx1) * (ky2 - ky1)))

            ix1 = max(cx1, kx1)
            iy1 = max(cy1, ky1)
            ix2 = min(cx2, kx2)
            iy2 = min(cy2, ky2)
            if ix2 > ix1 and iy2 > iy1:
                inter = float((ix2 - ix1) * (iy2 - iy1))
                union = c_area + k_area - inter
                iou = inter / max(1.0, union)
                cont = inter / min(c_area, k_area)
                if iou >= iou_thresh or cont >= containment_thresh:
                    is_dup = True
                    break
        if not is_dup:
            kept.append(cand)

    kept.sort(key=lambda b: (b["bbox"][1], b["bbox"][0]))
    return kept


def extract_container_text(
    image: np.ndarray,
    box_info: Dict[str, Any],
    text_det_model: Optional[Any],
    text_rec_model: Optional[Any],
    target_list: List[Dict[str, Any]],
) -> None:
    """Extract and recognize lines from container-internal or multiline text block."""
    bx = box_info.get("bbox", [0, 0, 0, 0])
    lx1, ly1, lx2, ly2 = [max(0, int(round(float(v)))) for v in bx]
    lx2, ly2 = min(image.shape[1], lx2), min(image.shape[0], ly2)
    crop = image[ly1:ly2, lx1:lx2]
    if crop.size == 0 or crop.shape[0] < 3 or crop.shape[1] < 3:
        return

    container_chem_bbox = [lx1, ly1, lx2, ly2]
    lines: List[Dict[str, Any]] = []
    if text_det_model is not None and crop.shape[0] >= 24:
        try:
            det_res = text_det_model.predict([crop])
            boxes = (det_res[0] if isinstance(det_res[0], list) else det_res) if (isinstance(det_res, list) and det_res) else (det_res.get("boxes", []) if isinstance(det_res, dict) else [])
            pending: List[tuple] = []  # (global_bbox, line_crop, score)
            for b_det in boxes:
                dbx = b_det.get("bbox") if isinstance(b_det, dict) else b_det
                if not dbx or len(dbx) != 4:
                    continue
                x1, y1, x2, y2 = [int(round(float(v))) for v in dbx]
                if x2 <= x1 or y2 <= y1 or crop[y1:y2, x1:x2].size == 0:
                    continue
                score = float(b_det.get("score", 0.9)) if isinstance(b_det, dict) else 0.9
                pending.append(([lx1 + x1, ly1 + y1, lx1 + x2, ly1 + y2], crop[y1:y2, x1:x2], score))
            # One recognizer call for the whole block instead of one per text line.
            texts = rec_crops_text(text_rec_model, [p[1] for p in pending])
            for (gbx, _line_crop, score), txt in zip(pending, texts):
                if txt and not is_standalone_charge_symbol(txt):
                    lines.append({
                        "id": f"{box_info.get('id', 'tb')}_line_{len(lines)}",
                        "bbox": gbx,
                        "chem_bbox": container_chem_bbox,
                        "text": txt,
                        "content": txt,
                        "score": score,
                        "source": "container_line_det",
                        "container_id": box_info.get("id"),
                        "preassigned_mol_id": None,
                    })
        except Exception as e_det:
            logger.warning("[TriBranchExtractor] Container line detection failed: %s", e_det)

    if lines:
        target_list.extend(merge_adjacent_text_boxes(lines))
    else:
        content = str(box_info.get("text", box_info.get("content", ""))).strip()
        if not content and text_rec_model is not None:
            content = rec_crop_text(text_rec_model, crop)
        if content and not is_standalone_charge_symbol(content):
            target_list.append({
                "id": box_info.get("id", f"text_enc_{len(target_list)}"),
                "bbox": [lx1, ly1, lx2, ly2],
                "chem_bbox": container_chem_bbox,
                "text": content,
                "content": content,
                "score": float(box_info.get("score", 0.9)),
                "source": "container_internal" if box_info.get("enclosed_in_container") else "layout_text",
                "preassigned_mol_id": None,
            })


def _owner_skeleton(box: List[int], mol_boxes: List[List[int]]) -> Optional[int]:
    """Index of the skeleton whose box contains the candidate's centre, else None."""
    cx = (box[0] + box[2]) / 2.0
    cy = (box[1] + box[3]) / 2.0
    for k, mb in enumerate(mol_boxes):
        if mb[0] <= cx <= mb[2] and mb[1] <= cy <= mb[3]:
            return k
    return None


def extract_local_texts(    text_det_model: Any,
    text_rec_model: Optional[Any],
    crop: np.ndarray,
    offset: Tuple[int, int],
    chem_bbox: List[int],
    mol_box_crop: Optional[List[int]],
    atom_coords: Optional[List[Tuple[float, float]]],
    preassigned_mol_id: Optional[str],
    source: str,
    start_text_idx: int,
    target_list: List[Dict[str, Any]],
    bindings_map: Optional[Dict[str, str]] = None,
    bracket_boxes: Optional[List[Any]] = None,
    mol_boxes_crop: Optional[List[List[int]]] = None,
    atoms_by_box: Optional[Dict[int, List[Tuple[float, float]]]] = None,
    mol_ids: Optional[List[str]] = None,
) -> None:
    """Run localized text detection, geometric filtering, recognition, and directional merging.

    When ``mol_boxes_crop`` describes several skeletons inside one layout box, each
    surviving label is attributed to the skeleton that contains it (``mol_ids`` is
    aligned with ``mol_boxes_crop``), so a Branch 2 label carries the molecule it
    visually belongs to instead of leaving the binding to a later geometric guess.
    """
    off_x, off_y = offset
    try:
        det_res = text_det_model.predict([crop])
        raw_boxes = (det_res[0] if isinstance(det_res[0], list) else det_res) if (isinstance(det_res, list) and det_res) else (det_res.get("boxes", []) if isinstance(det_res, dict) else [])
        valid_cand_boxes = []
        for b in raw_boxes:
            bx = b.get("bbox") if isinstance(b, dict) else (b if isinstance(b, (list, tuple)) else None)
            if bx and len(bx) == 4:
                lx1, ly1, lx2, ly2 = [int(round(float(v))) for v in bx]
                if lx2 > lx1 and ly2 > ly1:
                    valid_cand_boxes.append({"bbox": [lx1, ly1, lx2, ly2], "raw": b})

        if not valid_cand_boxes:
            return

        # Component 1: Filter-First (before OCR recognition) with Bracket/Subscript/Attach filtering.
        # A reaction scheme holds several skeletons in one crop: then every skeleton keeps at
        # most one bottom-centre label and its atom glyphs are dropped, instead of OCR-ing
        # every 'N'/'Cl'/'COCH3' in the block.
        if mol_boxes_crop:
            surviving = filter_candidates_multi(
                boxes=valid_cand_boxes,
                mol_boxes=mol_boxes_crop,
                atoms_by_box=atoms_by_box,
                atom_pad=6,
                bracket_boxes=bracket_boxes,
            )
        else:
            surviving = filter_candidate_label_boxes(
                boxes=valid_cand_boxes,
                mol_bbox=mol_box_crop,
                atom_coords=atom_coords,
                alpha=1.0,
                beta=1.0,
                atom_pad=6,
                bracket_boxes=bracket_boxes,
            )

        # Component 1: Recognize-Second (only surviving boxes)
        recognized_items: List[Dict[str, Any]] = []
        for item in surviving:
            lx1, ly1, lx2, ly2 = item["bbox"]
            content = rec_crop_text(text_rec_model, crop[ly1:ly2, lx1:lx2])
            if not content or is_standalone_charge_symbol(content):
                continue
            gbx = [lx1 + off_x, ly1 + off_y, lx2 + off_x, ly2 + off_y]
            owner_id = preassigned_mol_id
            if mol_boxes_crop and mol_ids and len(mol_boxes_crop) > 1:
                # Reaction scope: containment is a hint only.  Which structure of the
                # scheme owns the text is decided by the coreference model later, so a
                # label printed under a skeleton but outside its box keeps no owner yet.
                owner = _owner_skeleton(item["bbox"], mol_boxes_crop)
                owner_id = mol_ids[owner] if owner is not None and owner < len(mol_ids) else None
            tb_item = {
                "id": f"text_{start_text_idx + len(recognized_items)}",
                "bbox": gbx,
                "chem_bbox": list(chem_bbox),
                "text": content,
                "content": content,
                "score": float(item["raw"].get("score", 0.88)) if isinstance(item["raw"], dict) else 0.88,
                "source": source,
                "preassigned_mol_id": owner_id,
                "is_preassigned": bool(owner_id),
            }
            recognized_items.append(tb_item)

        # Component 2: Directional Text Box Merging (same line horizontal & multi-line vertical)
        merged_items = merge_adjacent_text_boxes(recognized_items)

        for it in merged_items:
            if mol_boxes_crop:
                # Scheme blocks: merging can glue a drawn atom onto the identifier below it
                # ("O\n54"), so keep only the identifier part and drop pure atom glyphs.
                cleaned = clean_scheme_text(it.get("text"))
                if not cleaned:
                    continue
                it["text"] = cleaned
                it["content"] = cleaned
            target_list.append(it)
            owner_id = it.get("preassigned_mol_id")
            if bindings_map is not None and owner_id:
                bindings_map[it["id"]] = str(owner_id)
    except Exception as e_det:
        logger.warning("[TriBranchExtractor] Local text extraction error: %s", e_det)
