# -*- coding: utf-8 -*-
"""Stage 1: Document Image Adaptive Preprocessing & Layout Parsing.

Integrates DocParsing (MinerU 4.0 ONNX) for accurate molecular slice boundary extraction,
table detection, and text region discovery, augmented with MolDetV2 for multi-structure recall.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import cv2
import numpy as np
from PIL import Image

from markushreco.core.utils.geometry import box_iou as _compute_box_iou
from markushreco.pipeline.document.context import DocumentPipelineContext
from markushreco.pipeline.document.stages.base import BasePipelineStage, StageError
from markushreco.vision.document.table_detector import TableRegion
from markushreco.vision.models import model_loader

log = logging.getLogger(__name__)


def _normalize_image_input(image: Union[np.ndarray, str, Path, Image.Image]) -> np.ndarray:
    """Ensure image input is converted to a valid BGR numpy array."""
    if isinstance(image, (str, Path)):
        loaded = cv2.imread(str(image))
        if loaded is None:
            raise StageError(f"Cannot load image from file path: {image}", "preprocess")
        return loaded
    if isinstance(image, Image.Image):
        return cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    if isinstance(image, np.ndarray):
        return image.copy()
    raise StageError(f"Unsupported image type: {type(image)}", "preprocess")


class PreprocessStage(BasePipelineStage):
    """Stage 1: Document layout parsing, molecular slice extraction, and table discovery."""

    name = "preprocess"

    def __init__(
        self,
        use_doc_parsing: bool = True,
        use_mol_det: bool = True,
        safe_padding: int = 4,
        fast_path: bool = False,
    ) -> None:
        self.use_doc_parsing = use_doc_parsing
        self.use_mol_det = use_mol_det
        self.safe_padding = safe_padding
        self.fast_path = fast_path

    def should_run(self, ctx: DocumentPipelineContext) -> bool:
        return ctx.image is not None or "image_path" in ctx.meta

    def run(self, ctx: DocumentPipelineContext) -> None:
        log.info("[PreprocessStage] Starting document adaptive layout parsing...")
        # GPU VRAM health check
        model_loader.check_and_manage_vram()

        # 1. Normalize image
        raw_input = ctx.image
        if raw_input is None and "image_path" in ctx.meta:
            raw_input = ctx.meta["image_path"]

        if raw_input is None:
            raise StageError("No image or image_path found in context", self.name)

        img = _normalize_image_input(raw_input)
        h, w = img.shape[:2]
        ctx.image = img
        ctx.meta.setdefault("height", h)
        ctx.meta.setdefault("width", w)

        placeholders: List[Dict[str, Any]] = []
        tables: List[TableRegion] = []
        raw_text_boxes: List[Dict[str, Any]] = []

        # 2. Fast Path: bypass full document layout for isolated molecular images
        if self.fast_path and self.use_mol_det:
            try:
                log.info("[PreprocessStage] Fast Path: Attempting rapid MolDet scan...")
                mol_det = model_loader.get_mol_extract()
                det_res = mol_det.predict([img])
                det_structs = det_res[0].get("structures", []) if det_res else []

                if det_structs:
                    for s in det_structs:
                        s_box = s.get("bbox", [0, 0, 10, 10])
                        sx1, sy1, sx2, sy2 = [int(v) for v in s_box]
                        pad = self.safe_padding
                        cx1 = max(0, sx1 - pad)
                        cy1 = max(0, sy1 - pad)
                        cx2 = min(w, sx2 + pad)
                        cy2 = min(h, sy2 + pad)
                        crop = img[cy1:cy2, cx1:cx2].copy()

                        placeholders.append({
                            "id": f"mol_{len(placeholders)}",
                            "bbox": [sx1, sy1, sx2, sy2],
                            "crop": crop,
                            "source": "moldet_fast_path",
                            "score": float(s.get("score", 0.95)),
                        })

                    # Lightweight text detection filtering internal molecular labels
                    try:
                        text_det_model = model_loader.get_text_det()
                        text_regions = text_det_model.predict([img])
                        for t in (text_regions[0] if text_regions else []):
                            t_box = t.get("bbox", [0, 0, 0, 0])
                            # Determine if text box is fully contained within molecular box
                            inside_mol = False
                            for p in placeholders:
                                if _compute_box_iou(t_box, p["bbox"]) > 0.15:
                                    inside_mol = True
                                    break
                            if not inside_mol:
                                content = str(t.get("text", t.get("content", ""))).strip()
                                if content:
                                    raw_text_boxes.append({
                                        "bbox": t_box,
                                        "text": content,
                                        "content": content,
                                        "score": float(t.get("score", 0.85)),
                                        "source": "fast_text_det",
                                    })
                    except Exception as e_text:
                        log.debug("[PreprocessStage] Fast text det bypassed: %s", e_text)

                    log.info("[PreprocessStage] Fast Path succeeded: %d molecule(s) identified.", len(placeholders))
                    ctx.doc_image = img
                    ctx.placeholders = placeholders
                    ctx.tables = tables
                    ctx.text_boxes = raw_text_boxes
                    return
            except Exception as e_fast:
                log.warning("[PreprocessStage] Fast Path failed (%s), falling back to standard pipeline.", e_fast)

        # 3. Modern OXR D-FINE Layout Detection + TopoPruner + Tri-Branch Router
        tri_branch_succeeded = False
        if self.use_doc_parsing:
            try:
                oxr_model = model_loader.get_oxr_layout()
                if oxr_model is not None and getattr(oxr_model, "is_ready", False):
                    raw_oxr = oxr_model.predict([img])[0]
                    from markushreco.api import (
                        TriBranchMolecularRouter,
                        prune_layout_boxes,
                        route_document_molecules,
                    )

                    retained_oxr = prune_layout_boxes(raw_oxr, w, h) if raw_oxr else []
                    route_res = route_document_molecules(
                        image=img,
                        retained_boxes=retained_oxr,
                        mol_det_model=model_loader.get_mol_extract() if self.use_mol_det else None,
                        unified_obb_model=model_loader.get_unified_obb_det(),
                        mol_rec_model=model_loader.get_mol_rec(),
                        text_rec_model=model_loader.get_text_rec(),
                        text_det_model=model_loader.get_text_det(),
                        router=TriBranchMolecularRouter(safe_padding=self.safe_padding),
                    )
                    placeholders = route_res.placeholders
                    raw_text_boxes = route_res.text_boxes
                    for tb in route_res.tables:
                        tables.append(TableRegion(
                            bbox=tb["bbox"],
                            score=float(tb.get("score", 0.95)),
                            is_wireless=False,
                            source="oxr_dfine",
                            html=str(tb.get("html", "")),
                            content=str(tb.get("content", "")),
                        ))
                    tri_branch_succeeded = True
                    ctx.meta["layout_parsed"] = True
            except Exception as e_tri:
                log.warning("[PreprocessStage] OXR D-FINE tri-branch routing failed (%s). Falling back.", e_tri)
                tri_branch_succeeded = False

        # 4. Fallback multimodal document parsing (MinerU 4.0 ONNX-GPU)
        if not tri_branch_succeeded and self.use_doc_parsing:
            try:
                doc_parser = model_loader.get_doc_parsing()
                res = doc_parser.predict([img])
                blocks = res[0].get("parsing_res_list", []) if res else []
                ctx.doc_blocks = blocks

                for idx, b in enumerate(blocks):
                    lbl = str(b.get("label", "")).lower()
                    bbox = b.get("bbox", [0, 0, w, h])  # [x1, y1, x2, y2]
                    x1, y1, x2, y2 = [int(v) for v in bbox]
                    x1 = max(0, min(x1, w - 1))
                    y1 = max(0, min(y1, h - 1))
                    x2 = max(x1 + 1, min(x2, w))
                    y2 = max(y1 + 1, min(y2, h))

                    if lbl in ("image", "figure"):
                        # Accurate molecular diagram slice from DocParsing
                        pad = self.safe_padding
                        cx1 = max(0, x1 - pad)
                        cy1 = max(0, y1 - pad)
                        cx2 = min(w, x2 + pad)
                        cy2 = min(h, y2 + pad)
                        crop = img[cy1:cy2, cx1:cx2].copy()

                        placeholders.append({
                            "id": f"mol_{len(placeholders)}",
                            "bbox": [x1, y1, x2, y2],
                            "crop": crop,
                            "source": "doc_parsing",
                            "score": 0.95,
                        })
                    elif lbl == "table":
                        tbl_html = str(b.get("html", "") or b.get("content", ""))
                        tbl_content = str(b.get("content", "")).strip()
                        tables.append(TableRegion(
                            bbox=[x1, y1, x2, y2],
                            score=0.95,
                            is_wireless=False,
                            source="doc_parsing",
                            html=tbl_html,
                            content=tbl_content,
                        ))
                    elif lbl in ("text", "title"):
                        content = str(b.get("content", "")).strip()
                        if content:
                            raw_text_boxes.append({
                                "bbox": [x1, y1, x2, y2],
                                "text": content,
                                "content": content,
                                "score": float(b.get("score", 0.9)),
                                "source": "doc_parsing",
                            })
            except Exception as e:
                log.warning("[PreprocessStage] DocParsing inference failed (%s). Falling back.", e)
                ctx.errors[f"{self.name}:doc_parsing"] = str(e)

        # 5. Augment with MolDetV2 to ensure multi-instance molecular recall (fallback)
        if not tri_branch_succeeded and self.use_mol_det:
            try:
                mol_det = model_loader.get_mol_extract()
                det_res = mol_det.predict([img])
                det_structs = det_res[0].get("structures", []) if det_res else []

                for s in det_structs:
                    s_box = s.get("bbox", [0, 0, 10, 10])  # [x1, y1, x2, y2]
                    # Check overlap with existing DocParsing slices
                    is_dup = False
                    for existing in placeholders:
                        if _compute_box_iou(s_box, existing["bbox"]) > 0.40:
                            is_dup = True
                            break

                    if not is_dup:
                        sx1, sy1, sx2, sy2 = [int(v) for v in s_box]
                        sx1 = max(0, min(sx1, w - 1))
                        sy1 = max(0, min(sy1, h - 1))
                        sx2 = max(sx1 + 1, min(sx2, w))
                        sy2 = max(sy1 + 1, min(sy2, h))
                        crop = img[sy1:sy2, sx1:sx2].copy()

                        placeholders.append({
                            "id": f"mol_{len(placeholders)}",
                            "bbox": [sx1, sy1, sx2, sy2],
                            "crop": crop,
                            "source": "moldet_v2",
                            "score": float(s.get("score", 0.9)),
                        })
            except Exception as e:
                log.warning("[PreprocessStage] MolDetV2 inference warning: %s", e)

        # 4. If still no molecular candidate found, treat entire image as single candidate
        if not placeholders:
            log.info("[PreprocessStage] No molecular blocks segmented; using full image as candidate.")
            placeholders.append({
                "id": "mol_0",
                "bbox": [0, 0, w, h],
                "crop": img.copy(),
                "source": "full_image",
                "score": 1.0,
            })

        ctx.doc_image = img
        ctx.placeholders = placeholders
        ctx.tables = tables
        ctx.text_boxes = raw_text_boxes

        log.info(
            "[PreprocessStage] Completed: %d molecule slice(s), %d table(s), %d text box(es)",
            len(ctx.placeholders), len(ctx.tables), len(ctx.text_boxes)
        )
