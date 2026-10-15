# -*- coding: utf-8 -*-
"""Rule-based chemical substituent extraction engine.

High-throughput, deterministic extraction of variable R-groups from 2D tables
and footnote texts without calling LLM APIs.
"""

import re
from typing import List, Optional, Tuple, Union

from markushreco.substituent_extraction.preprocessor import ChemicalTextTablePreprocessor
from markushreco.substituent_extraction.rules.confidence import evaluate_extraction_confidence
from markushreco.substituent_extraction.rules.patterns import ID_HEADER_KEYWORDS
from markushreco.substituent_extraction.rules.table_rules import parse_table_grid
from markushreco.substituent_extraction.rules.text_rules import parse_footnote_text
from markushreco.substituent_extraction.schemas import SubstituentExtractionResult


class RuleSubstituentExtractor:
    """Fast, deterministic rule-based substituent extractor."""

    def __init__(self, preprocessor: Optional[ChemicalTextTablePreprocessor] = None):
        self.preprocessor = preprocessor or ChemicalTextTablePreprocessor()

    def extract_from_table(
        self,
        rows: List[List[str]],
        expected_r_symbols: Optional[List[str]] = None,
        scaffold_cxsmiles: Optional[str] = None,
    ) -> Tuple[SubstituentExtractionResult, float, str]:
        """Extract substituents from 2D table grid with confidence scoring."""
        if not rows:
            return SubstituentExtractionResult(), 0.0, "Empty rows"

        cleaned_rows = self.preprocessor.clean_table(rows)
        res = parse_table_grid(
            rows=cleaned_rows,
            expected_r_symbols=expected_r_symbols,
            scaffold_cxsmiles=scaffold_cxsmiles,
        )
        total_items = max(1, len(cleaned_rows) - 1)
        conf, reason = evaluate_extraction_confidence(res, expected_r_symbols, total_items)
        return res, conf, reason

    def extract_from_text(
        self,
        text: str,
        expected_r_symbols: Optional[List[str]] = None,
        scaffold_cxsmiles: Optional[str] = None,
    ) -> Tuple[SubstituentExtractionResult, float, str]:
        """Extract substituents from text or footnote lines with confidence scoring."""
        if not text or not text.strip():
            return SubstituentExtractionResult(), 0.0, "Empty text"

        cleaned_text = self.preprocessor.clean_text(text)
        lines = [l for l in cleaned_text.splitlines() if l.strip()]
        if not lines:
            return SubstituentExtractionResult(), 0.0, "No non-empty lines"

        # Check if text is actually a TSV/space-delimited table representation
        if len(lines) >= 2:
            first_line_lower = lines[0].lower()
            tokens_tab = lines[0].split("\t")
            tokens_space = re.split(r"\s{2,}", lines[0]) if re.search(r"\s{2,}", lines[0]) else lines[0].split()

            is_tsv = any("\t" in l for l in lines)
            is_id_header = any(k in tokens_space[0].lower() for k in ID_HEADER_KEYWORDS) if tokens_space else False

            if is_tsv or (is_id_header and len(tokens_space) >= 2):
                grid = [
                    l.split("\t") if "\t" in l
                    else (re.split(r"\s{2,}", l) if re.search(r"\s{2,}", l) else l.split())
                    for l in lines
                ]
                # Filter out lines that don't match tabular shape
                table_res, conf, reason = self.extract_from_table(grid, expected_r_symbols, scaffold_cxsmiles)
                if conf >= 0.70 and len(table_res.entries) > 0:
                    return table_res, conf, reason

        res = parse_footnote_text(
            text=cleaned_text,
            expected_r_symbols=expected_r_symbols,
            scaffold_cxsmiles=scaffold_cxsmiles,
        )
        total_items = max(1, len(lines))
        conf, reason = evaluate_extraction_confidence(res, expected_r_symbols, total_items)
        return res, conf, reason


__all__ = [
    "RuleSubstituentExtractor",
    "parse_table_grid",
    "parse_footnote_text",
    "evaluate_extraction_confidence",
]
