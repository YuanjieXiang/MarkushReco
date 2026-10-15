# -*- coding: utf-8 -*-
"""PDF Table Extraction and Structuring Module.

Extracts tables and captions from PDF pages using MinerU 4.0 layout parsing
and PDF native text heuristics, detecting cell-embedded molecule structures.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple, Union

import cv2
import fitz
import numpy as np

from markushreco.api.ocr import _parse_html_table, correct_table
from markushreco.core.utils.table_format import rows_to_markdown, _rows_to_markdown
from markushreco.pipeline.pdf.schemas import PDFPageMolecule, PDFPageTable
from markushreco.vision.models import model_loader

log = logging.getLogger(__name__)

_TABLE_CAPTION_REGEX = re.compile(r'^\s*(?:Table|TABLE)\s+([0-9IVXivx]+[a-zA-Z]?)\b\.?\s*(.*)', re.DOTALL)


def _find_table_captions(page: fitz.Page) -> List[Dict[str, Any]]:
    """Scan page text blocks for table titles and captions."""
    captions = []
    blocks = page.get_text("blocks")
    for b in blocks:
        x0, y0, x1, y1, text, bno, btype = b
        cleaned = text.strip()
        m = _TABLE_CAPTION_REGEX.match(cleaned)
        if m:
            first_line = cleaned.splitlines()[0]
            captions.append({
                "block_no": bno,
                "bbox": [float(x0), float(y0), float(x1), float(y1)],
                "caption": first_line,
                "full_text": cleaned,
                "table_num": m.group(1),
            })
    return captions




class PDFTableExtractor:
    """Extracts and structures tables from target PDF pages."""

    def __init__(self, render_dpi: int = 200) -> None:
        self.render_dpi = render_dpi

    def extract_tables(
        self,
        page: fitz.Page,
        page_idx: int,
        molecules_on_page: Optional[List[PDFPageMolecule]] = None,
    ) -> List[PDFPageTable]:
        """Extract structured tables on a given PDF page."""
        captions = _find_table_captions(page)
        tables: List[PDFPageTable] = []

        # 1. Primary: Use MinerU DocParsing on rendered page
        try:
            pix = page.get_pixmap(dpi=self.render_dpi)
            mat = np.frombuffer(pix.samples, dtype=np.uint8).reshape((pix.height, pix.width, 3))
            mat = cv2.cvtColor(mat, cv2.COLOR_RGB2BGR)

            doc_parser = model_loader.get_doc_parsing()
            pred_res = doc_parser.predict([mat])
            blocks = pred_res[0].get("parsing_res_list", []) if pred_res else []

            scale_x = page.rect.width / float(pix.width)
            scale_y = page.rect.height / float(pix.height)

            for b in blocks:
                lbl = str(b.get("label", "")).lower()
                if lbl == "table":
                    tbl_bbox = b.get("bbox", [0, 0, mat.shape[1], mat.shape[0]])
                    px0 = float(tbl_bbox[0]) * scale_x
                    py0 = float(tbl_bbox[1]) * scale_y
                    px1 = float(tbl_bbox[2]) * scale_x
                    py1 = float(tbl_bbox[3]) * scale_y
                    page_tbox = [px0, py0, px1, py1]

                    # Parse HTML table rows
                    tbl_html = b.get("html", "")
                    raw_rows = _parse_html_table(tbl_html) if tbl_html else []
                    cleaned_rows = correct_table(raw_rows) if raw_rows else []

                    # Find matching caption closest above this table
                    matched_cap = ""
                    for cap in captions:
                        c_box = cap["bbox"]
                        # Caption should be above or near table top
                        if c_box[1] <= py0 + 30 and abs(c_box[0] - px0) < 200:
                            matched_cap = cap["caption"]
                            break
                    if not matched_cap and captions:
                        matched_cap = captions[0]["caption"]

                    headers = cleaned_rows[0] if cleaned_rows else []
                    md_text = _rows_to_markdown(cleaned_rows)

                    # 2. Check for cell-embedded molecules inside table
                    cell_mols: Dict[str, PDFPageMolecule] = {}
                    if molecules_on_page:
                        for mol in molecules_on_page:
                            mx0, my0, mx1, my1 = mol.bbox
                            mcx = (mx0 + mx1) / 2.0
                            mcy = (my0 + my1) / 2.0
                            # If molecule center is inside table bbox
                            if px0 <= mcx <= px1 and py0 <= mcy <= py1:
                                # Estimate row index by vertical ratio
                                n_rows = max(1, len(cleaned_rows))
                                row_h = (py1 - py0) / float(n_rows)
                                est_r = int((mcy - py0) / max(1.0, row_h))
                                cell_key = f"r{est_r}_c1"
                                cell_mols[cell_key] = mol
                                mol.cell_pos = (est_r, 1)

                    tables.append(
                        PDFPageTable(
                            page_idx=page_idx,
                            bbox=page_tbox,
                            caption=matched_cap,
                            headers=headers,
                            rows=cleaned_rows,
                            markdown=md_text,
                            score=float(b.get("score", 0.95)),
                            cell_molecules=cell_mols,
                        )
                    )
        except Exception as e_parse:
            log.warning("Table extraction via DocParsing failed on page %d: %s", page_idx, e_parse)

        # 3. Fallback: If DocParsing found 0 tables but caption exists
        if not tables and captions:
            for cap in captions:
                c_box = cap["bbox"]
                # Approximate table area directly below caption
                t_box = [c_box[0], c_box[3], page.rect.width - c_box[0], min(page.rect.height - 40, c_box[3] + 350)]
                tables.append(
                    PDFPageTable(
                        page_idx=page_idx,
                        bbox=t_box,
                        caption=cap["caption"],
                        headers=[],
                        rows=[],
                        markdown="",
                        score=0.70,
                    )
                )

        return tables
