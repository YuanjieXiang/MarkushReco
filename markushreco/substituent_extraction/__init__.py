# -*- coding: utf-8 -*-
"""Substituent extraction package — Extracts structured chemical substituents from tables and text."""

from markushreco.substituent_extraction.extractor import SubstituentExtractor
from markushreco.substituent_extraction.preprocessor import ChemicalTextTablePreprocessor
from markushreco.substituent_extraction.rules import RuleSubstituentExtractor
from markushreco.substituent_extraction.schemas import (
    SubstituentExtractionResult,
    SubstituentTableEntry,
)

__all__ = [
    "SubstituentExtractor",
    "RuleSubstituentExtractor",
    "ChemicalTextTablePreprocessor",
    "SubstituentExtractionResult",
    "SubstituentTableEntry",
]
