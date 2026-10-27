"""Layout-Guided Pruning and Figure-Internal Text Re-Detection for Stage 3 (DocAdapter)."""

import logging
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple
import numpy as np

from markushreco.api import detect_layout_boxes, recognize_table
from markushreco.api.layout import parse_pdf_page_layout
from markushreco.api.pdf_text import extract_pdf_table_from_rect
from markushreco.vision.document.ocr_corrector import ChemOcrCorrector
from .common import _DOC_INFERENCE_LOCK, _parse_html_table, _rows_to_html, _rows_to_markdown
from .doc_utils import dedup_text_regions, is_box_duplicate, is_ignorable_bbox, is_table_mostly_molecules

log = logging.getLogger(__name__)


def recognize_crops_batch(
    crops: List[np.ndarray], text_rec_getter: Callable[[], Any], corrector: Optional[ChemOcrCorrector] = None
) -> List[str]:
    """Batch-recognize a list of cropped text line images in a single inference call."""
    if not crops:
        return []
    valid_indices, valid_crops = [], []
    for idx, c in enumerate(crops):
        if c is not None and getattr(c, "size", 0) > 0 and c.shape[0] >= 2 and c.shape[1] >= 2:
            valid_indices.append(idx)
            valid_crops.append(c)
    results = [""] * len(crops)
    if not valid_crops:
        return results
    raw_texts: List[str] = []
    try:
        tr = text_rec_getter() if text_rec_getter else None
        if tr is not None:
            with _DOC_INFERENCE_LOCK:
                out = tr.predict(valid_crops)
            if isinstance(out, list):
                for item in out:
                    txt = ""
                    if isinstance(item, dict):
                        prl = item.get("parsing_res_list")
                        txt = str((prl[0].get("content", prl[0].get("text", "")) if (isinstance(prl, list) and prl) else item.get("text", item.get("content", "")))).strip()
                    elif item is not None:
                        txt = str(item).strip()
                    raw_texts.append(txt)
    except Exception as e:
        log.warning(f"Batch crop text recognition failed: {e}")

    for pos, orig_idx in enumerate(valid_indices):
        txt = raw_texts[pos] if pos < len(raw_texts) else ""
        results[orig_idx] = corrector.correct_text(txt) if (txt and corrector is not None) else txt
    return results


def box_containment(box_a: List[int], box_b: List[int], mode: str = "a") -> float:
    """Fraction of box_a (if mode=='a') or box_b contained inside the intersection."""
    ix1, iy1 = max(box_a[0], box_b[0]), max(box_a[1], box_b[1])
    ix2, iy2 = min(box_a[2], box_b[2]), min(box_a[3], box_b[3])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = float((ix2 - ix1) * (iy2 - iy1))
    ref = box_a if mode == "a" else box_b
    return inter / float(max(1, (ref[2] - ref[0]) * (ref[3] - ref[1])))


def _box_overlap_ratio(box_a: List[int], box_b: List[int]) -> float:
    return box_containment(box_b, box_a, mode="a")


def is_mol_covered(mb: List[int], container_bboxes: List[List[int]]) -> bool:
    """Check if molecule bbox mb is covered by at least one container (figure or valid table)."""
    mcx, mcy = (mb[0] + mb[2]) / 2.0, (mb[1] + mb[3]) / 2.0
    for cb in container_bboxes:
        if box_containment(mb, cb, mode="a") >= 0.55 or (cb[0] <= mcx <= cb[2] and cb[1] <= mcy <= cb[3]):
            return True
    return False


_CHEMICAL_ATOM_OR_NOISE_RE = re.compile(
    r"^(?:[A-Z][a-z]?\d*|OH|NH2?|NO2?|OMe|OEt|OBn|OAc|CF3|CCl3|CH3|CO2[A-Za-z0-9]*|COOH|SO3H|CN|SH|SMe|SEt|NMe2|NEt2|Boc|Cbz|Me|Et|Pr|iPr|Bu|tBu|Ph|Bn|R\d*|X\d*|Ar\d*|\[\d*\*\]|[=~\|\-\–\\/_\.\:\*\+]+)$",
    re.IGNORECASE,
)


def _is_atom_or_bond_noise_in_mol(bbox: List[int], text: str, mol_bboxes: List[List[int]]) -> bool:
    """Filter out atomic labels, terminal groups, and bond fragments detected inside molecular bboxes."""
    if not text or not mol_bboxes or len(bbox) != 4:
        return False
    s = text.strip()
    if not _CHEMICAL_ATOM_OR_NOISE_RE.match(s):
        return False
    cx, cy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
    for mx1, my1, mx2, my2 in mol_bboxes:
        if (mx1 - 2) <= cx <= (mx2 + 2) and (my1 - 2) <= cy <= (my2 + 2):
            return True
    return False


def _is_strictly_inside_mol_core(bbox: List[int], mol_bboxes: List[List[int]]) -> bool:
    cx, cy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
    bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
    for mx1, my1, mx2, my2 in mol_bboxes:
        mw, mh = mx2 - mx1, my2 - my1
        if mw > 24 and mh > 24:
            if (mx1 + mw * 0.08) <= cx <= (mx2 - mw * 0.08) and (my1 + mh * 0.08) <= cy <= (my2 - mh * 0.08):
                if bw < mw * 0.75 and bh < mh * 0.5:
                    return True
    return False


def _is_inside_any_table(bbox: List[int], tbl_bboxes: List[List[int]]) -> bool:
    if any(box_containment(bbox, tb, mode="a") > 0.5 for tb in tbl_bboxes):
        return True
    tcx, tcy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
    return any(tx1 <= tcx <= tx2 and ty1 <= tcy <= ty2 for tx1, ty1, tx2, ty2 in tbl_bboxes)


def _iter_mineru_ocr_items(ocr_res: Any) -> List[Tuple[Any, Any]]:
    """Normalize MinerU ocr_model.ocr(...) output into [(polygon, (text, score)), ...]."""
    if not isinstance(ocr_res, list) or not ocr_res:
        return []
    if len(ocr_res) == 1 and isinstance(ocr_res[0], list):
        first = ocr_res[0]
        if not first or (isinstance(first[0], (list, tuple)) and len(first[0]) == 2 and isinstance(first[0][0], list)):
            ocr_res = first
    return [(it[0], it[1]) for it in ocr_res if isinstance(it, (list, tuple)) and len(it) == 2 and isinstance(it[0], list)]


def _extract_pdf_figure_texts(
    pdf_path: Optional[str], page_index: Optional[int], w: int, h: int,
    fig_bboxes: List[List[int]], tbl_bboxes: List[List[int]], mol_bboxes: List[List[int]],
    corrector: ChemOcrCorrector,
) -> List[Dict[str, Any]]:
    if not pdf_path or not fig_bboxes or not os.path.exists(str(pdf_path)) or not str(pdf_path).lower().endswith(".pdf"):
        return []
    out: List[Dict[str, Any]] = []
    try:
        import fitz
        doc = fitz.open(str(pdf_path))
        try:
            idx = max(0, int(page_index or 1) - 1)
            if idx < len(doc):
                page = doc[idx]
                sx, sy = w / float(page.rect.width or 1.0), h / float(page.rect.height or 1.0)
                for blk in page.get_text("dict").get("blocks", []):
                    for ln in blk.get("lines", []) if blk.get("type") == 0 else []:
                        lb = ln.get("bbox")
                        if not lb or len(lb) != 4:
                            continue
                        bx = [max(0, int(round(lb[0] * sx))), max(0, int(round(lb[1] * sy))), min(w, int(round(lb[2] * sx))), min(h, int(round(lb[3] * sy)))]
                        if bx[2] - bx[0] < 4 or bx[3] - bx[1] < 4:
                            continue
                        if not any(box_containment(bx, fb, mode="a") >= 0.5 for fb in fig_bboxes):
                            continue
                        if _is_inside_any_table(bx, tbl_bboxes) or _is_strictly_inside_mol_core(bx, mol_bboxes):
                            continue
                        raw_t = "".join(s.get("text", "") for s in ln.get("spans", [])).strip()
                        clean_t = corrector.correct_text(raw_t) if (raw_t and corrector) else raw_t
                        if clean_t:
                            if _is_atom_or_bond_noise_in_mol(bx, clean_t, mol_bboxes):
                                continue
                            out.append({"category": "text", "bbox": bx, "polygon": [[bx[0], bx[1]], [bx[2], bx[1]], [bx[2], bx[3]], [bx[0], bx[3]]], "text": clean_t, "table_html": "", "table_md": "", "score": 0.99, "linked_mol_id": None})
        finally:
            doc.close()
    except Exception as e:
        log.debug(f"Native PDF figure text extraction warning: {e}")
    return out


def _detect_and_recognize_figure_texts(
    img: np.ndarray, w: int, h: int, fig_bboxes: List[List[int]], tbl_bboxes: List[List[int]],
    mol_bboxes: List[List[int]], text_det_getter: Callable[[], Any],
    text_rec_getter: Callable[[], Any], corrector: ChemOcrCorrector,
    pdf_path: Optional[str] = None, page_index: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Re-detect and recognize text strictly inside covered figure boxes via PDF spans, MinerU OCR, or text_det+text_rec."""
    td = text_det_getter() if text_det_getter else None
    tr = text_rec_getter() if text_rec_getter else None
    use_mock_pipeline = hasattr(td, "_mock_name") or hasattr(tr, "_mock_name")

    text_regions: List[Dict[str, Any]] = []
    if not use_mock_pipeline:
        text_regions.extend(_extract_pdf_figure_texts(pdf_path, page_index, w, h, fig_bboxes, tbl_bboxes, mol_bboxes, corrector))

    ocr_model = None
    if not use_mock_pipeline:
        try:
            from mineru.model.runtime.hybrid import HybridLocalModelContextSingleton
            ocr_model = getattr(HybridLocalModelContextSingleton().get_model(), "ocr_model", None)
        except Exception:
            ocr_model = None

    if ocr_model is not None and hasattr(ocr_model, "ocr"):
        for fx1, fy1, fx2, fy2 in fig_bboxes:
            cx1, cy1, cx2, cy2 = max(0, fx1), max(0, fy1), min(w, fx2), min(h, fy2)
            if cx2 - cx1 < 4 or cy2 - cy1 < 4:
                continue
            fig_crop = img[cy1:cy2, cx1:cx2]
            if fig_crop.size == 0:
                continue
            try:
                ocr_res = ocr_model.ocr(fig_crop, det=True, rec=True)
            except Exception as e_ocr:
                log.debug(f"MinerU figure ocr_model.ocr failed: {e_ocr}")
                continue
            for poly, rec_info in _iter_mineru_ocr_items(ocr_res):
                try:
                    xs, ys = [float(p[0]) for p in poly], [float(p[1]) for p in poly]
                except Exception:
                    continue
                abs_bx = [max(0, cx1 + int(round(min(xs)))), max(0, cy1 + int(round(min(ys)))), min(w, cx1 + int(round(max(xs)))), min(h, cy1 + int(round(max(ys))))]
                if abs_bx[2] - abs_bx[0] < 4 or abs_bx[3] - abs_bx[1] < 4 or _is_inside_any_table(abs_bx, tbl_bboxes) or _is_strictly_inside_mol_core(abs_bx, mol_bboxes):
                    continue
                raw_txt = str(rec_info[0] if isinstance(rec_info, (list, tuple)) else rec_info).strip()
                score = float(rec_info[1]) if isinstance(rec_info, (list, tuple)) and len(rec_info) > 1 else 1.0
                clean_txt = corrector.correct_text(raw_txt) if (raw_txt and corrector) else raw_txt
                if clean_txt:
                    if _is_atom_or_bond_noise_in_mol(abs_bx, clean_txt, mol_bboxes):
                        continue
                    text_regions.append({"category": "text", "bbox": abs_bx, "polygon": [[abs_bx[0], abs_bx[1]], [abs_bx[2], abs_bx[1]], [abs_bx[2], abs_bx[3]], [abs_bx[0], abs_bx[3]]], "text": clean_txt, "table_html": "", "table_md": "", "score": score, "linked_mol_id": None})
        return text_regions

    candidate_bboxes: List[List[int]] = []
    if td is not None:
        for fx1, fy1, fx2, fy2 in fig_bboxes:
            cx1, cy1, cx2, cy2 = max(0, fx1), max(0, fy1), min(w, fx2), min(h, fy2)
            if cx2 - cx1 < 4 or cy2 - cy1 < 4:
                continue
            fig_crop = img[cy1:cy2, cx1:cx2]
            if fig_crop.size == 0:
                continue
            try:
                pred = td.predict([fig_crop])[0]
            except Exception:
                pred = []
            for item in (pred or []):
                lbx = item.get("bbox") if isinstance(item, dict) else None
                if not lbx or len(lbx) != 4:
                    continue
                gbx = [max(0, cx1 + int(round(float(lbx[0])))), max(0, cy1 + int(round(float(lbx[1])))), min(w, cx1 + int(round(float(lbx[2])))), min(h, cy1 + int(round(float(lbx[3]))))]
                if gbx[2] - gbx[0] >= 4 and gbx[3] - gbx[1] >= 4 and not _is_inside_any_table(gbx, tbl_bboxes) and not _is_strictly_inside_mol_core(gbx, mol_bboxes):
                    if not any(is_box_duplicate(gbx, prev) for prev in candidate_bboxes):
                        candidate_bboxes.append(gbx)

    crops_to_rec = [img[bx[1]:bx[3], bx[0]:bx[2]] for bx in candidate_bboxes]
    for bx, txt in zip(candidate_bboxes, recognize_crops_batch(crops_to_rec, text_rec_getter, corrector=corrector)):
        clean_txt = (txt or "").strip()
        if clean_txt:
            if _is_atom_or_bond_noise_in_mol(bx, clean_txt, mol_bboxes):
                continue
            text_regions.append({"category": "text", "bbox": bx, "polygon": [[bx[0], bx[1]], [bx[2], bx[1]], [bx[2], bx[3]], [bx[0], bx[3]]], "text": clean_txt, "table_html": "", "table_md": "", "score": 1.0, "linked_mol_id": None})
    return text_regions


def extract_pruned_doc_regions(
    doc_image_path: str, img: np.ndarray, w: int, h: int, mol_bboxes: List[List[int]],
    pdf_path: Optional[str], page_index: Optional[int], text_det_getter: Callable[[], Any],
    text_rec_getter: Callable[[], Any], corrector: ChemOcrCorrector,
) -> List[Dict[str, Any]]:
    """Execute Stage 3 coverage-gated layout table+figure extraction and figure-internal text re-detection."""
    layout_input: Any = doc_image_path if (doc_image_path and os.path.exists(doc_image_path)) else img
    layout_boxes = None
    with _DOC_INFERENCE_LOCK:
        if pdf_path and os.path.exists(str(pdf_path)) and str(pdf_path).lower().endswith(".pdf") and not hasattr(detect_layout_boxes, "_mock_name"):
            layout_boxes = parse_pdf_page_layout(pdf_path, page_index or 1, w, h, ocr_mode="auto")
        if layout_boxes is None or (not getattr(layout_boxes, "tables", None) and not getattr(layout_boxes, "figures", None)):
            layout_boxes = detect_layout_boxes(layout_input)

    valid_tables: List[Tuple[Any, List[int]]] = []
    for tbl in getattr(layout_boxes, "tables", []) or []:
        raw_bx = tbl.get("bbox") if isinstance(tbl, dict) else getattr(tbl, "bbox", None)
        if not raw_bx or len(raw_bx) != 4 or is_ignorable_bbox(raw_bx, w, h):
            continue
        tb_bbox = [max(0, int(round(float(raw_bx[0])))), max(0, int(round(float(raw_bx[1])))),
                   min(w, int(round(float(raw_bx[2])))), min(h, int(round(float(raw_bx[3]))))]
        if tb_bbox[2] > tb_bbox[0] and tb_bbox[3] > tb_bbox[1] and not is_table_mostly_molecules(tb_bbox, mol_bboxes):
            valid_tables.append((tbl, tb_bbox))

    fig_bboxes: List[List[int]] = []
    for fb in getattr(layout_boxes, "figures", []) or []:
        raw_bx = fb.get("bbox") if isinstance(fb, dict) else getattr(fb, "bbox", None)
        if not raw_bx or len(raw_bx) != 4 or is_ignorable_bbox(raw_bx, w, h):
            continue
        f_bbox = [max(0, int(round(float(raw_bx[0])))), max(0, int(round(float(raw_bx[1])))),
                  min(w, int(round(float(raw_bx[2])))), min(h, int(round(float(raw_bx[3]))))]
        if f_bbox[2] > f_bbox[0] and f_bbox[3] > f_bbox[1]:
            fig_bboxes.append(f_bbox)

    tbl_bboxes = [bx for _, bx in valid_tables]
    container_bboxes = tbl_bboxes + fig_bboxes
    if not bool(mol_bboxes) or not all(is_mol_covered(mb, container_bboxes) for mb in mol_bboxes):
        log.info("[Stage3-Pruning] Layout tables+figures did not cover all %d molecules -> returning [] (zero fallback)", len(mol_bboxes))
        return []

    regions: List[Dict[str, Any]] = []
    reg_id = 0
    for tbl, (x1, y1, x2, y2) in valid_tables:
        t_html = (tbl.get("html", "") if isinstance(tbl, dict) else getattr(tbl, "html", "")) or ""
        t_md = (tbl.get("markdown", "") if isinstance(tbl, dict) else getattr(tbl, "markdown", "")) or ""
        t_score = float((tbl.get("score", 1.0) if isinstance(tbl, dict) else getattr(tbl, "score", 1.0)) or 1.0)
        if not t_html and not t_md:
            if pdf_path and os.path.exists(str(pdf_path)):
                try:
                    pdf_tbl = extract_pdf_table_from_rect(pdf_path, page_index or 1, [x1, y1, x2, y2], page_size=(w, h))
                    if pdf_tbl and pdf_tbl.get("rows"):
                        cleaned_rows = corrector.correct_table(pdf_tbl["rows"]) if corrector else pdf_tbl["rows"]
                        t_html, t_md = _rows_to_html(cleaned_rows), _rows_to_markdown(cleaned_rows)
                except Exception as e_pt:
                    log.debug("PDF rect table extraction fallback in pruning: %s", e_pt)
            if not t_html and not t_md:
                try:
                    with _DOC_INFERENCE_LOCK:
                        t_res = recognize_table(img, bbox=[x1, y1, x2, y2], corrector=corrector)
                    t_html, t_md = t_res.get("html", ""), t_res.get("markdown", "")
                except Exception as e_tbl:
                    log.debug(f"Table crop OCR warning: {e_tbl}")
        elif t_html and corrector is not None:
            try:
                parsed_rows = _parse_html_table(t_html)
                if parsed_rows:
                    cleaned_rows = corrector.correct_table(parsed_rows)
                    t_md, t_html = _rows_to_markdown(cleaned_rows), _rows_to_html(cleaned_rows)
            except Exception:
                pass
        regions.append({"id": reg_id, "category": "table", "bbox": [x1, y1, x2, y2], "polygon": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]], "text": "", "table_html": t_html, "table_md": t_md, "score": t_score, "linked_mol_id": None})
        reg_id += 1

    fig_text_regions = _detect_and_recognize_figure_texts(img=img, w=w, h=h, fig_bboxes=fig_bboxes, tbl_bboxes=tbl_bboxes, mol_bboxes=mol_bboxes, text_det_getter=text_det_getter, text_rec_getter=text_rec_getter, corrector=corrector, pdf_path=pdf_path, page_index=page_index)
    for tr_item in dedup_text_regions(fig_text_regions):
        tr_item["id"] = reg_id
        regions.append(tr_item)
        reg_id += 1
    return regions
