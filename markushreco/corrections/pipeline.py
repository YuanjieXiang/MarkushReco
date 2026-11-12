# -*- coding: utf-8 -*-
"""Correction Pipeline Orchestrator for Multimodal Rectification Passes.

Provides fine-grained ablation control and diagnostic telemetry.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

from markushreco.corrections.config import CorrectionConfig, CorrectionStats
from markushreco.corrections.ocr_rectifier import OcrRectifier
from markushreco.corrections.wavy_rectifier import WavyRectifier
from markushreco.chemistry.variations.fragment_filter import filter_noise_fragments as _filter_noise_fragments

logger = logging.getLogger(__name__)


class CorrectionPipeline:
    """Orchestrator executing multimodal correction passes according to CorrectionConfig."""

    def __init__(self, config: Optional[CorrectionConfig] = None):
        self.config = config or CorrectionConfig()
        self.ocr_rectifier = OcrRectifier(self.config)
        self.wavy_rectifier = WavyRectifier(self.config)

    def apply(
        self,
        mol_pred: Dict[str, Any],
        orig_img: Optional[np.ndarray] = None,
        attach_polys: Optional[Sequence[Any]] = None,
        text_recognizer: Any = None,
        unified_detector: Any = None,
        precomputed_subst_ocr: Optional[List[Dict[str, Any]]] = None,
        text_det_result: Optional[Any] = None,
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any], CorrectionStats]:
        """Execute multimodal corrections and return updated graph and telemetry stats.

        :return: (rectified_mol_pred, attachment_points, subst_debug, stats)
        """
        start_t = time.perf_counter()
        stats = CorrectionStats()
        image_shape = orig_img.shape[:2] if orig_img is not None else None

        # Pass 1: Multimodal OCR Competition
        mol_pred, subst_debug, stats = self.ocr_rectifier.apply(
            mol_pred=mol_pred,
            orig_img=orig_img,
            text_recognizer=text_recognizer,
            unified_detector=unified_detector,
            precomputed_subst_ocr=precomputed_subst_ocr,
            text_det_result=text_det_result,
            stats=stats,
        )

        # Pass 2: Wavy Line and Attachment Point Snapping & Label Normalization
        mol_pred, attachment_points, stats = self.wavy_rectifier.apply(
            mol_pred=mol_pred,
            attach_polys=attach_polys,
            image_shape=image_shape,
            stats=stats,
        )

        # Pass 3: Small disconnected carbon noise filter (if enabled)
        if self.config.filter_noise_fragments:
            atoms_before = len(mol_pred.get("atoms", []))
            mol_pred, _, _ = _filter_noise_fragments(mol_pred, [])
            atoms_after = len(mol_pred.get("atoms", []))
            stats.noise_fragments_removed = max(0, atoms_before - atoms_after)

        stats.elapsed_ms = (time.perf_counter() - start_t) * 1000.0
        return mol_pred, attachment_points, subst_debug, stats
