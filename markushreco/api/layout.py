# -*- coding: utf-8 -*-
"""
Document Layout Parsing API.
Provides high-level layout analysis extracting figures, tables, and text regions
using MinerU DocParsing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import logging
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Union
import cv2
import numpy as np
from PIL import Image

from markushreco.core.utils.table_format import rows_to_markdown, _rows_to_markdown
from markushreco.vision.models import model_loader
from markushreco.vision.document.table_struct import normalize_paddle_table, _parse_html_table

log = logging.getLogger(__name__)

FIGURE_LABELS: Set[str] = {
    "image", "figure", "picture", "display_formula", "formula", "chem", "molecule",
    "chemical structure", "Chemical Structure", "chemical_structure", "Picture",
}
TABLE_LABELS: Set[str] = {"table", "Table"}
TEXT_LABELS: Set[str] = {
    "text", "Text", "title", "Title", "paragraph_title", "header", "footer",
    "reference", "caption", "Caption", "footnote", "Footnote", "author", "abstract",
    "Formula", "code block", "Code Block",
}


class LayoutBox(dict):
    """Dict subclass supporting both d['bbox'] and d.bbox attribute access."""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name)


from markushreco.core.utils.image_loader import ensure_bgr_image

_load_image_np = ensure_bgr_image


@dataclass
class DocumentLayout:
    """Structured representation of document layout parsing results."""

    figures: List[Dict[str, Any]] = field(default_factory=list)
    tables: List[Dict[str, Any]] = field(default_factory=list)
    texts: List[Dict[str, Any]] = field(default_factory=list)
    width: int = 0
    height: int = 0
    raw_blocks: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"figures": self.figures, "tables": self.tables, "texts": self.texts, "width": self.width, "height": self.height, "raw_blocks": self.raw_blocks}

    def __getitem__(self, item: str) -> Any: return getattr(self, item)
    def __contains__(self, item: str) -> bool: return hasattr(self, item)
    def get(self, item: str, default: Any = None) -> Any: return getattr(self, item, default)
    def keys(self) -> List[str]: return ["figures", "tables", "texts", "width", "height", "raw_blocks"]


def _parse_mineru_blocks_into_layout_result(
    raw_blocks: List[Dict[str, Any]], w: int, h: int, ocr_mode: str = "txt"
) -> DocumentLayout:
    figures: List[Dict[str, Any]] = []
    tables: List[Dict[str, Any]] = []
    texts: List[Dict[str, Any]] = []

    for b in raw_blocks or []:
        if not isinstance(b, dict):
            continue
        lbl = str(b.get("label", b.get("type", ""))).lower()
        bbox = b.get("bbox")
        if not bbox or len(bbox) != 4:
            continue

        x1, y1, x2, y2 = [int(round(float(v))) for v in bbox]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        if x2 <= x1 or y2 <= y1:
            continue

        score = float(b.get("score", 0.90))

        if lbl in FIGURE_LABELS:
            poly = b.get("polygon")
            if not poly or len(poly) < 3:
                poly = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
            figures.append(LayoutBox({
                "id": f"fig_{len(figures)}",
                "bbox": [x1, y1, x2, y2],
                "polygon": poly,
                "score": score,
                "label": lbl,
            }))
        elif lbl in TABLE_LABELS:
            tbl_html = str(b.get("html", "") or "")
            tbl_content = str(b.get("content", "")).strip()
            tbl_md = ""
            if tbl_html:
                try:
                    parsed_rows = _parse_html_table(tbl_html)
                    if parsed_rows:
                        tbl_md = _rows_to_markdown(parsed_rows)
                except Exception as e_html:
                    log.debug(f"Failed to convert HTML table to markdown: {e_html}")
            if not tbl_md and tbl_content:
                tbl_md = tbl_content
            tables.append(LayoutBox({
                "id": f"tbl_{len(tables)}",
                "bbox": [x1, y1, x2, y2],
                "label": "table",
                "score": score,
                "html": tbl_html,
                "markdown": tbl_md,
                "content": tbl_content,
            }))
        elif lbl in TEXT_LABELS or not lbl:
            content = str(b.get("content", b.get("text", ""))).strip()
            if content or ocr_mode != "ocr":
                texts.append(LayoutBox({
                    "id": f"text_{len(texts)}",
                    "bbox": [x1, y1, x2, y2],
                    "label": lbl or "text",
                    "score": score,
                    "text": content,
                    "content": content,
                }))

    return DocumentLayout(
        figures=figures, tables=tables, texts=texts, width=w, height=h, raw_blocks=list(raw_blocks or [])
    )


def detect_layout_boxes(
    image: Union[np.ndarray, Image.Image, str, Path],
) -> DocumentLayout:
    """Detect document layout bounding boxes (tables, figures, text regions) WITHOUT OCR."""
    results = detect_layout_boxes_batch([image])
    return results[0] if results else DocumentLayout()


def detect_layout_boxes_batch(
    images: List[Union[np.ndarray, Image.Image, str, Path]],
) -> List[DocumentLayout]:
    """Detect layout bounding boxes for a batch of images with zero OCR-rec overhead."""
    return parse_document_layout_batch(images, ocr_mode="txt")


def parse_document_layout(
    image: Union[np.ndarray, Image.Image, str, Path],
    ocr_mode: str = "ocr",
) -> DocumentLayout:
    """Parse the visual layout of a single document image."""
    results = parse_document_layout_batch([image], ocr_mode=ocr_mode)
    return results[0] if results else DocumentLayout()


def parse_document_layout_batch(
    images: List[Union[np.ndarray, Image.Image, str, Path]],
    ocr_mode: str = "ocr",
    engine: str = "auto",
) -> List[DocumentLayout]:
    """Parse document layout for a batch of images using OXR D-FINE with TopoPruner or MinerU."""
    if not images:
        return []

    np_images = [_load_image_np(img) for img in images]
    layouts: List[DocumentLayout] = []

    oxr_preds: Optional[List[List[Dict[str, Any]]]] = None
    if engine in ("auto", "oxr", "oxr_dfine"):
        try:
            oxr_model = model_loader.get_oxr_layout()
            if oxr_model is not None and getattr(oxr_model, "is_ready", False):
                from markushreco.vision.document.topo_pruner import topo_prune_layout_boxes
                raw_oxr = oxr_model.predict(np_images)
                oxr_preds = []
                for im, p_list in zip(np_images, raw_oxr):
                    ih, iw = im.shape[:2]
                    pruned = topo_prune_layout_boxes(p_list, iw, ih)
                    oxr_preds.append(pruned)
        except Exception as e_oxr:
            log.debug(f"OXRLayoutModel prediction fallback to MinerU: {e_oxr}")
            oxr_preds = None

    direct_preds: Optional[List[List[Dict[str, Any]]]] = None
    doc_parser = None
    if oxr_preds is None:
        try:
            doc_parser = model_loader.get_doc_parsing()
        except Exception as e:
            log.warning(f"Could not load doc_parsing engine: {e}")
            doc_parser = None

        if ocr_mode == "txt" and not hasattr(doc_parser, "_mock_name"):
            try:
                from mineru.model.runtime.hybrid import HybridLocalModelContextSingleton
                ctx = HybridLocalModelContextSingleton().get_model()
                layout_model = getattr(ctx, "layout_model", None)
                if layout_model is not None:
                    if hasattr(layout_model, "batch_predict"):
                        direct_preds = layout_model.batch_predict(np_images)
                    elif hasattr(layout_model, "predict"):
                        direct_preds = [layout_model.predict(im) for im in np_images]
            except Exception as e_lm:
                log.debug(f"Direct MinerU layout_model prediction fallback: {e_lm}")
                direct_preds = None

    for idx, (orig_img, mat) in enumerate(zip(images, np_images)):
        h, w = mat.shape[:2]
        raw_blocks: List[Dict[str, Any]] = []

        if oxr_preds is not None and idx < len(oxr_preds):
            raw_blocks = [
                {
                    "type": item.get("label", ""),
                    "label": item.get("label", ""),
                    "bbox": item.get("bbox"),
                    "score": item.get("score", 1.0),
                }
                for item in oxr_preds[idx]
                if isinstance(item, dict) and item.get("bbox")
            ]
        elif direct_preds is not None and idx < len(direct_preds) and isinstance(direct_preds[idx], list):
            raw_blocks = [
                {
                    "type": item.get("label", item.get("type", "")),
                    "label": item.get("label", item.get("type", "")),
                    "bbox": item.get("bbox"),
                    "score": item.get("score", 1.0),
                }
                for item in direct_preds[idx]
                if isinstance(item, dict) and item.get("bbox")
            ]
        elif doc_parser is not None:
            try:
                pred_input: Union[str, np.ndarray] = mat
                if isinstance(orig_img, (str, Path)):
                    p = Path(orig_img)
                    if p.is_file():
                        pred_input = str(p.resolve())
                res = doc_parser.predict([pred_input], ocr_mode=ocr_mode, target_size=(w, h))
                raw_blocks = res[0].get("parsing_res_list", []) if res else []
            except Exception as pred_err:
                log.warning(f"DocParsing prediction failed: {pred_err}")
                raw_blocks = []

        layouts.append(_parse_mineru_blocks_into_layout_result(raw_blocks, w, h, ocr_mode=ocr_mode))

    return layouts


def parse_pdf_page_layout(
    pdf_path: Union[str, Path],
    page_index: int,
    target_width: int,
    target_height: int,
    ocr_mode: str = "auto",
    tier: str = "basic",
) -> DocumentLayout:
    """Parse a single 1-based page of a native PDF using MinerU's native PDF pipeline."""
    p = Path(pdf_path) if pdf_path else None
    if not p or not p.is_file() or p.suffix.lower() != ".pdf":
        return DocumentLayout(width=target_width, height=target_height)
    try:
        doc_parser = model_loader.get_doc_parsing()
    except Exception as e:
        log.warning(f"Could not load doc_parsing engine for PDF page layout: {e}")
        return DocumentLayout(width=target_width, height=target_height)
    if doc_parser is None:
        return DocumentLayout(width=target_width, height=target_height)
    try:
        pg = max(1, int(page_index or 1))
        res = doc_parser.predict(
            [str(p.resolve())],
            ocr_mode=ocr_mode,
            image_analysis=True,
            page_range=f"{pg}-{pg}",
            target_size=(target_width, target_height),
            tier=tier,
        )
        raw_blocks = res[0].get("parsing_res_list", []) if res else []
        return _parse_mineru_blocks_into_layout_result(raw_blocks, target_width, target_height, ocr_mode=ocr_mode)
    except Exception as e_pdf:
        log.warning(f"Native PDF layout parsing failed for {p} page {page_index}: {e_pdf}")
        return DocumentLayout(width=target_width, height=target_height)
