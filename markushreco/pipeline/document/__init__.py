# -*- coding: utf-8 -*-
"""Document-to-Markush End-to-End Pipeline Package."""

from __future__ import annotations

from .assembler import (
    assemble_compound_smiles,
    extract_r_symbols_from_cxsmiles,
)
from .context import (
    DocumentPipelineContext,
    DocumentPipelineResult,
)
from .pipeline import DocumentMarkushPipeline
from .stages.base import BasePipelineStage, StageError
from .stages.mol_stage import MolStage
from .stages.ocr_stage import OcrStage
from .stages.preprocess_stage import PreprocessStage
from .stages.substituent_stage import SubstituentStage

__all__ = [
    "DocumentMarkushPipeline",
    "DocumentPipelineContext",
    "DocumentPipelineResult",
    "BasePipelineStage",
    "StageError",
    "PreprocessStage",
    "MolStage",
    "OcrStage",
    "SubstituentStage",
    "assemble_compound_smiles",
    "extract_r_symbols_from_cxsmiles",
]
