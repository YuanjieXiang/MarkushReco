# -*- coding: utf-8 -*-
"""Deterministic rule-based extraction for 2D structured table grids."""

import re
from typing import Dict, List, Optional, Set, Tuple

from markushreco.substituent_extraction.rules.patterns import (
    EMPTY_SUBSTITUENT_VALUES,
    GENERIC_R_HEADERS,
    ID_HEADER_KEYWORDS,
    NON_R_COLUMN_KEYWORDS,
    R_SYMBOL_PATTERN,
    SUBSCRIPT_MAP,
    is_id_header,
    normalize_subscripts,
)
from markushreco.substituent_extraction.schemas import (
    SubstituentExtractionResult,
    SubstituentTableEntry,
    _expand_id_range,
)

_RE_HEADER_UNDERSCORE = re.compile(r'\s*_\s*')
_RE_HEADER_R_NUM = re.compile(r'([RrXxYyZzWw])\s*(\d+)')

_RE_CELL_DIGIT_HYPHEN = re.compile(r'(\d+)\s*-\s*')
_RE_CELL_SPACE_CHAR = re.compile(r'\b([A-Za-z])\s+([a-z])\b')

_RE_LATEX_CMD = re.compile(r'\\(?:mathrm|mathbf|mathit|left|right)\b')
_RE_COMPACT_SPACE = re.compile(r'[\s_{}^]+')
_RE_ASSAY_FLOAT = re.compile(r'^[<>~±&A-Za-z;]*\s*-?\d+\.\d+')
_RE_ASSAY_INT_OP = re.compile(r'^[<>~]\s*\d+')


def normalize_header_cell(cell: str) -> str:
    """Normalize header string: remove spaces, standardize superscripts/subscripts."""
    h = str(cell).strip()
    h = _RE_HEADER_UNDERSCORE.sub('', h)
    h = normalize_subscripts(h)
    # Remove internal spaces in variable symbols: "R 1" -> "R1"
    h = _RE_HEADER_R_NUM.sub(r'\1\2', h)
    if len(h) >= 2 and h[0].lower() in ("r", "x", "y", "z", "w") and h[1:].isdigit():
        return f"{h[0].upper()}{h[1:]}"
    if h.lower() == "r":
        return "R"
    return h


def clean_cell_value(cell: str) -> str:
    """Clean chemical substituent cell value."""
    val = str(cell).strip()
    val = normalize_subscripts(val)
    # Normalize OCR spaced formulas: "4 - B r" -> "4-Br", "2 - F" -> "2-F"
    val = _RE_CELL_DIGIT_HYPHEN.sub(r'\1-', val)
    val = _RE_CELL_SPACE_CHAR.sub(r'\1\2', val)
    return val


def _is_non_r_assay_column(col_name: str, col_values: List[str]) -> bool:
    """Check if a column represents biological assay or physicochemical data rather than an R-group."""
    col_lower = col_name.lower()
    # Strip LaTeX commands and braces for keyword matching
    col_no_latex = _RE_LATEX_CMD.sub('', col_lower)
    col_compact = _RE_COMPACT_SPACE.sub('', col_no_latex)
    if any(kw in col_compact for kw in NON_R_COLUMN_KEYWORDS):
        return True
    if col_lower in GENERIC_R_HEADERS or R_SYMBOL_PATTERN.match(col_name):
        return False
    # If header is not an R-symbol and all non-empty cells are float/assay numbers (e.g. "4.10", ">80 [13%]", "LLE 2.93")
    non_empty = [v.strip() for v in col_values if v and v.strip().lower() not in EMPTY_SUBSTITUENT_VALUES]
    if non_empty and all(
        _RE_ASSAY_FLOAT.match(v)
        or _RE_ASSAY_INT_OP.match(v)
        or '%' in v or '±' in v
        for v in non_empty
    ):
        return True
    return False


def parse_table_grid(
    rows: List[List[str]],
    expected_r_symbols: Optional[List[str]] = None,
    scaffold_cxsmiles: Optional[str] = None,
) -> SubstituentExtractionResult:
    """Parse 2D table grid into structured substituent entries."""
    if not rows or len(rows) < 2:
        return SubstituentExtractionResult()

    # Step 1: Locate header row (search first 3 rows for ID keywords or R symbols)
    header_idx = 0
    id_col_idx = 0
    header = rows[0]

    for r_i in range(min(3, len(rows))):
        candidate_header = [normalize_header_cell(c) for c in rows[r_i]]
        found_id = False
        for c_idx, col_name in enumerate(candidate_header):
            if is_id_header(col_name):
                header_idx = r_i
                header = candidate_header
                id_col_idx = c_idx
                found_id = True
                break
        if found_id:
            break

    # Step 2: Map columns to R-group variable names and property/assay names
    r_cols: Dict[int, str] = {}
    prop_cols: Dict[int, str] = {}
    detected_r: List[str] = []
    detected_props: List[str] = []
    data_rows = rows[header_idx + 1:]

    for c_idx, raw_col in enumerate(header):
        if c_idx == id_col_idx:
            continue
        col_name = normalize_header_cell(raw_col)
        if not col_name or is_id_header(col_name):
            continue

        col_vals = [str(r[c_idx]) for r in data_rows if r and c_idx < len(r)]
        if _is_non_r_assay_column(col_name, col_vals):
            prop_cols[c_idx] = col_name
            if col_name not in detected_props:
                detected_props.append(col_name)
            continue

        col_lower = col_name.lower()

        # Semantic alignment: if single expected R symbol and generic column header
        if col_lower in GENERIC_R_HEADERS and expected_r_symbols and len(expected_r_symbols) == 1:
            col_name = expected_r_symbols[0]
        elif col_name.upper() == "R" and expected_r_symbols and "R1" in [s.upper() for s in expected_r_symbols]:
            # Table uses R but scaffold has R1
            col_name = "R1"

        r_cols[c_idx] = col_name
        if col_name not in detected_r:
            detected_r.append(col_name)

    # Step 3: Parse data rows
    entries: List[SubstituentTableEntry] = []

    for row in data_rows:
        if not row or len(row) <= id_col_idx:
            continue

        raw_id = str(row[id_col_idx]).strip()
        # Skip accidental repeated headers or separator lines
        if not raw_id or is_id_header(raw_id) or set(raw_id) <= {"-", "=", "_", ":"}:
            continue

        # Extract R-group assignments for this row
        r_groups: Dict[str, str] = {}
        for c_idx, r_name in r_cols.items():
            if c_idx < len(row):
                val = clean_cell_value(row[c_idx])
                if val.lower() not in EMPTY_SUBSTITUENT_VALUES:
                    r_groups[r_name] = val

        # Extract property / assay assignments for this row
        properties: Dict[str, str] = {}
        for c_idx, p_name in prop_cols.items():
            if c_idx < len(row):
                val = clean_cell_value(row[c_idx])
                if val.lower() not in EMPTY_SUBSTITUENT_VALUES:
                    properties[p_name] = val

        # Skip rows where no substituents and no properties were specified
        if not r_groups and not properties:
            continue

        # Handle ID range expansion (e.g. "12a-c" -> ["12a", "12b", "12c"])
        expanded_ids = _expand_id_range(raw_id)
        for cid in expanded_ids:
            entries.append(
                SubstituentTableEntry(
                    compound_id=cid,
                    r_groups=dict(r_groups),
                    properties=dict(properties),
                )
            )

    return SubstituentExtractionResult(
        entries=entries,
        r_groups_detected=detected_r,
        properties_detected=detected_props,
        scaffold_context=scaffold_cxsmiles,
    )
