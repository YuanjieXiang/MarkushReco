# -*- coding: utf-8 -*-
"""Document processing, layout analysis, and visual preprocessing package."""

from __future__ import annotations

from .table_detector import AdaptiveTableDetector, TableRegion
from .text_protection import ProtectionResult, TextProtectionEngine
from .preprocessor import DocImagePreprocessor, PreprocessedDocResult
from .ocr_corrector import ChemOcrCorrector
from .schema import Compound, RGroupAbbr, TextBlock, StructuredTable

__all__ = [
    "AdaptiveTableDetector",
    "TableRegion",
    "TextProtectionEngine",
    "ProtectionResult",
    "DocImagePreprocessor",
    "PreprocessedDocResult",
    "ChemOcrCorrector",
    "Compound",
    "RGroupAbbr",
    "TextBlock",
    "StructuredTable",
]
