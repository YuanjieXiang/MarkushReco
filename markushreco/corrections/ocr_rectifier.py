# -*- coding: utf-8 -*-
"""OCR Text Rectification and Multimodal Competition Pass.

Responsibilities:
1. Subgraph text candidate detection and recognition
2. Multimodal competitive resolution between OCR text and model predicted atom characters
3. Substituent label and subscript OCR integration
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple
import numpy as np

from markushreco.chemistry.variations.substituent_variation import apply_substituent_variations
from markushreco.corrections.config import CorrectionConfig, CorrectionStats

logger = logging.getLogger(__name__)


class OcrRectifier:
    """Multimodal OCR competition rectifier."""

    def __init__(self, config: CorrectionConfig):
        self.config = config

    def apply(
        self,
        mol_pred: Dict[str, Any],
        orig_img: Optional[np.ndarray],
        text_recognizer: Any = None,
        unified_detector: Any = None,
        precomputed_subst_ocr: Optional[List[Dict[str, Any]]] = None,
        text_det_result: Optional[Any] = None,
        stats: Optional[CorrectionStats] = None,
    ) -> Tuple[Dict[str, Any], Dict[str, Any], CorrectionStats]:
        """Execute multimodal OCR competition on molecular atoms.

        :return: (updated_mol_pred, subst_debug, stats)
        """
        if stats is None:
            stats = CorrectionStats()

        mode = getattr(self.config, "ocr_repair_mode", "competitive")
        subst_debug: Dict[str, Any] = {}

        if mode == "off" or orig_img is None:
            return mol_pred, subst_debug, stats

        has_ocr_inputs = (
            precomputed_subst_ocr is not None
            or (unified_detector is not None and text_recognizer is not None)
            or text_det_result is not None
        )
        if not has_ocr_inputs:
            return mol_pred, subst_debug, stats

        atoms_before = [a.get("atom_symbol") for a in mol_pred.get("atoms", [])]

        try:
            mol_pred, subst_debug = apply_substituent_variations(
                orig_img,
                mol_pred,
                unified_detector,
                text_recognizer,
                return_debug=True,
                repeat_units=[],
                position_variations=[],
                repair_mode=mode,
                raw_ocr_boxes=precomputed_subst_ocr,
                text_det_result=text_det_result,
            )

            # Record replaced atoms count
            atoms_after = [a.get("atom_symbol") for a in mol_pred.get("atoms", [])]
            replaced_count = sum(1 for b, a in zip(atoms_before, atoms_after) if b != a)
            stats.ocr_atoms_replaced += replaced_count
            if replaced_count > 0:
                logger.debug("OCR rectification replaced %d atoms", replaced_count)

        except Exception as e:
            logger.warning("OCR rectification failed: %s", e, exc_info=True)

        return mol_pred, subst_debug, stats
