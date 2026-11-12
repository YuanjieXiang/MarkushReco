# -*- coding: utf-8 -*-
"""Predefined presets for comparison and ablation experiments."""

from __future__ import annotations

from typing import Dict
from .config import CorrectionConfig


class CorrectionPresets:
    """Predefined configurations for ablation study."""

    BASELINE = CorrectionConfig(
        ocr_repair_mode="off",
        enable_wavy_snapping=False,
        enable_dashed_snapping=False,
        enable_terminal_snapping=False,
        normalize_r_labels=False,
        filter_noise_fragments=False,
    )

    WAVY_ONLY = CorrectionConfig(
        ocr_repair_mode="off",
        enable_wavy_snapping=True,
        enable_dashed_snapping=True,
        enable_terminal_snapping=True,
        normalize_r_labels=True,
        filter_noise_fragments=True,
    )

    OCR_ONLY = CorrectionConfig(
        ocr_repair_mode="competitive",
        enable_wavy_snapping=False,
        enable_dashed_snapping=False,
        enable_terminal_snapping=False,
        normalize_r_labels=True,
        filter_noise_fragments=True,
    )

    FULL = CorrectionConfig()


_PRESET_MAP: Dict[str, CorrectionConfig] = {
    "baseline": CorrectionPresets.BASELINE,
    "wavy_only": CorrectionPresets.WAVY_ONLY,
    "ocr_only": CorrectionPresets.OCR_ONLY,
    "full": CorrectionPresets.FULL,
}


def get_preset(name: str) -> CorrectionConfig:
    """Retrieve ablation preset by name (case-insensitive); defaults to FULL if unrecognized."""
    key = str(name).strip().lower()
    return _PRESET_MAP.get(key, CorrectionPresets.FULL)
