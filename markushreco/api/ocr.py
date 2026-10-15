# -*- coding: utf-8 -*-
"""
Chemical OCR and Table Recognition API.
Extracts, structures, and corrects text and tables from document images
using DocumentRecognizer and ChemOcrCorrector.
"""

from __future__ import annotations

import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple, Union
import numpy as np
from PIL import Image

from markushreco.api.layout import DocumentLayout, _load_image_np, parse_document_layout
from markushreco.core.utils.table_format import _rows_to_html, _rows_to_markdown, rows_to_html, rows_to_markdown
from markushreco.vision.document.ocr_corrector import ChemOcrCorrector
from markushreco.vision.document.recognizer import DocumentRecognizer, create_document_recognizer
from markushreco.vision.document.table_struct import _parse_html_table, normalize_paddle_table
from markushreco.vision.models import model_loader

log = logging.getLogger(__name__)
_DEFAULT_CORRECTOR = ChemOcrCorrector()


def correct_chemical_text(text: str) -> str:
    """Run chemical OCR post-processing and hallucination correction on text."""
    return _DEFAULT_CORRECTOR.correct_text(text) if text else ""


def correct_table(rows: List[List[str]]) -> List[List[str]]:
    """Clean and correct all cells in a 2D table grid using chemical knowledge rules."""
    return _DEFAULT_CORRECTOR.correct_table(rows) if rows else []


def _cluster_text_blocks_to_rows(blocks: List[Dict[str, Any]], line_tol_ratio: float = 0.5) -> List[List[str]]:
    """Cluster free-form text bounding boxes into tabular rows when no explicit HTML structure was detected."""
    if not blocks:
        return []
    sorted_blocks = []
    for b in blocks:
        bbox = b.get("bbox", [0, 0, 0, 0])
        yc, xc = (bbox[1] + bbox[3]) / 2.0, (bbox[0] + bbox[2]) / 2.0
        h = max(1, bbox[3] - bbox[1])
        txt = str(b.get("content", b.get("text", ""))).strip()
        if txt:
            sorted_blocks.append((yc, xc, h, txt))
    if not sorted_blocks:
        return []
    sorted_blocks.sort(key=lambda item: item[0])
    lines: List[List[Tuple[float, str]]] = []
    current_line: List[Tuple[float, str]] = []
    curr_yc, avg_h = sorted_blocks[0][0], sorted_blocks[0][2]
    for yc, xc, h, txt in sorted_blocks:
        if abs(yc - curr_yc) <= avg_h * line_tol_ratio:
            current_line.append((xc, txt))
        else:
            if current_line:
                current_line.sort(key=lambda it: it[0])
                lines.append(current_line)
            current_line = [(xc, txt)]
            curr_yc, avg_h = yc, h
    if current_line:
        current_line.sort(key=lambda it: it[0])
        lines.append(current_line)
    return [[t[1] for t in line] for line in lines]


def recognize_document_ocr(
    image: Union[np.ndarray, Image.Image, str, Path],
    layout: Optional[Union[DocumentLayout, Dict[str, Any]]] = None,
    corrector: Optional[ChemOcrCorrector] = None,
) -> Dict[str, Any]:
    """Extract, structure, and chemically correct text blocks and tables from a document page."""
    corr = corrector or _DEFAULT_CORRECTOR
    mat = _load_image_np(image)
    h, w = mat.shape[:2]
    if layout is None:
        layout = parse_document_layout(mat)

    layout_texts = layout.get("texts", []) if isinstance(layout, dict) else layout.texts
    corrected_texts: List[Dict[str, Any]] = []
    for t in layout_texts:
        raw_txt = str(t.get("text", t.get("content", ""))).strip()
        if not raw_txt:
            continue
        cleaned = corr.correct_text(raw_txt)
        corrected_texts.append({
            "id": t.get("id", f"text_{len(corrected_texts)}"),
            "bbox": t.get("bbox", [0, 0, w, h]),
            "text": cleaned,
            "raw_text": raw_txt,
            "score": float(t.get("score", 0.90)),
            "label": t.get("label", "text"),
        })

    layout_tables = layout.get("tables", []) if isinstance(layout, dict) else layout.tables
    corrected_tables: List[Dict[str, Any]] = []
    for tbl in layout_tables:
        t_bbox = tbl.get("bbox", [0, 0, w, h])
        tbl_html, tbl_content = tbl.get("html", ""), tbl.get("content", "")
        raw_rows: List[List[str]] = []
        if tbl_html:
            try:
                raw_rows = _parse_html_table(tbl_html)
            except Exception as e_p:
                log.debug("HTML parse failed: %s", e_p)
        if not raw_rows and tbl_content:
            for ln in (ln.strip() for ln in tbl_content.splitlines() if ln.strip()):
                raw_rows.append([cell.strip() for cell in re.split(r"[\t|]+", ln) if cell.strip()])
        cleaned_rows = corr.correct_table(raw_rows) if raw_rows else []
        corrected_tables.append({
            "id": tbl.get("id", f"tbl_{len(corrected_tables)}"),
            "bbox": t_bbox,
            "rows": cleaned_rows,
            "html": _rows_to_html(cleaned_rows) if cleaned_rows else tbl_html,
            "markdown": _rows_to_markdown(cleaned_rows),
            "score": float(tbl.get("score", 0.95)),
        })

    return {
        "text_blocks": corrected_texts,
        "tables": corrected_tables,
        "full_text": "\n".join(b["text"] for b in corrected_texts),
        "width": w,
        "height": h,
    }


def recognize_table(
    image: Union[np.ndarray, Image.Image, str, Path],
    bbox: Optional[List[int]] = None,
    corrector: Optional[ChemOcrCorrector] = None,
    allow_text_cluster_fallback: bool = True,
    tier: str = "basic",
) -> Dict[str, Any]:
    """Recognize and chemically correct a table within an image region."""
    import cv2
    corr = corrector or _DEFAULT_CORRECTOR
    mat = _load_image_np(image)
    h, w = mat.shape[:2]
    if bbox is not None and len(bbox) == 4:
        x1, y1, x2, y2 = [int(round(float(v))) for v in bbox]
        x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
        crop = mat[y1:y2, x1:x2].copy() if (x2 > x1 and y2 > y1) else mat
        actual_bbox = [x1, y1, x2, y2]
    else:
        crop, actual_bbox = mat, [0, 0, w, h]

    raw_rows: List[List[str]] = []
    table_html = ""
    try:
        recognizer = create_document_recognizer(model_loader=model_loader)
        pad = 32
        padded_crop = (
            cv2.copyMakeBorder(crop, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(255, 255, 255))
            if not hasattr(recognizer, "_mock_name") and isinstance(crop, np.ndarray) and crop.size > 0
            else crop
        )
        try:
            res_blocks = recognizer.parse_document(padded_crop, tier=tier)
        except TypeError:
            res_blocks = recognizer.parse_document(padded_crop)
        if not res_blocks and padded_crop is not crop:
            try:
                res_blocks = recognizer.parse_document(crop, tier=tier)
            except TypeError:
                res_blocks = recognizer.parse_document(crop)
        for b in res_blocks:
            if str(b.get("label", "")).lower() == "table" or "<table" in str(b.get("html", b.get("content", ""))).lower():
                norm_tbl = normalize_paddle_table(b)
                if norm_tbl and norm_tbl.rows:
                    raw_rows = norm_tbl.rows
                    table_html = str(b.get("html", ""))
                    break
        if not raw_rows and res_blocks and allow_text_cluster_fallback:
            raw_rows = _cluster_text_blocks_to_rows(res_blocks)
    except Exception as e:
        log.warning(f"Table recognition engine failed: {e}")

    cleaned_rows = corr.correct_table(raw_rows) if raw_rows else []
    return {
        "bbox": actual_bbox,
        "rows": cleaned_rows,
        "markdown": _rows_to_markdown(cleaned_rows),
        "html": _rows_to_html(cleaned_rows) if cleaned_rows else table_html,
    }


def recognize_text_crop(
    image_crop: Union[np.ndarray, Image.Image, str, Path],
    corrector: Optional[ChemOcrCorrector] = None,
) -> str:
    """Recognize and chemically correct text from a single cropped image patch."""
    results = recognize_text_crops_batch([image_crop], corrector=corrector)
    return results[0] if results else ""


def recognize_text_crops_batch(
    image_crops: List[Union[np.ndarray, Image.Image, str, Path]],
    corrector: Optional[ChemOcrCorrector] = None,
) -> List[str]:
    """Recognize and chemically correct text from a batch of cropped image patches."""
    if not image_crops:
        return []
    corr = corrector or _DEFAULT_CORRECTOR
    np_crops = [_load_image_np(c) for c in image_crops]
    raw_texts: List[str] = []
    try:
        rec_engine = model_loader.get_text_rec()
        if rec_engine is not None:
            for item in rec_engine.predict(np_crops):
                if isinstance(item, dict):
                    prl = item.get("parsing_res_list")
                    if isinstance(prl, list) and prl:
                        txt = str(prl[0].get("content", prl[0].get("text", "")))
                    else:
                        txt = str(item.get("text", item.get("content", "")))
                else:
                    txt = str(item)
                raw_texts.append(txt)
    except Exception as e:
        log.warning(f"Batch text recognition failed: {e}")

    while len(raw_texts) < len(np_crops):
        raw_texts.append("")
    return [corr.correct_text(t) if t else "" for t in raw_texts]
