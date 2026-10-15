# -*- coding: utf-8 -*-
"""Pre-processing engine for chemical text and tables before LLM extraction.

Handles chemical OCR hallucination stripping, OCR typo repair (e.g. C=0 -> C=O,
0Me -> OMe), Unicode subscript/superscript normalization (NO₂ -> NO2, R¹ -> R1),
and table grid cleaning/reconstruction.
"""

from __future__ import annotations

import logging
import re
from typing import List, Optional

from markushreco.vision.document.ocr_corrector import ChemOcrCorrector

log = logging.getLogger(__name__)

from markushreco.core.constants.glyphs import SUBSCRIPTS, SUPERSCRIPTS

# Common chemical formula subscript mapping
_SUBSCRIPT_MAP = {**SUBSCRIPTS, **{k: v for k, v in SUPERSCRIPTS.items() if v.isdigit()}}


# OCR typos common in chemical tables
_OCR_CHEM_REPLACEMENTS = [
    (r"\bC=0\b", "C=O"),
    (r"\b0Me\b", "OMe"),
    (r"\b0Et\b", "OEt"),
    (r"\bN02\b", "NO2"),
    (r"\bC02H\b", "CO2H"),
    (r"\bC02Me\b", "CO2Me"),
    (r"\bC02Et\b", "CO2Et"),
    (r"\bS02\b", "SO2"),
    (r"\bS02Me\b", "SO2Me"),
    (r"\bCF3S02\b", "CF3SO2"),
]


class ChemicalTextTablePreprocessor:
    """Pre-processes OCR text blocks and table grids into high-fidelity clean LLM inputs."""

    def __init__(self, corrector: Optional[ChemOcrCorrector] = None):
        self.corrector = corrector or ChemOcrCorrector()

    def clean_text(self, text: str) -> str:
        """Clean free text / footnote lines with chemical error corrections."""
        if not text:
            return ""

        # 1. Base corrector
        cleaned = self.corrector.correct_text(text)

        # 2. Normalize subscripts and superscripts
        for sub_char, norm_char in _SUBSCRIPT_MAP.items():
            cleaned = cleaned.replace(sub_char, norm_char)

        # 3. Fix OCR typos
        for pat, rep in _OCR_CHEM_REPLACEMENTS:
            cleaned = re.sub(pat, rep, cleaned)

        # 4. Repair line-break hyphens in chemical names (e.g., "tetra-\nhydro" -> "tetrahydro")
        cleaned = re.sub(r"([A-Za-z0-9])-\s*\n\s*([A-Za-z0-9])", r"\1\2", cleaned)

        # 5. Clean extra blank lines
        lines = [line.strip() for line in cleaned.splitlines()]
        non_empty = [line for line in lines if line]
        return "\n".join(non_empty)

    def clean_table(self, rows: List[List[str]]) -> List[List[str]]:
        """Clean 2D table grid: strip whitespace, fix chemical typos, remove empty rows/columns."""
        if not rows:
            return []

        # 1. Run base corrector on table cells
        corrected_rows = self.corrector.correct_table(rows)

        # 2. Cell-level cleanup
        cleaned_grid: List[List[str]] = []
        for row in corrected_rows:
            new_row: List[str] = []
            for cell in row:
                c = str(cell).strip()
                # Subscripts
                for sub_char, norm_char in _SUBSCRIPT_MAP.items():
                    c = c.replace(sub_char, norm_char)
                # Specific OCR typos
                for pat, rep in _OCR_CHEM_REPLACEMENTS:
                    c = re.sub(pat, rep, c)
                new_row.append(c)
            cleaned_grid.append(new_row)

        # 3. Remove rows that are completely empty or whitespace
        non_empty_rows = [r for r in cleaned_grid if any(c for c in r)]
        if not non_empty_rows:
            return []

        # 4. Remove columns that are completely empty across all rows
        num_cols = max(len(r) for r in non_empty_rows)
        # Pad shorter rows
        padded_rows = [r + [""] * (num_cols - len(r)) for r in non_empty_rows]

        cols_to_keep: List[int] = []
        for col_idx in range(num_cols):
            if any(padded_rows[row_idx][col_idx] for row_idx in range(len(padded_rows))):
                cols_to_keep.append(col_idx)

        final_rows = [
            [row[col_idx] for col_idx in cols_to_keep]
            for row in padded_rows
        ]
        return final_rows

    def table_to_tsv(self, rows: List[List[str]]) -> str:
        """Format 2D table as clean TSV string."""
        cleaned = self.clean_table(rows)
        if not cleaned:
            return ""
        return "\n".join("\t".join(cell for cell in row) for row in cleaned)
