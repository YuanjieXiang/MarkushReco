"""
Document Layout Analysis & OCR Adapter
Orchestrates layout-guided target pruning, batched text/table OCR,
and localized block/table re-OCR with GPU memory hygiene.
"""

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
import cv2
import numpy as np

from markushreco.api import cleanup_memory, correct_chemical_text, detect_layout_boxes
from markushreco.vision.document.ocr_corrector import ChemOcrCorrector
from markushreco.vision.document.labels import TABLE_LABELS, TEXT_LABELS
from markushreco.vision.document.reading_order import merge_row_texts, sort_text_blocks
from markushreco.vision.document.recognizer import create_document_recognizer
from markushreco.vision.document.schema import TextBlock
from markushreco.vision.models import model_loader
from .common import _DOC_INFERENCE_LOCK
from .doc_pipeline import DocPipelineUnavailable, DocStageError, resolve_doc_pipeline
from .doc_pruning import extract_pruned_doc_regions, recognize_crops_batch
from .doc_scope_binding import apply_doc_bindings, scope_graph_enabled
from .doc_table import apply_table_molecule_exclusion, build_table_region, re_ocr_table
from .doc_utils import (
    classify_single_text_region, dedup_text_regions, extract_mol_regions,
    is_box_duplicate, is_ignorable_bbox, is_inside_mol_bboxes, is_table_mostly_molecules, load_image, resolve_input_mols,
)

log = logging.getLogger(__name__)

ALL_TEXT_LABELS = TEXT_LABELS | {
    "doc_title", "title", "header", "footer", "formula",
    "display_formula", "formula_number", "caption", "reference"
}
_is_ignorable_bbox = is_ignorable_bbox
_is_inside_mol_bboxes = is_inside_mol_bboxes
_is_table_mostly_molecules = is_table_mostly_molecules
_resolve_input_mols = resolve_input_mols
_extract_mol_regions = extract_mol_regions
_load_image = load_image


class DocAdapter:
    """版面引导剪枝与批量文本/表格 OCR 结合适配器

    Model handles are resolved through ``model_loader`` on every call. Caching them on
    this adapter kept *released* instances alive after a VRAM eviction (``is_ready`` is
    False and ``DocParsing.engine`` is None), so every later ``predict`` raised and the
    caller swallowed it as "no text". The loader memoises loaded models, so a fresh
    lookup is a dict hit in the common case.
    """

    def _get_recognizer(self):
        return create_document_recognizer(model_loader)

    def _get_text_det(self):
        return getattr(model_loader, "get_text_det", lambda: None)()

    def _get_text_rec(self):
        return getattr(model_loader, "get_text_rec", lambda: None)()

    def _get_table_rec(self):
        return getattr(model_loader, "get_table_rec", lambda: None)()

    def _recognize_crop_text(self, crop: np.ndarray) -> str:
        res = recognize_crops_batch([crop], self._get_text_rec)
        return res[0] if res else ""

    def _extract_figure_texts(self, img: np.ndarray, mol_bboxes: List[List[int]], w: int, h: int) -> List[Dict[str, Any]]:
        regions = extract_pruned_doc_regions(
            doc_image_path="", img=img, w=w, h=h, mol_bboxes=mol_bboxes,
            pdf_path=None, page_index=None, text_det_getter=self._get_text_det,
            text_rec_getter=self._get_text_rec, corrector=ChemOcrCorrector(),
            pipeline=resolve_doc_pipeline(),
        )
        return [r for r in regions if r.get("category") == "text"]

    def run(
        self, doc_image_path: str, mol_data: Optional[Dict[str, Any]] = None,
        sep_data: Optional[Dict[str, Any]] = None, pdf_path: Optional[str] = None, page_index: Optional[int] = None,
    ) -> Dict[str, Any]:
        """运行版面引导剪枝与批量文本/表格识别 (Stage 3)"""
        img, w, h = _load_image(doc_image_path)
        pipeline = resolve_doc_pipeline()
        try:
            mols = _resolve_input_mols(mol_data, sep_data)
            mol_regions, mol_bboxes = _extract_mol_regions(mols, w, h, 0)
            regions = extract_pruned_doc_regions(
                doc_image_path=doc_image_path, img=img, w=w, h=h, mol_bboxes=mol_bboxes,
                pdf_path=pdf_path, page_index=page_index, text_det_getter=self._get_text_det,
                text_rec_getter=self._get_text_rec, corrector=ChemOcrCorrector(), pipeline=pipeline,
                molecules=mols,
            )
            for idx, mr in enumerate(mol_regions, start=len(regions)):
                mr["id"] = idx
                regions.append(mr)
            for r in regions:
                if r.get("category") == "table":
                    apply_table_molecule_exclusion(r, mols)
            if mols:
                # Legacy pass types the text (and dedups table/scaffold pairs); the scope
                # graph owns every geometric link, so a label can never attach to a
                # molecule in another layout region.
                apply_doc_bindings(regions, mols, w, h)
            full_text = "\n".join([r.get("text", "") for r in regions if r.get("text")])
            return {
                "image_path": doc_image_path, "image_size": [w, h], "regions": regions, "full_text": full_text,
                "is_confirmed": False, "doc_pipeline": pipeline,
                "link_mode": "scope" if scope_graph_enabled() else "legacy",
            }
        except (DocPipelineUnavailable, DocStageError):
            raise
        except Exception as e:
            log.exception("Doc stage failed for %s (pipeline=%s)", doc_image_path, pipeline)
            raise DocStageError(f"document stage failed (pipeline={pipeline}): {e}") from e

    def run_layout(
        self, doc_image_path: str, mol_data: Optional[Dict[str, Any]] = None, sep_data: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """阶段 3a: 快速版面分析与分块检测（遵循表格+图片分子全覆盖门控）"""
        img, w, h = _load_image(doc_image_path)
        pipeline = resolve_doc_pipeline()
        try:
            mols = _resolve_input_mols(mol_data, sep_data)
            mol_regions, mol_bboxes = _extract_mol_regions(mols, w, h, 0)
            regions = extract_pruned_doc_regions(
                doc_image_path=doc_image_path, img=img, w=w, h=h, mol_bboxes=mol_bboxes,
                pdf_path=None, page_index=None, text_det_getter=self._get_text_det,
                text_rec_getter=self._get_text_rec, corrector=ChemOcrCorrector(), pipeline=pipeline,
                molecules=mols,
            )
            for idx, mr in enumerate(mol_regions, start=len(regions)):
                mr["id"] = idx
                regions.append(mr)
            return {"image_path": doc_image_path, "image_size": [w, h], "regions": regions, "is_confirmed": False, "doc_pipeline": pipeline}
        except (DocPipelineUnavailable, DocStageError):
            raise
        except Exception as e:
            log.exception("Doc layout stage failed for %s (pipeline=%s)", doc_image_path, pipeline)
            raise DocStageError(f"document layout stage failed (pipeline={pipeline}): {e}") from e

    def run_ocr(
        self, doc_image_path: str, layout_regions: List[Dict[str, Any]], mol_data: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """阶段 3b: 对校对确认后的各个版面选区执行文本/表格结构 OCR 识别并支持脚手架关联"""
        img, w, h = _load_image(doc_image_path)
        regions = []
        for reg in layout_regions:
            cat = reg.get("category", "text")
            if cat in ("molecule", "mol"):
                regions.append(dict(reg))
                continue
            res = self.re_ocr_region(img, reg.get("bbox", [0, 0, 0, 0]), cat)
            new_reg = dict(reg)
            new_reg.update({"text": res.get("text", ""), "table_html": res.get("table_html", ""), "table_md": res.get("table_md", "")})
            regions.append(new_reg)
        mols_list = mol_data.get("molecules", []) if mol_data else []
        for r in regions:
            if r.get("category") == "table":
                apply_table_molecule_exclusion(r, mols_list)
        if mols_list:
            apply_doc_bindings(regions, mols_list, w, h)
        full_text = "\n".join([r.get("text", "") for r in regions if r.get("text")])
        return {"image_path": doc_image_path, "image_size": [w, h], "regions": regions, "full_text": full_text, "is_confirmed": False}

    def _re_ocr_table(
        self, crop: np.ndarray, crop_w: int, crop_h: int,
        bbox: Optional[List[int]] = None, page_size: Optional[tuple] = None,
        pdf_path: Optional[str] = None, page_index: Optional[int] = None, use_vlm: bool = False,
    ) -> Optional[Dict[str, Any]]:
        return re_ocr_table(
            crop, crop_w, crop_h, self._get_table_rec, self._get_recognizer,
            self._get_text_det, self._recognize_crop_text,
            bbox=bbox, page_size=page_size, pdf_path=pdf_path, page_index=page_index, use_vlm=use_vlm,
        )

    def _re_ocr_text(self, crop: np.ndarray, crop_w: int, crop_h: int, use_vlm: bool = False) -> Dict[str, Any]:
        blocks: List[TextBlock] = []
        vlm_error_msg = None
        if use_vlm:
            try:
                doc_rec = self._get_recognizer()
                if doc_rec is not None:
                    padded = cv2.copyMakeBorder(crop, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=(255, 255, 255))
                    with _DOC_INFERENCE_LOCK:
                        vlm_items = doc_rec.parse_document(padded, tier="standard") or []
                    for it in vlm_items:
                        cnt = str(it.get("content", it.get("text", "")) or "").strip()
                        bx = it.get("bbox", [0, 0, crop_w, crop_h])
                        if cnt:
                            blocks.append(TextBlock(text=cnt, bbox=bx if len(bx) == 4 else [0, 0, crop_w, crop_h]))
                    if blocks:
                        full_text = "\n".join(merge_row_texts(sort_text_blocks(blocks, y_threshold=10.0))).strip()
                        return {"category": "text", "text": correct_chemical_text(full_text) if full_text else "", "table_html": "", "table_md": "", "score": 1.0, "vlm_used": True}
            except Exception as e_vlm:
                vlm_error_msg = str(e_vlm)
                log.warning(f"_re_ocr_text VLM attempt failed, falling back to basic: {e_vlm}")
        line_bboxes, line_crops = [], []
        pad = 4
        try:
            td = self._get_text_det()
            if td is not None:
                padded = cv2.copyMakeBorder(crop, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(255, 255, 255))
                with _DOC_INFERENCE_LOCK:
                    det_items = td.predict([padded])[0] or []
                for item in det_items:
                    bx = item.get("bbox") if isinstance(item, dict) else None
                    if bx and len(bx) == 4:
                        x1, y1 = max(0, int(round(float(bx[0]))) - pad), max(0, int(round(float(bx[1]))) - pad)
                        x2, y2 = min(crop_w, int(round(float(bx[2]))) - pad), min(crop_h, int(round(float(bx[3]))) - pad)
                        if x2 - x1 >= 3 and y2 - y1 >= 3 and crop[y1:y2, x1:x2].size > 0:
                            line_bboxes.append([x1, y1, x2, y2])
                            line_crops.append(crop[y1:y2, x1:x2])
        except Exception as e:
            log.warning(f"_re_ocr_text text det error: {e}")

        if len(line_crops) <= 1 and crop_h >= 34:
            try:
                gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
                row_ink = (gray < 215).astype(np.int32).sum(axis=1)
                thresh, in_band, start_y, bands = max(1, int(crop_w * 0.01)), False, 0, []
                for y_i, val in enumerate(row_ink):
                    if val >= thresh and not in_band:
                        in_band, start_y = True, y_i
                    elif val < thresh and in_band:
                        if y_i - start_y >= 6:
                            bands.append((max(0, start_y - 2), min(crop_h, y_i + 2)))
                        in_band = False
                if in_band and crop_h - start_y >= 6:
                    bands.append((max(0, start_y - 2), crop_h))
                if len(bands) >= 2:
                    line_bboxes = [[0, by1, crop_w, by2] for by1, by2 in bands if crop[by1:by2, 0:crop_w].size > 0]
                    line_crops = [crop[by1:by2, 0:crop_w] for by1, by2 in bands if crop[by1:by2, 0:crop_w].size > 0]
            except Exception as e_proj:
                log.debug(f"_re_ocr_text projection split fallback error: {e_proj}")

        for bx, txt in zip(line_bboxes, recognize_crops_batch(line_crops, self._get_text_rec)):
            if txt and txt.strip():
                blocks.append(TextBlock(text=txt.strip(), bbox=bx))
        if not blocks:
            txt = self._recognize_crop_text(crop)
            if txt:
                blocks.append(TextBlock(text=txt, bbox=[0, 0, crop_w, crop_h]))
        full_text = "\n".join(merge_row_texts(sort_text_blocks(blocks, y_threshold=10.0))).strip() if blocks else ""
        res = {"category": "text", "text": correct_chemical_text(full_text) if full_text else "", "table_html": "", "table_md": "", "score": 1.0}
        if use_vlm:
            res.update({"vlm_failed": True, "vlm_warning": "未检测到 MinerU VLM 模型权重或运行环境，已降级为标准轻量 OCR 引擎。", "vlm_error_details": vlm_error_msg or "VLM returned no text or standard tier unconfigured"})
        return res

    def re_ocr_region(self, doc_image: Union[str, np.ndarray], bbox: List[int], category: str = "text",
                      pdf_path: Optional[str] = None, page_index: Optional[int] = None,
                      mols: Optional[List[Dict[str, Any]]] = None, use_vlm: bool = False) -> Dict[str, Any]:
        """对用户拉框或微调的指定选区执行高精度即时单块重识别 (Re-OCR)，支持 basic 与按需 VLM"""
        if category in ("molecule", "mol"):
            return {"category": "molecule", "text": "", "table_html": "", "table_md": "", "score": 1.0}
        empty_res = {"category": category, "text": "", "table_html": "", "table_md": "", "score": 0.0}
        try:
            img = cv2.imread(str(doc_image)) if isinstance(doc_image, (str, Path)) and os.path.exists(str(doc_image)) else (doc_image if isinstance(doc_image, np.ndarray) else None)
            if img is None or img.size == 0 or not bbox or len(bbox) != 4:
                return empty_res
            h, w = img.shape[:2]
            x1, x2 = sorted([int(round(float(bbox[0]))), int(round(float(bbox[2])))])
            y1, y2 = sorted([int(round(float(bbox[1]))), int(round(float(bbox[3])))])
            x1, y1, x2, y2 = max(0, min(w, x1)), max(0, min(h, y1)), max(0, min(w, x2)), max(0, min(h, y2))
            crop_w, crop_h = x2 - x1, y2 - y1
            crop = img[y1:y2, x1:x2] if (crop_w >= 4 and crop_h >= 4) else None
            if crop is None or crop.size == 0 or float(np.std(crop)) < 1.5:
                return empty_res
            abs_bbox = [x1, y1, x2, y2]
            if category == "table":
                tbl_res = self._re_ocr_table(crop, crop_w, crop_h, bbox=abs_bbox, page_size=(w, h), pdf_path=pdf_path, page_index=page_index, use_vlm=use_vlm)
                if tbl_res is not None:
                    tbl_res["bbox"] = abs_bbox
                    if mols: apply_table_molecule_exclusion(tbl_res, mols)
                return tbl_res or empty_res
            txt_res = None
            if not use_vlm and pdf_path and os.path.exists(str(pdf_path)) and str(pdf_path).lower().endswith(".pdf"):
                from .doc_pruning import _extract_pdf_figure_texts
                pdf_txts = _extract_pdf_figure_texts(pdf_path, page_index or 1, w, h, [abs_bbox], [], [], ChemOcrCorrector())
                blocks = [TextBlock(text=t["text"], bbox=t["bbox"]) for t in (pdf_txts or []) if t.get("text")]
                merged = "\n".join(merge_row_texts(sort_text_blocks(blocks, y_threshold=10.0))).strip() if blocks else ""
                if merged: txt_res = {"category": "text", "text": correct_chemical_text(merged), "table_html": "", "table_md": "", "score": 0.99}
            if txt_res is None:
                txt_res = self._re_ocr_text(crop, crop_w, crop_h, use_vlm=use_vlm)
            if txt_res and txt_res.get("text"):
                txt_res.update(classify_single_text_region(txt_res["text"], abs_bbox, (h, w), mols=mols))
            return txt_res
        except (DocPipelineUnavailable, DocStageError):
            raise
        except Exception as e:
            log.exception("Re-OCR failed for category=%s bbox=%s", category, bbox)
            raise DocStageError(f"re-OCR failed for {category} region {bbox}: {e}") from e

