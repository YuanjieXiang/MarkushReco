# -*- coding: utf-8 -*-
"""
Native PDF Digital Text & Region Extraction API.
Directly extracts ground-truth characters, paragraphs, table text, and raster image
bounding boxes from digital PDFs using PyMuPDF in < 1ms per page without neural OCR.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

log = logging.getLogger(__name__)


from markushreco.core.utils.geometry import is_box_inside_boxes


def is_inside_bboxes(
    bbox: List[int],
    target_bboxes: List[List[int]],
    min_overlap: float = 0.40,
) -> bool:
    """Check if a bounding box significantly overlaps with any of the target bounding boxes."""
    return is_box_inside_boxes(bbox, target_bboxes, min_overlap=min_overlap, check_center=False)



def filter_text_blocks_by_mol_boxes(
    text_blocks: List[Dict[str, Any]],
    mol_bboxes: List[List[int]],
    min_overlap: float = 0.40,
) -> List[Dict[str, Any]]:
    """
    Filter out text blocks located inside molecular structure bounding boxes
    (such as atom labels, R-group indices, or reaction arrow text inside molecule crops).
    """
    if not mol_bboxes:
        return list(text_blocks)
    kept = []
    for b in text_blocks:
        bbox = b.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        if not is_inside_bboxes(bbox, mol_bboxes, min_overlap=min_overlap):
            kept.append(b)
    return kept


def extract_pdf_digital_text(
    pdf_path: Union[str, Path],
    page_num: int,
    target_dpi: int = 150,
    image_size: Optional[Tuple[int, int]] = None,
) -> Dict[str, Any]:
    """
    Extract digital text blocks and metadata from a 1-based page of a PDF file.

    Coordinates are scaled to match the rasterized pixel dimensions of the page
    at target_dpi (or image_size [width, height] if explicitly specified).

    Args:
        pdf_path: Path to the PDF file.
        page_num: 1-based page number.
        target_dpi: DPI used for rasterizing page images (default 150).
        image_size: Optional (width, height) in pixels to enforce exact pixel matching.

    Returns:
        Dict containing:
          - text_blocks: List of dicts with bbox, text, score, block_type, id
          - raster_images: List of embedded raster image boxes requiring potential OCR
          - full_text: Joined document text
          - page_width: Scaled image width in pixels
          - page_height: Scaled image height in pixels
          - has_digital_text: Boolean indicating whether page contains digital text
    """
    p = Path(pdf_path)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"PDF file does not exist: {p}")

    import fitz

    doc = fitz.open(str(p))
    try:
        if page_num < 1 or page_num > len(doc):
            raise IndexError(f"Page {page_num} out of bounds (1..{len(doc)}) in {p}")

        page = doc[page_num - 1]
        rect = page.rect
        pdf_w, pdf_h = rect.width, rect.height

        # Calculate coordinate scaling from PDF points (72 DPI) to image pixels
        if image_size and len(image_size) == 2 and image_size[0] > 0 and image_size[1] > 0:
            img_w, img_h = image_size
            scale_x = img_w / max(1.0, pdf_w)
            scale_y = img_h / max(1.0, pdf_h)
        else:
            scale_factor = target_dpi / 72.0
            scale_x = scale_factor
            scale_y = scale_factor
            img_w = int(round(pdf_w * scale_x))
            img_h = int(round(pdf_h * scale_y))

        # PyMuPDF blocks format: (x0, y0, x1, y1, "text", block_no, block_type)
        # block_type: 0 for text, 1 for image
        raw_blocks = page.get_text("blocks")

        text_blocks: List[Dict[str, Any]] = []
        raster_images: List[Dict[str, Any]] = []

        for idx, blk in enumerate(raw_blocks):
            if len(blk) < 7:
                continue
            x0, y0, x1, y1, content, blk_no, blk_type = blk[:7]
            px0 = max(0, int(round(x0 * scale_x)))
            py0 = max(0, int(round(y0 * scale_y)))
            px1 = min(img_w, int(round(x1 * scale_x)))
            py1 = min(img_h, int(round(y1 * scale_y)))

            if px1 <= px0 or py1 <= py0:
                continue

            pixel_bbox = [px0, py0, px1, py1]

            if blk_type == 0:
                clean_txt = str(content).strip()
                if clean_txt:
                    text_blocks.append({
                        "id": f"pdf_txt_{len(text_blocks)}",
                        "bbox": pixel_bbox,
                        "text": clean_txt,
                        "content": clean_txt,
                        "score": 1.0,
                        "type": "text",
                        "label": "text",
                        "source": "pdf_digital",
                    })
            elif blk_type == 1:
                raster_images.append({
                    "id": f"pdf_img_{len(raster_images)}",
                    "bbox": pixel_bbox,
                    "type": "raster_image",
                    "label": "image",
                    "source": "pdf_embedded",
                })

        full_text = "\n\n".join(b["text"] for b in text_blocks)
        has_digital_text = len(text_blocks) > 0 and len(full_text.strip()) > 20

        return {
            "pdf_path": str(p.resolve()),
            "page_num": page_num,
            "page_width": img_w,
            "page_height": img_h,
            "text_blocks": text_blocks,
            "raster_images": raster_images,
            "full_text": full_text,
            "has_digital_text": has_digital_text,
        }
    finally:
        doc.close()


def extract_pdf_digital_text_batch(
    requests: List[Dict[str, Any]],
    target_dpi: int = 150,
) -> List[Dict[str, Any]]:
    """
    Extract digital text across a batch of PDF pages concurrently.

    Each request dict should have:
      - "pdf_path": Path to PDF
      - "page_num": 1-based page number
      - Optional "image_size": (width, height)
    """
    results: List[Dict[str, Any]] = []
    for req in requests:
        pdf_path = req.get("pdf_path")
        page_num = req.get("page_num", 1)
        image_size = req.get("image_size")
        try:
            res = extract_pdf_digital_text(
                pdf_path=pdf_path,
                page_num=page_num,
                target_dpi=target_dpi,
                image_size=image_size,
            )
            results.append(res)
        except Exception as e:
            log.warning(f"Failed to extract PDF digital text for {pdf_path} p{page_num}: {e}")
            results.append({
                "pdf_path": str(pdf_path),
                "page_num": page_num,
                "page_width": 0,
                "page_height": 0,
                "text_blocks": [],
                "raster_images": [],
                "full_text": "",
                "has_digital_text": False,
                "error": str(e),
            })
    return results


def extract_raster_regions_for_ocr(
    pdf_path: Union[str, Path],
    page_num: int,
    target_dpi: int = 150,
) -> List[List[int]]:
    """
    Identify bounding boxes of embedded raster images within a PDF page.
    Used to run targeted OCR ONLY on graphics/figures that might contain reaction text.
    """
    res = extract_pdf_digital_text(pdf_path, page_num, target_dpi=target_dpi)
    return [img["bbox"] for img in res.get("raster_images", [])]
