# -*- coding: utf-8 -*-
"""Fast PDF Page & Embedded Image Molecule Scanner.

Scans PDF pages at high speed using PyMuPDF and YOLO MolDet to detect
chemical structures, extract Markush scaffolds, and map them to page coordinates.
"""

from __future__ import annotations

import io
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import cv2
import fitz
import numpy as np
from PIL import Image

from markushreco.api import (
    detect_molecules,
    molgraph_to_cxsmiles,
    recognize_molecule,
    recognize_molecule_batch,
)
from markushreco.pipeline.document.assembler import extract_r_symbols_from_cxsmiles, is_markush_cxsmiles
from markushreco.pipeline.pdf.schemas import PDFPageMolecule

log = logging.getLogger(__name__)


def _extract_attachment_points(cxsmiles: str) -> List[str]:
    """Parse variable attachment point labels from CXSMILES string (delegated to canonical extractor)."""
    return extract_r_symbols_from_cxsmiles(cxsmiles)



class PDFMoleculeScanner:
    """Fast scanner detecting molecular structures in PDF documents."""

    def __init__(
        self,
        conf_threshold: float = 0.25,
        render_dpi: int = 150,
        enable_vector_fallback: bool = True,
    ) -> None:
        self.conf_threshold = conf_threshold
        self.render_dpi = render_dpi
        self.enable_vector_fallback = enable_vector_fallback

    def scan_page(
        self,
        doc: fitz.Document,
        page_idx: int,
    ) -> List[PDFPageMolecule]:
        """Scan a single PDF page for molecular structures."""
        page = doc[page_idx]
        found_mols: List[PDFPageMolecule] = []

        # 1. Fast Path: Scan all embedded raster images (XObjects)
        images = page.get_images()
        for img_info in images:
            xref = img_info[0]
            try:
                base_img = doc.extract_image(xref)
                img_bytes = base_img.get("image")
                if not img_bytes:
                    continue
                pil_img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
                iw, ih = pil_img.size
                if iw < 40 or ih < 40:
                    continue  # Skip tiny icons / bullets

                np_img = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
                detected = detect_molecules(np_img, conf_threshold=self.conf_threshold)
                if not detected:
                    continue

                rects = page.get_image_rects(xref)
                page_rect = rects[0] if rects else page.rect
                scale_x = (page_rect.x1 - page_rect.x0) / max(1.0, float(iw))
                scale_y = (page_rect.y1 - page_rect.y0) / max(1.0, float(ih))

                valid_items: List[Tuple[Dict[str, Any], np.ndarray]] = []
                for det in detected:
                    mx1, my1, mx2, my2 = det["bbox"]
                    crop = np_img[my1:my2, mx1:mx2]
                    if crop.size == 0 or crop.shape[0] < 20 or crop.shape[1] < 20:
                        continue
                    valid_items.append((det, crop))

                if not valid_items:
                    continue

                try:
                    molgraphs = recognize_molecule_batch([c for _, c in valid_items])
                except Exception as e_batch:
                    log.debug("Batch mol recognition failed, falling back to per-crop: %s", e_batch)
                    molgraphs = []
                    for _, c in valid_items:
                        try:
                            molgraphs.append(recognize_molecule(c))
                        except Exception as e_rec:
                            log.debug("Mol recognition fallback failed: %s", e_rec)
                            molgraphs.append(None)

                for (det, crop), molgraph in zip(valid_items, molgraphs):
                    mx1, my1, mx2, my2 = det["bbox"]
                    cxsmiles = ""
                    if molgraph is not None:
                        try:
                            cxsmiles = molgraph_to_cxsmiles(molgraph)
                        except Exception as e_rec:
                            log.debug("Mol recognition failed: %s", e_rec)

                    r_points = _extract_attachment_points(cxsmiles)
                    is_scaff = is_markush_cxsmiles(cxsmiles)

                    # Map coordinates to PDF page points
                    px0 = page_rect.x0 + mx1 * scale_x
                    py0 = page_rect.y0 + my1 * scale_y
                    px1 = page_rect.x0 + mx2 * scale_x
                    py1 = page_rect.y0 + my2 * scale_y

                    found_mols.append(
                        PDFPageMolecule(
                            page_idx=page_idx,
                            bbox=[float(px0), float(py0), float(px1), float(py1)],
                            score=float(det.get("score", 1.0)),
                            cxsmiles=cxsmiles,
                            source="embedded_image",
                            image_crop=crop,
                            is_scaffold=is_scaff,
                            attachment_points=r_points,
                        )
                    )
            except Exception as e_img:
                log.debug("Image extraction error on page %d: %s", page_idx, e_img)

        # 2. Vector Graphics Fallback: If no images found but page has vector drawings
        if not found_mols and self.enable_vector_fallback:
            drawings = page.get_drawings()
            if len(drawings) >= 15:  # Chemistry structures usually have dozens of vector lines
                found_mols.extend(self._scan_rendered_page(page, page_idx))

        return found_mols

    def _scan_rendered_page(
        self,
        page: fitz.Page,
        page_idx: int,
    ) -> List[PDFPageMolecule]:
        """Render page at moderate DPI and detect vector chemical structures."""
        mols: List[PDFPageMolecule] = []
        try:
            pix = page.get_pixmap(dpi=self.render_dpi)
            mat = np.frombuffer(pix.samples, dtype=np.uint8).reshape((pix.height, pix.width, 3))
            mat = cv2.cvtColor(mat, cv2.COLOR_RGB2BGR)

            detected = detect_molecules(mat, conf_threshold=self.conf_threshold)
            scale_x = page.rect.width / float(pix.width)
            scale_y = page.rect.height / float(pix.height)

            valid_items: List[Tuple[Dict[str, Any], np.ndarray]] = []
            for det in detected:
                mx1, my1, mx2, my2 = det["bbox"]
                crop = mat[my1:my2, mx1:mx2]
                if crop.size == 0 or crop.shape[0] < 20 or crop.shape[1] < 20:
                    continue
                valid_items.append((det, crop))

            if valid_items:
                try:
                    molgraphs = recognize_molecule_batch([c for _, c in valid_items])
                except Exception as e_batch:
                    log.debug("Batch mol recognition failed for rendered page, falling back: %s", e_batch)
                    molgraphs = []
                    for _, c in valid_items:
                        try:
                            molgraphs.append(recognize_molecule(c))
                        except Exception as e_rec:
                            log.debug("Vector render mol recognition failed: %s", e_rec)
                            molgraphs.append(None)

                for (det, crop), molgraph in zip(valid_items, molgraphs):
                    mx1, my1, mx2, my2 = det["bbox"]
                    cxsmiles = ""
                    if molgraph is not None:
                        try:
                            cxsmiles = molgraph_to_cxsmiles(molgraph)
                        except Exception as e_rec:
                            log.debug("Vector render mol recognition failed: %s", e_rec)

                    r_points = _extract_attachment_points(cxsmiles)
                    is_scaff = is_markush_cxsmiles(cxsmiles)

                    px0 = mx1 * scale_x
                    py0 = my1 * scale_y
                    px1 = mx2 * scale_x
                    py1 = my2 * scale_y

                    mols.append(
                        PDFPageMolecule(
                            page_idx=page_idx,
                            bbox=[float(px0), float(py0), float(px1), float(py1)],
                            score=float(det.get("score", 1.0)),
                            cxsmiles=cxsmiles,
                            source="page_render",
                            image_crop=crop,
                            is_scaffold=is_scaff,
                            attachment_points=r_points,
                        )
                    )
        except Exception as e_rend:
            log.debug("Page render scan failed on page %d: %s", page_idx, e_rend)

        return mols

    def scan_document(
        self,
        pdf_path: Union[str, Path],
        target_pages: Optional[List[int]] = None,
    ) -> Dict[int, List[PDFPageMolecule]]:
        """Scan entire document and return dictionary mapping page_idx -> List[PDFPageMolecule]."""
        doc = fitz.open(str(pdf_path))
        results: Dict[int, List[PDFPageMolecule]] = {}
        pages_to_scan = target_pages if target_pages is not None else list(range(len(doc)))

        for p_idx in pages_to_scan:
            if 0 <= p_idx < len(doc):
                mols = self.scan_page(doc, p_idx)
                if mols:
                    results[p_idx] = mols
                    log.info("Page %d: Found %d molecules (%d scaffolds)",
                             p_idx, len(mols), sum(1 for m in mols if m.is_scaffold))

        doc.close()
        return results
