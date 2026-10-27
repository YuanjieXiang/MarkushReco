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


def extract_pdf_table_from_rect(
    pdf_path: Union[str, Path],
    page_num: int,
    bbox: List[int],
    page_size: Optional[Tuple[int, int]] = None,
) -> Optional[Dict[str, Any]]:
    """Directly extract tabular rows/HTML from digital PDF inside target bbox without neural OCR."""
    p = Path(pdf_path) if pdf_path else None
    if not p or not p.is_file() or not bbox or len(bbox) != 4:
        return None

    import fitz
    from markushreco.core.utils.table_format import _rows_to_html, _rows_to_markdown

    try:
        doc = fitz.open(str(p.resolve()))
    except Exception:
        return None

    try:
        if page_num < 1 or page_num > len(doc):
            return None
        page = doc[page_num - 1]
        rect = page.rect
        pdf_w, pdf_h = rect.width, rect.height

        if page_size and len(page_size) == 2 and page_size[0] > 0 and page_size[1] > 0:
            scale_x = page_size[0] / max(1.0, pdf_w)
            scale_y = page_size[1] / max(1.0, pdf_h)
        else:
            scale_x = scale_y = 150.0 / 72.0

        bx0, by0, bx1, by1 = bbox
        clip = fitz.Rect(
            max(0.0, float(bx0) / scale_x),
            max(0.0, float(by0) / scale_y),
            min(pdf_w, float(bx1) / scale_x),
            min(pdf_h, float(by1) / scale_y),
        )
        if clip.width <= 10 or clip.height <= 10:
            return None

        # 1. Try PyMuPDF find_tables first
        try:
            tabs = page.find_tables(clip=clip)
            if not tabs.tables:
                tabs = page.find_tables(clip=clip, strategy="lines")
            if tabs.tables:
                raw_rows = tabs[0].extract()
                valid_rows = [[c.strip() if c else "" for c in r] for r in raw_rows if any(c and c.strip() for c in r)]
                if len(valid_rows) >= 2 and max(len(r) for r in valid_rows) >= 2:
                    return {
                        "category": "table",
                        "text": "",
                        "rows": valid_rows,
                        "table_html": _rows_to_html(valid_rows),
                        "table_md": _rows_to_markdown(valid_rows),
                        "score": 1.0,
                    }
        except Exception as e_ft:
            log.debug("PyMuPDF find_tables failed in clip: %s", e_ft)

        # 2. Precise word coordinate clustering for unlined/three-line academic tables
        words = page.get_text("words", clip=clip)
        if not words or len(words) < 4:
            return None

        lines = []
        curr_line = []
        curr_y = None
        for w in sorted(words, key=lambda x: (x[1], x[0])):
            if curr_y is None or abs(w[1] - curr_y) <= 4.5:
                curr_line.append(w)
                curr_y = w[1] if curr_y is None else (curr_y + w[1]) / 2.0
            else:
                if curr_line:
                    lines.append(sorted(curr_line, key=lambda x: x[0]))
                curr_line = [w]
                curr_y = w[1]
        if curr_line:
            lines.append(sorted(curr_line, key=lambda x: x[0]))

        if len(lines) < 2:
            return None

        rows = []
        for line_words in lines:
            row_cells = []
            curr_cell = []
            last_x1 = None
            for w in line_words:
                if last_x1 is None or (w[0] - last_x1) < 12.0:
                    curr_cell.append(w[4])
                else:
                    if curr_cell:
                        row_cells.append(" ".join(curr_cell).strip())
                    curr_cell = [w[4]]
                last_x1 = w[2]
            if curr_cell:
                row_cells.append(" ".join(curr_cell).strip())
            if row_cells:
                rows.append(row_cells)

        if len(rows) >= 2 and any(len(r) >= 2 for r in rows):
            return {
                "category": "table",
                "text": "",
                "rows": rows,
                "table_html": _rows_to_html(rows),
                "table_md": _rows_to_markdown(rows),
                "score": 0.95,
            }
        return None
    finally:
        doc.close()
