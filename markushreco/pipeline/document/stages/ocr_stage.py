# -*- coding: utf-8 -*-
"""Stage 3: Document/Table OCR Recognition & Chemical Text Entity Classification.

Extracts text blocks and table structures from the document image, applies Task 3
ChemOcrCorrector to repair OCR errors, and runs TextEntityClassifier to identify
compound labels (identifiers).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from markushreco.vision.document.labels import TABLE_LABELS, TEXT_LABELS
from markushreco.vision.document.ocr_corrector import ChemOcrCorrector
from markushreco.vision.document.reading_order import sort_text_blocks
from markushreco.vision.document.recognizer import DocumentRecognizer
from markushreco.vision.document.schema import DocContent, StructuredTable, TextBlock
from markushreco.vision.document.table_struct import normalize_paddle_table, _parse_html_table
from markushreco.pipeline.document.context import DocumentPipelineContext
from markushreco.pipeline.document.stages.base import BasePipelineStage
from markushreco.pipeline.document.text_classifier import TextEntityClassifier

log = logging.getLogger(__name__)


class OcrStage(BasePipelineStage):
    """Stage 3: OCR parsing, text entity classification, and chemical correction."""

    name = "ocr"

    def __init__(
        self,
        recognizer: Optional[DocumentRecognizer] = None,
        corrector: Optional[ChemOcrCorrector] = None,
        classifier: Optional[TextEntityClassifier] = None,
    ) -> None:
        self.recognizer = recognizer
        self.corrector = corrector or ChemOcrCorrector()
        self.classifier = classifier or TextEntityClassifier()

    def should_run(self, ctx: DocumentPipelineContext) -> bool:
        return ctx.doc_image is not None or ctx.image is not None or bool(ctx.text_boxes)

    def run(self, ctx: DocumentPipelineContext) -> None:
        log.info("[OcrStage] Starting document OCR and text entity classification stage...")

        image_to_ocr = ctx.doc_image if ctx.doc_image is not None else ctx.image
        h_img, w_img = image_to_ocr.shape[:2] if image_to_ocr is not None else (1000, 1000)

        # 1. Harvest candidate text boxes (from PreprocessStage or OCR recognizer)
        raw_text_boxes: List[Dict[str, Any]] = list(ctx.text_boxes)
        tables: List[StructuredTable] = []

        layout_already_parsed = bool(ctx.meta.get("layout_parsed", False)) or bool(ctx.placeholders) or bool(ctx.mol_results)
        if not layout_already_parsed and not raw_text_boxes and self.recognizer is None and image_to_ocr is not None:
            try:
                from markushreco.vision.document.recognizer import MinerUDocumentRecognizer
                from markushreco.vision.models import model_loader
                self.recognizer = MinerUDocumentRecognizer(model_loader)
            except Exception as e:
                log.debug("[OcrStage] Could not load fallback DocumentRecognizer: %s", e)

        if not layout_already_parsed and not raw_text_boxes and self.recognizer is not None and image_to_ocr is not None:
            try:
                raw_regions = self.recognizer.parse_document(image_to_ocr)
                ctx.raw_ocr_regions = raw_regions
                for region in raw_regions:
                    label = str(region.get("label", "")).lower()
                    bbox = region.get("bbox", [0, 0, 0, 0])
                    content = region.get("content", "")
                    if label in TEXT_LABELS and content:
                        raw_text_boxes.append({
                            "bbox": bbox,
                            "text": content,
                            "content": content,
                            "score": float(region.get("score", 0.9)),
                        })
                    elif label in TABLE_LABELS:
                        parsed_tbl = normalize_paddle_table(region)
                        if parsed_tbl is not None:
                            cleaned_rows = self.corrector.correct_table(parsed_tbl.rows)
                            tables.append(StructuredTable(
                                bbox=parsed_tbl.bbox,
                                rows=cleaned_rows,
                                header_row_idx=parsed_tbl.header_row_idx,
                            ))
            except Exception as e:
                log.warning("[OcrStage] OCR parsing error: %s", e)
                ctx.errors[self.name] = str(e)

        # Fine-grained OCR scan for inline text/labels inside chemical figures
        # Only run full-page text detection if NO molecules exist (neither placeholders nor mol_results) and NO tables exist
        has_molecules = bool(ctx.placeholders) or bool(ctx.mol_results)
        if not raw_text_boxes and not tables and not ctx.tables and not has_molecules and image_to_ocr is not None:
            try:
                from markushreco.vision.models import model_loader
                text_det = model_loader.get_text_det()
                det_res = text_det.predict([image_to_ocr])
                boxes = det_res[0] if det_res else []
                if boxes:
                    mol_boxes = [m.get("bbox") for m in ctx.mol_results if m.get("bbox")]
                    if not mol_boxes and ctx.placeholders:
                        mol_boxes = [p.get("bbox") for p in ctx.placeholders if p.get("bbox")]
                    valid_boxes = []
                    valid_crops = []
                    for b in boxes:
                        bx = [int(v) for v in b.get("bbox", [0, 0, 0, 0])]
                        if bx[2] <= bx[0] or bx[3] <= bx[1]:
                            continue
                        # Skip text completely inside molecule core bounding boxes
                        inside_mol = False
                        for mb in mol_boxes:
                            from markushreco.pipeline.document.stages.preprocess_stage import _compute_box_iou
                            if _compute_box_iou(bx, mb) > 0.3:
                                inside_mol = True
                                break
                        if not inside_mol:
                            valid_boxes.append(bx)
                            valid_crops.append(image_to_ocr[bx[1]:bx[3], bx[0]:bx[2]])

                    if valid_crops:
                        text_rec = model_loader.get_text_rec()
                        rec_results = text_rec.predict(valid_crops)
                        for bx, r in zip(valid_boxes, rec_results):
                            content = ""
                            if isinstance(r, dict):
                                content = r.get("parsing_res_list", [{}])[0].get("content", "").strip()
                            else:
                                content = str(r).strip()
                            if content:
                                raw_text_boxes.append({
                                    "bbox": bx,
                                    "text": content,
                                    "content": content,
                                    "score": 0.9,
                                    "source": "finegrained_ocr",
                                })
            except Exception as e_fine:
                log.debug("[OcrStage] Fine-grained text scan bypassed: %s", e_fine)

        # 2. Correct OCR text and build TextBlock instances
        cleaned_blocks: List[TextBlock] = []
        for tb in raw_text_boxes:
            raw_text = str(tb.get("text", tb.get("content", ""))).strip()
            if not raw_text:
                continue
            cleaned = self.corrector.correct_text(raw_text)
            tb["text"] = cleaned
            tb["content"] = cleaned

            raw_box = tb.get("bbox", [0, 0, 10, 10])
            cleaned_blocks.append(TextBlock(
                text=cleaned,
                bbox=[int(v) for v in raw_box],
                label="text",
                confidence=float(tb.get("score", 0.9)),
            ))

        # 3. Sort text blocks by 2D reading order
        if cleaned_blocks:
            rows = sort_text_blocks(cleaned_blocks)
            ordered_blocks: List[TextBlock] = []
            for row in rows:
                for _, block in row:
                    ordered_blocks.append(block)
            cleaned_blocks = ordered_blocks

        # 4. Run Text Entity Classification (Identifier vs Reaction Text / Conditions)
        mol_boxes = [m.get("bbox") for m in ctx.mol_results if m.get("bbox")]
        if not mol_boxes and ctx.placeholders:
            mol_boxes = [p.get("bbox") for p in ctx.placeholders if p.get("bbox")]

        classified_boxes = self.classifier.classify_boxes(
            text_boxes=raw_text_boxes,
            img_shape=(h_img, w_img),
            mol_boxes=mol_boxes,
        )
        ctx.text_boxes = classified_boxes

        # 5. Integrate tables detected by Stage 1 if tables list is empty
        if ctx.tables and not tables:
            for t_region in ctx.tables:
                raw_cells = getattr(t_region, "cells", None)
                tbl_html = getattr(t_region, "html", "")
                if raw_cells:
                    cleaned_rows = self.corrector.correct_table(raw_cells)
                    tables.append(StructuredTable(
                        bbox=list(t_region.bbox),
                        rows=cleaned_rows,
                        header_row_idx=0,
                        html=tbl_html,
                    ))
                elif tbl_html:
                    parsed_rows = _parse_html_table(tbl_html)
                    cleaned_rows = self.corrector.correct_table(parsed_rows) if parsed_rows else []
                    tables.append(StructuredTable(
                        bbox=list(t_region.bbox),
                        rows=cleaned_rows,
                        header_row_idx=0,
                        html=tbl_html,
                    ))
                elif getattr(t_region, "content", ""):
                    from markushreco.vision.document.table_struct import normalize_table
                    parsed_tbl = normalize_table({"bbox": t_region.bbox, "content": t_region.content})
                    if parsed_tbl is not None:
                        cleaned_rows = self.corrector.correct_table(parsed_tbl.rows)
                        tables.append(StructuredTable(
                            bbox=parsed_tbl.bbox,
                            rows=cleaned_rows,
                            header_row_idx=parsed_tbl.header_row_idx,
                            html=tbl_html,
                        ))

        # 6. Populate context
        doc_content = DocContent(
            text_blocks=cleaned_blocks,
            tables=tables,
            molecules=[],
        )
        ctx.doc_content = doc_content
        ctx.corrected_tables = tables
        ctx.cleaned_text = doc_content.all_text()

        num_identifiers = sum(1 for b in classified_boxes if b.get("is_identifier"))
        log.info(
            "[OcrStage] Completed: %d text block(s) (%d identifier labels), %d table(s)",
            len(classified_boxes),
            num_identifiers,
            len(tables),
        )
