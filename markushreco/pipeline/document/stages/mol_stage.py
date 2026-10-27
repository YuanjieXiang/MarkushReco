# -*- coding: utf-8 -*-
"""Stage 2: Molecular Skeleton Recognition & Topological Assembly.

Recognizes molecular structures from document placeholders or images, incorporating
Task 1 native multi-attachment superatom expansion and Markush R-symbol discovery.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

import numpy as np

from markushreco.pipeline.document.assembler import (
    extract_r_symbols_from_cxsmiles,
    is_markush_cxsmiles,
)
from markushreco.pipeline.document.context import DocumentPipelineContext
from markushreco.pipeline.document.stages.base import BasePipelineStage, StageError

log = logging.getLogger(__name__)


class MolStage(BasePipelineStage):
    """Stage 2: Molecular recognition and scaffold topology extraction."""

    name = "mol"

    def __init__(
        self,
        mol_recognizer: Optional[Callable[[List[np.ndarray]], List[str]]] = None,
        expand_superatoms: bool = True,
        batch_size: int = 4,
    ) -> None:
        self.mol_recognizer = mol_recognizer
        self.expand_superatoms = expand_superatoms
        self.batch_size = batch_size

    def should_run(self, ctx: DocumentPipelineContext) -> bool:
        has_placeholders = bool(ctx.placeholders)
        has_image = ctx.image is not None
        return has_placeholders or has_image

    def run(self, ctx: DocumentPipelineContext) -> None:
        log.info("[MolStage] Starting molecular recognition stage...")

        crops: List[np.ndarray] = []
        tags: List[Optional[str]] = []
        bboxes: List[Optional[List[int]]] = []

        # 1. Collect candidate images: placeholders or full image
        if ctx.placeholders:
            for p in ctx.placeholders:
                crop = p.get("crop")
                if crop is not None and crop.size > 0:
                    crops.append(crop)
                    tags.append(p.get("id"))
                    bboxes.append(p.get("bbox"))

        if not crops and ctx.image is not None:
            crops.append(ctx.image)
            tags.append("img_main")
            bboxes.append([0, 0, ctx.image.shape[1], ctx.image.shape[0]])

        if not crops:
            log.info("[MolStage] No candidate molecular crops found to process.")
            return

        # 2. Execute molecular recognition (with Task 1 superatom expansion)
        cxsmiles_list: List[str] = []
        if self.mol_recognizer is not None:
            cxsmiles_list = self.mol_recognizer(crops)
        else:
            try:
                from markushreco.pipeline.markush_pipeline import (
                    process_markush_images_to_cxsmiles,
                )
                cxsmiles_list = process_markush_images_to_cxsmiles(
                    original_images=crops,
                    batch_size=self.batch_size,
                    expand_superatoms=self.expand_superatoms,
                )
            except Exception as e:
                log.warning("[MolStage] Molecular pipeline inference failed: %s", e)
                ctx.errors[self.name] = str(e)
                return

        # 3. Process results and extract R-symbols
        mol_results: List[Dict[str, Any]] = []
        scaffold_candidates: List[Dict[str, Any]] = []

        for cxsmi, pid, bbox, crop in zip(cxsmiles_list, tags, bboxes, crops):
            if not cxsmi or cxsmi.startswith("ERROR:"):
                continue

            r_syms = extract_r_symbols_from_cxsmiles(cxsmi)
            is_markush = is_markush_cxsmiles(cxsmi)

            entry = {
                "cxsmiles": cxsmi,
                "placeholder_id": pid,
                "bbox": bbox,
                "crop": crop,
                "r_symbols": r_syms,
                "is_candidate": is_markush,
            }
            mol_results.append(entry)
            if is_markush:
                scaffold_candidates.append(entry)

        ctx.mol_results = mol_results

        # 4. Select primary Markush scaffold & record all scaffolds
        all_scaffolds = []
        for idx, m in enumerate(mol_results):
            if m.get("is_candidate"):
                all_scaffolds.append({
                    "mol_idx": idx,
                    "cxsmiles": m["cxsmiles"],
                    "r_symbols": m.get("r_symbols", []),
                    "bbox": m.get("bbox"),
                    "placeholder_id": m.get("placeholder_id"),
                })
        ctx.scaffolds = all_scaffolds

        if scaffold_candidates:
            # Prefer scaffold with the most distinct R-symbols
            scaffold_candidates.sort(key=lambda s: len(s["r_symbols"]), reverse=True)
            primary = scaffold_candidates[0]
            ctx.scaffold_cxsmiles = primary["cxsmiles"]
            ctx.detected_r_symbols = primary["r_symbols"]
        else:
            ctx.scaffold_cxsmiles = None
            ctx.detected_r_symbols = []

        log.info(
            "[MolStage] Completed: %d molecule(s) recognized; primary scaffold: %s; R-symbols: %s",
            len(mol_results),
            ctx.scaffold_cxsmiles or "none",
            ctx.detected_r_symbols,
        )

    def release(self) -> None:
        """Unload MolScribe-Markush and UnifiedOBB models and purge GPU memory."""
        try:
            from markushreco.vision.models import model_loader, ModelType
            model_loader.unload_model(ModelType.MOL_REC)
            model_loader.unload_model(ModelType.UNIFIED_OBB_DET)
            model_loader.unload_model(ModelType.TEXT_REC)
        except Exception as e:
            log.debug("MolStage release warning: %s", e)
