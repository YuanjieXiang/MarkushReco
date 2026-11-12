# -*- coding: utf-8 -*-
"""Multimodal Correction Configuration and Telemetry Schemas.

Designed for ablation and comparison experiments across multimodal corrections:
- OCR competition and substituent repair
- Wavy line cleavage and attachment point snapping
- Label normalization and noise filtering
"""

from __future__ import annotations

from typing import Any, Dict
from pydantic import BaseModel, Field


class CorrectionConfig(BaseModel):
    """Configuration for multimodal corrections with fine-grained switches for ablation studies."""

    ocr_repair_mode: str = Field(
        default="competitive",
        description="OCR competition repair mode: 'competitive', 'always', or 'off'.",
    )
    enable_wavy_snapping: bool = Field(
        default=True,
        description="Enable Mode B perpendicular cross-cutting snapping for wavy cleavage lines.",
    )
    enable_dashed_snapping: bool = Field(
        default=True,
        description="Enable Mode A parallel/overlapping snapping for dashed attachment bonds.",
    )
    enable_terminal_snapping: bool = Field(
        default=True,
        description="Enable Mode C fallback snapping for nearest terminal carbon atoms.",
    )
    normalize_r_labels: bool = Field(
        default=True,
        description="Normalize variable labels, e.g. strip prefix digits (1R1 -> R1, 1* -> *).",
    )
    filter_noise_fragments: bool = Field(
        default=True,
        description="Filter disconnected small noisy carbon fragments.",
    )


class CorrectionStats(BaseModel):
    """Telemetry metrics recording triggering counts and diagnostics for ablation reports."""

    ocr_atoms_replaced: int = 0
    wavy_lines_snapped: int = 0
    dashed_bonds_snapped: int = 0
    terminal_carbons_snapped: int = 0
    r_labels_normalized: int = 0
    noise_fragments_removed: int = 0
    elapsed_ms: float = 0.0
    details: Dict[str, Any] = Field(default_factory=dict)
