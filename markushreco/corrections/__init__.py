# -*- coding: utf-8 -*-
"""Multimodal Corrections Package (Category 3).

Exposes pluggable correction pipeline, presets, and individual rectifiers:
- CorrectionPipeline: Primary orchestrator
- CorrectionConfig: Granular ablation configuration
- CorrectionPresets: BASELINE, WAVY_ONLY, OCR_ONLY, FULL
- CorrectionStats: Telemetry metrics for ablation reporting
- OcrRectifier: OCR text competition and repair
- WavyRectifier: Wavy line and attachment snapping
"""

from __future__ import annotations

from .config import CorrectionConfig, CorrectionStats
from .presets import CorrectionPresets, get_preset
from .base import BaseCorrectionPass
from .ocr_rectifier import OcrRectifier
from .wavy_rectifier import WavyRectifier, normalize_atom_labels_and_attachments
from .pipeline import CorrectionPipeline

__all__ = [
    "CorrectionConfig",
    "CorrectionStats",
    "CorrectionPresets",
    "get_preset",
    "BaseCorrectionPass",
    "OcrRectifier",
    "WavyRectifier",
    "normalize_atom_labels_and_attachments",
    "CorrectionPipeline",
]
