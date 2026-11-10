# -*- coding: utf-8 -*-
"""Helper utilities for Document Layout & OCR Adapter."""

from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple
import cv2
import numpy as np

from markushreco.api import resolve_scaffold_relations
from markushreco.core.utils.geometry import box_containment, box_iou, is_box_inside_boxes

log = logging.getLogger(__name__)


def is_ignorable_bbox(bbox: List[Any], w: int, h: int) -> bool:
    """Check if a bounding box is too tiny or covers the entire image frame."""
    if len(bbox) != 4:
        return True
    x1, y1, x2, y2 = [int(round(float(v))) for v in bbox]
    bw, bh = x2 - x1, y2 - y1
    return (bw * bh >= 0.90 * w * h) or (bw >= w - 6 and bh >= h - 6) or (bw < 8 or bh < 8)


_CAPTION_REGEX = re.compile(r"^(?:Figure|Fig\.?|Scheme|Chart|Table|Plate|图|表)\s*(?:\d+|[A-ZIV]+)", re.IGNORECASE)
_CAPTION_KEYWORD_REGEX = re.compile(
    r"(?i)^(?:Reagents and conditions|General synthetic route|Synthesis of|Structure of|Caption|Footnote|Biological evaluation|Assay|In vitro|In vivo)"
)
_FOOTNOTE_REGEX = re.compile(r"^[a-z\*†‡§]\s*(?:Inhibition|Values|Determined|Measured|Assay|Data|Mean|IC50|EC50)", re.IGNORECASE)
_METADATA_REGEX = re.compile(r"(?i)(?:doi\.org|pubs\.acs\.org|https?://|Journal of|J\.\s*Med\.\s*Chem|\b\d{4},\s*\d+,\s*\d+)")
_UNIT_HEADER_REGEX = re.compile(
    r"^(?:\(?(?:n|u|μ|m)?M\)?|\(%\)|cAMP(?:\s*EC50)?|EC50|IC50|Ki|Kd|Efficacy|Potency|Inhibition|Yield|MW|Structure|Compound|Compd|Entry|No\.?|Selectivity|Activity|Purity|Region\s*[A-Z0-9]+.*|β-?arrestin.*|[()\[\]{}<>*+=_~/?!.:,;|-]+)$",
    re.IGNORECASE,
)


def is_caption_or_metadata(text: str, label: str = "") -> bool:
    """Check if a text block is a figure/scheme caption, table header, or footnote that must NOT be coref-linked."""
    clean_lbl = (label or "").strip().lower()
    if clean_lbl in ("caption", "figure_title", "table_title", "header", "footer", "reference", "footnote"):
        return True
    s = (text or "").strip()
    if not s:
        return False
    if _CAPTION_REGEX.search(s) or _CAPTION_KEYWORD_REGEX.search(s) or _FOOTNOTE_REGEX.search(s) or _METADATA_REGEX.search(s):
        return True
    return bool(_UNIT_HEADER_REGEX.match(s))


def is_inside_mol_bboxes(bbox: List[int], mol_bboxes: List[List[int]], min_overlap: float = 0.35) -> bool:
    """Determine if a text box is significantly inside a molecular crop (to filter atom/substituent labels)."""
    return is_box_inside_boxes(bbox, mol_bboxes, min_overlap=min_overlap, check_center=True)


def is_table_mostly_molecules(tbl_bbox: List[int], mol_bboxes: List[List[int]], threshold: float = 0.70) -> bool:
    """Check if a detected table region is actually a chemical diagram / molecule grid."""
    if not mol_bboxes or len(tbl_bbox) != 4:
        return False
    tx1, ty1, tx2, ty2 = tbl_bbox
    t_area = max(1, (tx2 - tx1) * (ty2 - ty1))
    mol_inter_area = 0
    for mx1, my1, mx2, my2 in mol_bboxes:
        ix1, iy1, ix2, iy2 = max(tx1, mx1), max(ty1, my1), min(tx2, mx2), min(ty2, my2)
        if ix2 > ix1 and iy2 > iy1:
            mol_inter_area += (ix2 - ix1) * (iy2 - iy1)
    return (mol_inter_area / t_area) >= threshold


def is_box_duplicate(b1: List[int], b2: List[int], iou_thresh: float = 0.35) -> bool:
    """Check if two bounding boxes are duplicates via IoU or heavy containment."""
    if len(b1) != 4 or len(b2) != 4:
        return False
    return (box_iou(b1, b2) >= iou_thresh) or (box_containment(b1, b2, mode="min") >= 0.65)


from markushreco.vision.document.directional_merger import merge_adjacent_text_boxes


def dedup_text_regions(items: List[Dict[str, Any]], iou_thresh: float = 0.40) -> List[Dict[str, Any]]:
    """Deduplicate overlapping text blocks and merge adjacent text instances."""
    if len(items) <= 1:
        return items
    kept: List[Dict[str, Any]] = []
    for it in items:
        bx = it.get("bbox", [])
        if len(bx) != 4:
            continue
        txt = (it.get("text") or "").strip()
        dup = False
        for k in kept:
            kbx = k.get("bbox", [])
            if is_box_duplicate(bx, kbx, iou_thresh=iou_thresh):
                dup = True
                break
            if txt and txt == (k.get("text") or "").strip():
                if abs((bx[0] + bx[2] - kbx[0] - kbx[2]) / 2.0) < 30 and abs((bx[1] + bx[3] - kbx[1] - kbx[3]) / 2.0) < 25:
                    dup = True
                    break
        if not dup:
            kept.append(it)
    return merge_adjacent_text_boxes(kept)


def resolve_input_mols(mol_data: Optional[Dict[str, Any]], sep_data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Resolve normalized molecule list from either mol_data or separator fallback."""
    mols = list(mol_data.get("molecules", [])) if mol_data else []
    if not mols and sep_data:
        mols = [
            {
                "mol_id": b.get("label", f"MOL_{i:02d}"), "bbox": b.get("bbox", [0, 0, 0, 0]),
                "role": "general", "is_scaffold": False, "crop_path": b.get("crop_path", ""),
            }
            for i, b in enumerate(sep_data.get("boxes", []))
        ]
    return mols


def extract_mol_regions(mols: List[Dict[str, Any]], w: int, h: int, start_id: int) -> Tuple[List[Dict[str, Any]], List[List[int]]]:
    """Extract display regions and bounding boxes for molecules."""
    regions, bboxes = [], []
    for m_idx, m in enumerate(mols):
        bx = m.get("bbox", [0, 0, 0, 0])
        if len(bx) != 4 or is_ignorable_bbox(bx, w, h):
            continue
        mx1, my1, mx2, my2 = [int(round(float(v))) for v in bx]
        if mx2 > mx1 and my2 > my1:
            bboxes.append([mx1, my1, mx2, my2])
        m_id = m.get("mol_id", f"MOL_{m_idx:02d}")
        role = m.get("role", "general")
        cxs = m.get("cxsmiles") or m.get("smiles") or ""
        regions.append({
            "id": start_id + len(regions), "category": "molecule", "label": m_id, "mol_id": m_id, "role": role,
            "bbox": [mx1, my1, mx2, my2], "polygon": [[mx1, my1], [mx2, my1], [mx2, my2], [mx1, my2]],
            "smiles": m.get("smiles") or cxs, "cxsmiles": cxs,
            "text": cxs, "crop_path": m.get("crop_path", ""),
            "table_html": "", "table_md": "", "score": float(m.get("score", 1.0)),
            "linked_mol_id": m_id, "is_scaffold": m.get("is_scaffold", (role == "scaffold")),
            "locked": bool(m.get("locked", False)),
        })
    return regions, bboxes


_R_DEF_INLINE_RE = re.compile(r"\b([RXYZn]\d*)\s*[:=]\s*([A-Za-z0-9\-–()\[\],/]+)", re.IGNORECASE)
_SHORT_LABEL_RE = re.compile(r"^(?:Compound|Cmpd\.?|Compd\.?|No\.?|#)?\s*\d{1,3}[a-z]?(?:\s*[,–\-]\s*\d{1,3}[a-z]?)*$", re.IGNORECASE)


def classify_single_text_region(
    text: str, bbox: List[int], img_shape: Tuple[int, int], mols: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, Any]:
    """自动分类单个文本框类型 (label_text / substituent_text / supplementary_text / other_text) 并对取代基文本自动执行规则抽取"""
    s = (text or "").strip()
    out: Dict[str, Any] = {
        "text_type": "other_text", "is_label": False, "is_caption": False,
        "linked_mol_id": None, "linked_mol_ids": [], "markush_entries": [], "markush_r_groups": [],
    }
    if not s:
        return out
    if is_caption_or_metadata(s):
        out["text_type"], out["is_caption"] = "supplementary_text", True
        return out

    h, w = img_shape[:2]
    valid_mols = [m for m in (mols or []) if len(m.get("bbox", [])) == 4]
    scaffolds = [m for m in valid_mols if m.get("role") == "scaffold" or m.get("is_scaffold")]
    scaf_cx = (scaffolds[0].get("cxsmiles") or scaffolds[0].get("smiles") or "") if scaffolds else ""

    try:
        from markushreco.api import extract_substituents
        ext_res = extract_substituents(s, scaffold_cxsmiles=scaf_cx, strategy="rule_only")
        entries = list(ext_res.entries) if (ext_res and ext_res.entries) else []
        r_keys = list(ext_res.r_groups_detected) if (ext_res and ext_res.r_groups_detected) else []
        if not entries and _R_DEF_INLINE_RE.search(s):
            r_map = {k.strip(): v.strip() for k, v in _R_DEF_INLINE_RE.findall(s)}
            if r_map:
                parts = [p.strip() for p in re.split(r"[,;\n]\s*", s) if p.strip() and not _R_DEF_INLINE_RE.search(p)]
                cid = parts[0] if parts else "Deriv_01"
                entries = [type("E", (), {"compound_id": cid, "normalized_r_groups": lambda self=r_map: self, "notes": ""})()]
                r_keys = list(r_map.keys())
        if entries:
            seen_k = set(r_keys)
            m_entries = []
            for ent in entries:
                nrg = ent.normalized_r_groups() if hasattr(ent, "normalized_r_groups") else dict(getattr(ent, "r_groups", {}) or {})
                for k in nrg.keys():
                    if k not in seen_k:
                        seen_k.add(k)
                        r_keys.append(k)
                m_entries.append({
                    "compound_id": str(getattr(ent, "compound_id", "") or ""),
                    "r_groups": nrg,
                    "properties": dict(getattr(ent, "properties", {}) or {}),
                    "notes": getattr(ent, "notes", "") or "",
                })
            has_r_var = bool(r_keys or any(e["r_groups"] for e in m_entries) or _R_DEF_INLINE_RE.search(s))
            if has_r_var:
                out.update({"text_type": "substituent_text", "is_label": True, "markush_entries": m_entries, "markush_r_groups": r_keys})
                if scaffolds and len(bbox) == 4:
                    tcx, tcy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
                    best_s = min(scaffolds, key=lambda m: ((m["bbox"][0] + m["bbox"][2]) / 2.0 - tcx) ** 2 + ((m["bbox"][1] + m["bbox"][3]) / 2.0 - tcy) ** 2)
                    mid = best_s.get("mol_id") or best_s.get("label") or best_s.get("id")
                    if mid:
                        out["linked_mol_id"], out["linked_mol_ids"] = str(mid), [str(mid)]
                return out
            else:
                out["markush_entries"] = m_entries
                out["markush_r_groups"] = []
    except Exception as e_sub:
        log.debug(f"classify_single_text_region substituent check warning: {e_sub}")

    cand_mols = [m for m in valid_mols if m.get("role") != "substituent"] or valid_mols
    first_line = s.splitlines()[0].strip() if s else ""
    has_valid_cid = any(bool(e.get("compound_id") and e["compound_id"] not in ("cpd_1", "")) for e in out.get("markush_entries", []))
    is_ident = bool(has_valid_cid or _SHORT_LABEL_RE.match(s) or _SHORT_LABEL_RE.match(first_line))
    if not is_ident and len(bbox) == 4:
        try:
            from markushreco.pipeline.document.text_classifier import TextEntityClassifier
            cls_res = TextEntityClassifier().classify_boxes([{"bbox": bbox, "text": s, "score": 1.0}], img_shape=(h, w), mol_boxes=[m["bbox"] for m in cand_mols])
            is_ident = bool(cls_res and cls_res[0].get("is_identifier", False))
        except Exception:
            pass
    if is_ident:
        out["text_type"], out["is_label"] = "label_text", True
        if cand_mols and len(bbox) == 4:
            tcx, tcy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
            best_m = min(cand_mols, key=lambda m: ((m["bbox"][0] + m["bbox"][2]) / 2.0 - tcx) ** 2 + ((m["bbox"][1] + m["bbox"][3]) / 2.0 - tcy) ** 2)
            mid = best_m.get("mol_id") or best_m.get("label") or best_m.get("id")
            if mid:
                out["linked_mol_id"], out["linked_mol_ids"] = str(mid), [str(mid)]
        return out

    if any(kw in s.lower() for kw in ("ic50", "ec50", "ki =", "kd =", "yield", "mmol", "equiv", "reflux", "t1/2", "t_/2", "inactive")):
        out["text_type"] = "supplementary_text"
        if cand_mols and len(bbox) == 4:
            tcx, tcy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
            best_m = min(cand_mols, key=lambda m: ((m["bbox"][0] + m["bbox"][2]) / 2.0 - tcx) ** 2 + ((m["bbox"][1] + m["bbox"][3]) / 2.0 - tcy) ** 2)
            mid = best_m.get("mol_id") or best_m.get("label") or best_m.get("id")
            if mid:
                out["linked_mol_id"], out["linked_mol_ids"] = str(mid), [str(mid)]
        return out
    return out


def bind_relations(regions: List[Dict[str, Any]], mols: List[Dict[str, Any]], w: int, h: int) -> None:
    """Link tables and text blocks to scaffold molecules using scaffold relations engine & text classifier."""
    tbl_bboxes = [r.get("bbox", []) for r in regions if r.get("category") == "table" and len(r.get("bbox", [])) == 4]

    def _in_any_tbl(m: Dict[str, Any]) -> bool:
        mb = m.get("bbox", [])
        if len(mb) != 4 or not tbl_bboxes:
            return False
        cx, cy = (mb[0] + mb[2]) / 2.0, (mb[1] + mb[3]) / 2.0
        return any(tb[0] <= cx <= tb[2] and tb[1] <= cy <= tb[3] for tb in tbl_bboxes)

    target_mols = [m for m in (mols or []) if m.get("role") != "substituent" and not _in_any_tbl(m)]
    if not target_mols:
        return
    tbl_indices = [i for i, r in enumerate(regions) if r.get("category") == "table"]
    from markushreco.pipeline.document.text_classifier import TextEntityClassifier

    raw_texts, raw_indices = [], []
    for i, r in enumerate(regions):
        if r.get("category") == "text":
            if is_caption_or_metadata(r.get("text", ""), r.get("label", "")):
                r["is_caption"], r["is_label"], r["text_type"] = True, False, "supplementary_text"
            else:
                raw_texts.append({"bbox": r.get("bbox", [0, 0, 10, 10]), "text": r.get("text", ""), "score": r.get("score", 1.0)})
                raw_indices.append(i)

    mol_boxes = [m.get("bbox", [0, 0, 0, 0]) for m in target_mols]
    txt_indices, discard_indices = [], set()
    if raw_texts:
        try:
            classified = TextEntityClassifier().classify_boxes(raw_texts, img_shape=(h, w), mol_boxes=mol_boxes)
            for orig_idx, c_info in zip(raw_indices, classified):
                is_ident = bool(c_info.get("is_identifier", False))
                reg = regions[orig_idx]
                if not reg.get("text_type"):
                    cls_info = classify_single_text_region(reg.get("text", ""), reg.get("bbox", []), (h, w), mols=target_mols)
                    if cls_info.get("is_label"):
                        is_ident = True
                    if cls_info["text_type"] == "substituent_text":
                        reg.update({k: cls_info[k] for k in ("text_type", "is_label", "markush_entries", "markush_r_groups", "linked_mol_id", "linked_mol_ids") if cls_info.get(k)})
                    else:
                        reg.update({k: cls_info[k] for k in ("markush_entries", "markush_r_groups") if cls_info.get(k)})
                        reg["text_type"] = "label_text" if is_ident else (cls_info.get("text_type") or "other_text")
                reg["is_label"] = is_ident
                is_valid_assay_or_text = (
                    reg.get("is_preassigned")
                    or reg.get("text_type") in ("supplementary_text", "substituent_text", "label_text")
                    or any(kw in (reg.get("text") or "").lower() for kw in ("ic50", "ec50", "ki", "kd", "inhibition", "arrestin", "inactive"))
                    or len((reg.get("text") or "").strip()) > 3
                )
                if is_inside_mol_bboxes(reg.get("bbox", []), mol_boxes, min_overlap=0.35):
                    if is_ident:
                        txt_indices.append(orig_idx)
                    elif not is_valid_assay_or_text:
                        discard_indices.add(orig_idx)
                elif is_ident:
                    txt_indices.append(orig_idx)
        except Exception as e_cls:
            log.warning(f"TextEntityClassifier failed: {e_cls}")

    if discard_indices:
        for d_idx in sorted(discard_indices, reverse=True):
            regions.pop(d_idx)
        txt_indices = [i for i, r in enumerate(regions) if r.get("category") == "text" and r.get("is_label")]
        tbl_indices = [i for i, r in enumerate(regions) if r.get("category") == "table"]

    cand_tables, cand_texts = [regions[i] for i in tbl_indices], [regions[i] for i in txt_indices]
    if not cand_tables and not cand_texts:
        return
    try:
        rel = resolve_scaffold_relations(molecules=target_mols, tables=cand_tables, texts=cand_texts, meta={"width": w, "height": h})
        tbl_scaffolds = rel.get("table_to_scaffolds") or {k: [v] for k, v in rel.get("table_to_scaffold", {}).items()}
        for t_idx_rel, s_indices in tbl_scaffolds.items():
            if 0 <= t_idx_rel < len(tbl_indices):
                matched_mids: List[str] = []
                for s_idx in (s_indices if isinstance(s_indices, list) else [s_indices]):
                    if 0 <= s_idx < len(target_mols):
                        target_mol = target_mols[s_idx]
                        if target_mol.get("role") == "scaffold" or target_mol.get("is_scaffold"):
                            mid = target_mol.get("mol_id") or target_mol.get("label") or str(target_mol.get("id", f"CORE_{s_idx:02d}"))
                            if mid and mid not in matched_mids:
                                matched_mids.append(mid)
                if matched_mids:
                    regions[tbl_indices[t_idx_rel]]["linked_mol_id"] = matched_mids[0]
                    regions[tbl_indices[t_idx_rel]]["linked_mol_ids"] = matched_mids
        for link in rel.get("coref_links", []):
            lbl_idx = link.get("label_idx") if isinstance(link, dict) else getattr(link, "label_idx", None)
            m_idx = link.get("mol_idx") if isinstance(link, dict) else getattr(link, "mol_idx", None)
            if lbl_idx is not None and 0 <= lbl_idx < len(txt_indices) and m_idx is not None and 0 <= m_idx < len(target_mols):
                target_mol = target_mols[m_idx]
                mid = target_mol.get("mol_id") or target_mol.get("label") or str(target_mol.get("id", f"MOL_{m_idx:02d}"))
                reg_t = regions[txt_indices[lbl_idx]]
                if reg_t.get("is_preassigned") and reg_t.get("linked_mol_id"):
                    continue
                reg_t["linked_mol_id"] = mid
                reg_t["linked_mol_ids"] = [mid] if mid else []
                reg_t["is_label"] = True
                if not reg_t.get("text_type") or reg_t.get("text_type") == "other_text":
                    reg_t["text_type"] = "label_text"
    except Exception as e_rel:
        log.warning(f"resolve_scaffold_relations warning: {e_rel}")


def bind_preassigned_labels(regions: List[Dict[str, Any]], mols: List[Dict[str, Any]]) -> None:
    """Geometrically bind Branch 1 preassigned text labels to molecules inside their chemical crop."""
    for r in regions:
        if r.get("category") == "text" and (r.get("preassigned_mol_id") or r.get("is_preassigned")):
            chem_box = r.get("chem_bbox")
            target_box = chem_box if (chem_box and len(chem_box) == 4) else r.get("bbox", [])
            best_mid = None
            best_score = -1.0
            for m in mols:
                mb = m.get("bbox", [])
                if len(mb) != 4:
                    continue
                mid = str(m.get("mol_id") or m.get("label") or m.get("id"))
                if r.get("preassigned_mol_id") and mid == str(r["preassigned_mol_id"]):
                    best_mid = mid
                    break
                if target_box and len(target_box) == 4:
                    mcx, mcy = (mb[0] + mb[2]) / 2.0, (mb[1] + mb[3]) / 2.0
                    in_box = (target_box[0] <= mcx <= target_box[2] and target_box[1] <= mcy <= target_box[3])
                    cov = box_containment(mb, target_box, mode="a")
                    iou = box_iou(mb, target_box)
                    score = cov + (1.0 if in_box else 0.0) + iou
                    if (in_box or cov >= 0.35 or iou >= 0.20) and score > best_score:
                        best_score = score
                        best_mid = mid
            if best_mid:
                r["linked_mol_id"] = best_mid
                r["linked_mol_ids"] = [best_mid]
                r["is_label"] = True
                r["text_type"] = "label_text"


def load_image(path: str) -> Tuple[np.ndarray, int, int]:
    """Load image from disk and return BGR array, width, and height."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"Doc image not found: {path}")
    img = cv2.imread(path)
    if img is None:
        raise ValueError(f"Cannot load image: {path}")
    return img, img.shape[1], img.shape[0]
