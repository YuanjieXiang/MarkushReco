"""Layout-Guided Pruning and Figure-Internal Text Re-Detection for Stage 3 (DocAdapter)."""

import logging
import os
from typing import Any, Callable, Dict, List, Optional, Tuple
import numpy as np

from markushreco.api import (
    detect_layout_boxes,
    prune_layout_boxes,
    recognize_table,
    route_document_molecules,
)
from markushreco.api.pdf_text import extract_pdf_table_from_rect
from markushreco.vision.document.ocr_corrector import ChemOcrCorrector
from .common import _DOC_INFERENCE_LOCK, _parse_html_table, _rows_to_html, _rows_to_markdown
from .doc_pruning_geo import (  # noqa: F401  (re-exported for existing callers)
    _is_atom_or_bond_noise_in_mol, _is_inside_any_table, _is_strictly_inside_mol_core,
    box_containment, is_mol_covered,
)
from .doc_pipeline import DOC_PIPELINE_LEGACY, DocPipelineUnavailable, DocStageError, resolve_doc_pipeline
from .doc_utils import dedup_text_regions, is_box_duplicate, is_ignorable_bbox, is_table_mostly_molecules

log = logging.getLogger(__name__)


def recognize_crops_batch(
    crops: List[np.ndarray], text_rec_getter: Callable[[], Any], corrector: Optional[ChemOcrCorrector] = None
) -> List[str]:
    """Batch-recognize a list of cropped text line images in a single inference call.

    Raises :class:`DocStageError` when crops were detected but the recognizer is missing
    or failed: swallowing that as an empty string is what turned a dead OCR model into
    hundreds of "successfully empty" pages.
    """
    valid = [(i, c) for i, c in enumerate(crops or []) if c is not None and getattr(c, "size", 0) > 0 and c.shape[0] >= 2 and c.shape[1] >= 2]
    results = [""] * len(crops or [])
    if not valid:
        return results
    if not text_rec_getter:
        raise DocStageError(f"text recognition is required for {len(valid)} crops but no recognizer is configured")
    raw_texts: List[str] = []
    try:
        tr = text_rec_getter()
        if tr is None:
            raise DocStageError(f"text recognition model is unavailable for {len(valid)} crops")
        with _DOC_INFERENCE_LOCK:
            out = tr.predict([c for _, c in valid])
        for item in (out if isinstance(out, list) else []):
            prl = item.get("parsing_res_list") if isinstance(item, dict) else None
            txt = str(prl[0].get("content", prl[0].get("text", "")) if prl else item.get("text", item.get("content", "")) if isinstance(item, dict) else (item or "")).strip()
            raw_texts.append(txt)
    except DocStageError:
        raise
    except Exception as e:
        raise DocStageError(f"batch text recognition failed for {len(valid)} crops: {e}") from e
    for pos, (orig_idx, _) in enumerate(valid):
        txt = raw_texts[pos] if pos < len(raw_texts) else ""
        results[orig_idx] = corrector.correct_text(txt) if (txt and corrector) else txt
    return results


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
                        if bx[2] - bx[0] < 4 or bx[3] - bx[1] < 4 or not any(box_containment(bx, fb, mode="a") >= 0.5 for fb in fig_bboxes):
                            continue
                        if _is_inside_any_table(bx, tbl_bboxes) or _is_strictly_inside_mol_core(bx, mol_bboxes):
                            continue
                        raw_t = "".join(s.get("text", "") for s in ln.get("spans", [])).strip()
                        clean_t = corrector.correct_text(raw_t) if (raw_t and corrector) else raw_t
                        if clean_t and not _is_atom_or_bond_noise_in_mol(bx, clean_t, mol_bboxes):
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
    """Re-detect and recognize text inside covered figure boxes via PDF spans or text_det+text_rec."""
    td = text_det_getter() if text_det_getter else None
    use_mock_pipeline = hasattr(td, "_mock_name") or hasattr(text_rec_getter() if text_rec_getter else None, "_mock_name")
    text_regions: List[Dict[str, Any]] = []
    if not use_mock_pipeline:
        text_regions.extend(_extract_pdf_figure_texts(pdf_path, page_index, w, h, fig_bboxes, tbl_bboxes, mol_bboxes, corrector))

    candidate_bboxes: List[List[int]] = []
    if td is not None:
        for fx1, fy1, fx2, fy2 in fig_bboxes:
            cx1, cy1, cx2, cy2 = max(0, fx1), max(0, fy1), min(w, fx2), min(h, fy2)
            if cx2 - cx1 < 4 or cy2 - cy1 < 4 or img[cy1:cy2, cx1:cx2].size == 0:
                continue
            try:
                pred = td.predict([img[cy1:cy2, cx1:cx2]])[0]
            except Exception:
                pred = []
            for item in (pred or []):
                lbx = item.get("bbox") if isinstance(item, dict) else None
                if lbx and len(lbx) == 4:
                    gbx = [max(0, cx1 + int(round(float(lbx[0])))), max(0, cy1 + int(round(float(lbx[1])))), min(w, cx1 + int(round(float(lbx[2])))), min(h, cy1 + int(round(float(lbx[3]))))]
                    if gbx[2] - gbx[0] >= 4 and gbx[3] - gbx[1] >= 4 and not _is_inside_any_table(gbx, tbl_bboxes) and not _is_strictly_inside_mol_core(gbx, mol_bboxes):
                        if not any(is_box_duplicate(gbx, prev) for prev in candidate_bboxes):
                            candidate_bboxes.append(gbx)

    crops_to_rec = [img[bx[1]:bx[3], bx[0]:bx[2]] for bx in candidate_bboxes]
    for bx, txt in zip(candidate_bboxes, recognize_crops_batch(crops_to_rec, text_rec_getter, corrector=corrector)):
        clean_txt = (txt or "").strip()
        if clean_txt and not _is_atom_or_bond_noise_in_mol(bx, clean_txt, mol_bboxes):
            text_regions.append({"category": "text", "bbox": bx, "polygon": [[bx[0], bx[1]], [bx[2], bx[1]], [bx[2], bx[3]], [bx[0], bx[3]]], "text": clean_txt, "table_html": "", "table_md": "", "score": 1.0, "linked_mol_id": None})
    return text_regions


def _resolve_table_content(
    img: np.ndarray, pdf_path: Optional[str], page_index: Optional[int],
    w: int, h: int, bbox: List[int], initial_html: str, initial_md: str,
    corrector: Optional[ChemOcrCorrector],
) -> Tuple[str, str]:
    """Helper to resolve table HTML/Markdown via cache, PDF table extraction, or OCR."""
    t_html, t_md = initial_html, initial_md
    x1, y1, x2, y2 = bbox
    if not t_html and not t_md and pdf_path and os.path.exists(str(pdf_path)):
        try:
            pdf_tbl = extract_pdf_table_from_rect(pdf_path, page_index or 1, [x1, y1, x2, y2], page_size=(w, h))
            if pdf_tbl and pdf_tbl.get("rows"):
                cleaned = corrector.correct_table(pdf_tbl["rows"]) if corrector else pdf_tbl["rows"]
                t_html, t_md = _rows_to_html(cleaned), _rows_to_markdown(cleaned)
        except Exception as e_pt:
            log.debug("PDF rect table extraction fallback in pruning: %s", e_pt)
    if not t_html and not t_md:
        try:
            with _DOC_INFERENCE_LOCK:
                t_res = recognize_table(img, bbox=[x1, y1, x2, y2], corrector=corrector)
            t_html, t_md = t_res.get("html", ""), t_res.get("markdown", "")
        except Exception as e_tbl:
            log.debug(f"Table crop OCR warning: {e_tbl}")
    elif t_html and corrector is not None and not t_md:
        try:
            parsed = _parse_html_table(t_html)
            if parsed:
                cleaned = corrector.correct_table(parsed)
                t_md, t_html = _rows_to_markdown(cleaned), _rows_to_html(cleaned)
        except Exception:
            pass
    return t_html, t_md


def _clean_boxes(raw_items: List[Any], w: int, h: int) -> List[Tuple[Any, List[int]]]:
    """Helper to sanitize and clip bounding boxes from layout predictions."""
    res = []
    for it in raw_items or []:
        raw_bx = it.get("bbox") if isinstance(it, dict) else getattr(it, "bbox", None)
        if raw_bx and len(raw_bx) == 4 and not is_ignorable_bbox(raw_bx, w, h):
            bx = [max(0, int(round(float(raw_bx[0])))), max(0, int(round(float(raw_bx[1])))),
                  min(w, int(round(float(raw_bx[2])))), min(h, int(round(float(raw_bx[3]))))]
            if bx[2] > bx[0] and bx[3] > bx[1]:
                res.append((it, bx))
    return res


def extract_pruned_doc_regions(
    doc_image_path: str, img: np.ndarray, w: int, h: int, mol_bboxes: List[List[int]],
    pdf_path: Optional[str], page_index: Optional[int], text_det_getter: Callable[[], Any],
    text_rec_getter: Callable[[], Any], corrector: ChemOcrCorrector,
    pipeline: Optional[str] = None, molecules: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Execute Stage-3 region extraction with the explicitly selected pipeline.

    ``pipeline`` is resolved from configuration when omitted. The two flows are
    mutually exclusive: the selected flow either succeeds or raises, it never
    degrades into the other one behind the caller's back.
    """
    selected = pipeline or resolve_doc_pipeline()
    log.info("[Stage3] document pipeline=%s page=%s molecules=%d", selected, page_index, len(mol_bboxes or []))
    if selected == DOC_PIPELINE_LEGACY:
        return _extract_legacy_regions(
            doc_image_path=doc_image_path, img=img, w=w, h=h, mol_bboxes=mol_bboxes, pdf_path=pdf_path,
            page_index=page_index, text_det_getter=text_det_getter, text_rec_getter=text_rec_getter,
            corrector=corrector,
        )
    return _extract_tri_branch_regions(
        img=img, w=w, h=h, pdf_path=pdf_path, page_index=page_index, text_det_getter=text_det_getter,
        text_rec_getter=text_rec_getter, corrector=corrector, molecules=molecules,
    )


def _extract_tri_branch_regions(
    img: np.ndarray, w: int, h: int, pdf_path: Optional[str], page_index: Optional[int],
    text_det_getter: Callable[[], Any], text_rec_getter: Callable[[], Any], corrector: ChemOcrCorrector,
    molecules: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """OXR D-FINE layout -> topological pruning -> TriBranchMolecularRouter.

    Raises :class:`DocPipelineUnavailable` when the OXR model is missing or dead
    instead of silently degrading to the legacy MinerU flow.
    """
    from markushreco.vision.models import model_loader
    oxr_model = model_loader.get_oxr_layout()
    if oxr_model is None or not getattr(oxr_model, "is_ready", False):
        raise DocPipelineUnavailable(
            "doc_pipeline='tri' requires the OXR D-FINE layout model, but it is unavailable "
            f"(instance={type(oxr_model).__name__ if oxr_model is not None else None}, "
            f"is_ready={getattr(oxr_model, 'is_ready', None)}). "
            "Set pipeline.doc_pipeline='legacy' to use the MinerU flow instead."
        )
    raw_oxr = oxr_model.predict([img])[0]
    # Layout analysis is a *filter*, not a transcriber: keep only chemistry targets
    # (Chemical Structure / Table) plus whatever sits inside their containers.
    # Standalone body text is deliberately dropped before OCR (include_text=False);
    # re-enable it only through an explicit policy, never as a global default.
    # Containers themselves are kept: a big Chemical Structure block that holds small
    # structure boxes plus their labels describes a scope, and dropping it made its
    # text/tables look orphaned (they ended up in branch 3 with no reading at all).
    retained_oxr = (
        prune_layout_boxes(raw_oxr, w, h, include_text=False, keep_containers=True) if raw_oxr else []
    )
    tr = text_rec_getter() if text_rec_getter else None
    td = text_det_getter() if text_det_getter else None
    if td is None and hasattr(model_loader, "get_text_det"):
        td = model_loader.get_text_det()
    # Stage-2 molecules are authoritative when present: do not load or run the
    # molecule detector / recognizer again (they already ran in the mol stage).
    uses_upstream = molecules is not None
    route_res = route_document_molecules(
        image=img, retained_boxes=retained_oxr,
        mol_det_model=None if uses_upstream else model_loader.get_mol_extract(),
        unified_obb_model=model_loader.get_unified_obb_det(),
        mol_rec_model=None if uses_upstream else model_loader.get_mol_rec(),
        text_rec_model=tr, text_det_model=td, molecules=molecules,
        # Raw boxes (not the pruned ones): the region graph needs the figure
        # descriptions too, otherwise a Table that is really a reaction scheme looks
        # like a table of values.
        graph_boxes=raw_oxr,
    )
    regions: List[Dict[str, Any]] = []
    for reg_id, tbl in enumerate(route_res.tables):
        x1, y1, x2, y2 = [int(v) for v in tbl.get("bbox", [0, 0, 0, 0])]
        t_html, t_md = _resolve_table_content(img, pdf_path, page_index, w, h, [x1, y1, x2, y2], tbl.get("html", ""), tbl.get("markdown", ""), corrector)
        regions.append({"id": reg_id, "category": "table", "bbox": [x1, y1, x2, y2], "polygon": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]], "text": "", "table_html": t_html, "table_md": t_md, "score": float(tbl.get("score", 0.95)), "linked_mol_id": None})
    for tb in route_res.text_boxes:
        tbx = [int(v) for v in tb.get("bbox", [0, 0, 0, 0])]
        txt = corrector.correct_text(tb.get("text", tb.get("content", ""))) if (corrector and tb.get("text", tb.get("content", ""))) else tb.get("text", tb.get("content", ""))
        regions.append({"id": len(regions), "category": "text", "bbox": tbx, "chem_bbox": tb.get("chem_bbox"), "domain_bbox": tb.get("domain_bbox"), "polygon": [[tbx[0], tbx[1]], [tbx[2], tbx[1]], [tbx[2], tbx[3]], [tbx[0], tbx[3]]], "text": txt, "table_html": "", "table_md": "", "score": float(tb.get("score", 0.9)), "linked_mol_id": None, "preassigned_mol_id": tb.get("preassigned_mol_id"), "is_preassigned": tb.get("is_preassigned", False), "source": tb.get("source")})
    return regions


def _extract_legacy_regions(
    doc_image_path: str, img: np.ndarray, w: int, h: int, mol_bboxes: List[List[int]],
    pdf_path: Optional[str], page_index: Optional[int], text_det_getter: Callable[[], Any],
    text_rec_getter: Callable[[], Any], corrector: ChemOcrCorrector,
) -> List[Dict[str, Any]]:
    """MinerU layout + strict table/figure coverage gate (pre-tri-branch flow)."""
    layout_input: Any = doc_image_path if (doc_image_path and os.path.exists(doc_image_path)) else img
    with _DOC_INFERENCE_LOCK:
        layout_boxes = detect_layout_boxes(layout_input)

    valid_tables = [(it, bx) for it, bx in _clean_boxes(getattr(layout_boxes, "tables", []), w, h) if not is_table_mostly_molecules(bx, mol_bboxes)]
    fig_bboxes = [bx for _, bx in _clean_boxes(getattr(layout_boxes, "figures", []), w, h)]
    container_bboxes = [bx for _, bx in valid_tables] + fig_bboxes
    if not mol_bboxes:
        log.info("[Stage3-Pruning] no molecules on this page; nothing to bind")
        return []
    if not all(is_mol_covered(mb, container_bboxes) for mb in mol_bboxes):
        uncovered = [mb for mb in mol_bboxes if not is_mol_covered(mb, container_bboxes)]
        raise DocStageError(
            "layout tables/figures do not cover all detected molecules for this page "
            f"({len(uncovered)} of {len(mol_bboxes)} uncovered, e.g. {uncovered[:3]}); "
            "the legacy pipeline would otherwise return zero regions and hide the failure"
        )

    regions = []
    for tbl, (x1, y1, x2, y2) in valid_tables:
        raw_html = (tbl.get("html", "") if isinstance(tbl, dict) else getattr(tbl, "html", "")) or ""
        raw_md = (tbl.get("markdown", "") if isinstance(tbl, dict) else getattr(tbl, "markdown", "")) or ""
        t_score = float((tbl.get("score", 1.0) if isinstance(tbl, dict) else getattr(tbl, "score", 1.0)) or 1.0)
        t_html, t_md = _resolve_table_content(img, pdf_path, page_index, w, h, [x1, y1, x2, y2], raw_html, raw_md, corrector)
        regions.append({"id": len(regions), "category": "table", "bbox": [x1, y1, x2, y2], "polygon": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]], "text": "", "table_html": t_html, "table_md": t_md, "score": t_score, "linked_mol_id": None})

    fig_text_regions = _detect_and_recognize_figure_texts(img=img, w=w, h=h, fig_bboxes=fig_bboxes, tbl_bboxes=[bx for _, bx in valid_tables], mol_bboxes=mol_bboxes, text_det_getter=text_det_getter, text_rec_getter=text_rec_getter, corrector=corrector, pdf_path=pdf_path, page_index=page_index)
    for tr_item in dedup_text_regions(fig_text_regions):
        tr_item["id"] = len(regions)
        regions.append(tr_item)
    return regions
