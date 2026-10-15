# -*- coding: utf-8 -*-
"""Deterministic rule-based extraction for chemical text lines, labels, and footnotes."""

import re
from typing import Dict, List, Optional, Set, Tuple

from markushreco.substituent_extraction.rules.patterns import (
    EMPTY_SUBSTITUENT_VALUES,
    NON_R_COLUMN_KEYWORDS,
    R_SYMBOL_PATTERN,
    SUBSCRIPT_MAP,
)
from markushreco.substituent_extraction.schemas import (
    SubstituentExtractionResult,
    SubstituentTableEntry,
    _expand_id_range,
)


def _normalize_symbol(sym: str) -> str:
    """Normalize variable symbol (e.g. R¹ -> R1, r2 -> R2, x -> X, keeping n/m lowercase)."""
    s = sym.strip()
    for sub, norm in SUBSCRIPT_MAP.items():
        s = s.replace(sub, norm)
    if s.lower() in ("n", "m"):
        return s.lower()
    if len(s) >= 2 and s[0].lower() in ("r", "x", "y", "z", "w") and s[1:].isdigit():
        return f"{s[0].upper()}{s[1:]}"
    if s.lower() == "r":
        return "R"
    if len(s) == 1 and s.isalpha():
        return s.upper()
    return s


def _clean_id(raw_id: str) -> str:
    """Clean compound ID string by stripping peripheral list markers and parenthesis."""
    s = raw_id.strip()
    # Strip leading list markers e.g. "(1) " or "1. "
    s = re.sub(r"^\(?[0-9]+\)[\s.:]+", "", s).strip()
    # Strip trailing parenthesis notes like " (BMS-986144)"
    s = re.sub(r"\s*\([^)]*\)$", "", s).strip()
    s = s.rstrip(";,.: ")
    return s


def _parse_assignments_in_body(body: str) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Parse comma/semicolon separated assignments into (r_dict, prop_dict)."""
    r_dict: Dict[str, str] = {}
    prop_dict: Dict[str, str] = {}

    # Extract inline parenthesized yields, e.g. " (78% yield)" or " (85%)"
    m_yield = re.search(r"\(\s*(\d+(?:\.\d+)?%?(?:\s*yield)?)\s*\)", body, re.IGNORECASE)
    if m_yield:
        prop_dict["Yield"] = m_yield.group(1).strip()
        body = body[:m_yield.start()] + body[m_yield.end():]

    tokens = re.split(r"[,;]\s*(?=[A-Za-z0-9_¹₁²₂³₃⁴₄⁵₅⁶₆⁷₇⁸₈]+\s*=)", body)
    for tok in tokens:
        tok = tok.strip()
        if not tok or "=" not in tok:
            continue
        parts = [p.strip() for p in tok.split("=") if p.strip()]
        if len(parts) >= 2:
            val = parts[-1].rstrip(";,")
            val = re.sub(r"\s*\([0-9]+%?\)$", "", val)
            if val.lower() not in EMPTY_SUBSTITUENT_VALUES:
                for k in parts[:-1]:
                    k_clean = k.strip()
                    k_low = k_clean.lower()
                    if k_low in NON_R_COLUMN_KEYWORDS or any(kw in k_low for kw in ("ic50", "ec50", "ki", "kd", "yield", "mp", "purity")):
                        prop_dict[k_clean] = val
                    elif R_SYMBOL_PATTERN.match(k_clean) or k_low in ("r", "x", "y", "z", "w", "n", "m"):
                        norm_k = _normalize_symbol(k_clean)
                        r_dict[norm_k] = val
                    else:
                        prop_dict[k_clean] = val
    return r_dict, prop_dict


def parse_footnote_text(
    text: str,
    expected_r_symbols: Optional[List[str]] = None,
    scaffold_cxsmiles: Optional[str] = None,
) -> SubstituentExtractionResult:
    """Parse text / footnote blocks into structured compound entries."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return SubstituentExtractionResult()

    entries: List[SubstituentTableEntry] = []
    detected_r: List[str] = []
    detected_props: List[str] = []
    auto_id_counter = 1

    for line in lines:
        for sub, norm in SUBSCRIPT_MAP.items():
            line = line.replace(sub, norm)

        # Pattern 1: Direct single variable assignment without compound ID: "R = 4-F"
        m_direct = re.match(r"^([RrXxYyZzWw]\d*)\s*=\s*(.+)$", line)
        if m_direct and not any(kw in line for kw in (":", ";")) and len(line) < 60:
            rk = _normalize_symbol(m_direct.group(1))
            rv = m_direct.group(2).strip().rstrip(";,")
            if rk not in detected_r:
                detected_r.append(rk)
            entries.append(SubstituentTableEntry(compound_id=f"cpd_{auto_id_counter}", r_groups={rk: rv}))
            auto_id_counter += 1
            continue

        # Split multiple compound clauses on a single line
        clauses = re.split(r";\s*(?=[0-9A-Za-z_-]+:)\s*|\s+(?=[0-9]+[a-zA-Z]?:\s*)", line)
        if len(clauses) == 1 and not re.search(r"[:;]", line):
            items = re.findall(r"([0-9a-zA-Z_-]+)\s*[,:]\s*([A-Za-z0-9_]+\s*=\s*[^,;]+)", line)
            if len(items) >= 2:
                clauses = [f"{item_id}: {item_body}" for item_id, item_body in items]

        for clause in clauses:
            clause = clause.strip()
            if not clause:
                continue

            cid = ""
            body = ""

            # Pattern A: Colon or Semicolon separator: "ID: body"
            m_sep = re.match(r"^(?:\([0-9]+\)\s*)?([^:;]+?)\s*[:;]\s*(.*)$", clause)
            if m_sep:
                cid = _clean_id(m_sep.group(1))
                body = m_sep.group(2).strip()

            # Pattern B: Space-separated ID before R-assignment, e.g. "14 R1=H"
            elif re.search(r"=\s*", clause):
                m_space = re.match(r"^(?:\([0-9]+\)\s*)?([A-Za-z0-9_\s()-]+?)\s+([A-Za-z0-9_¹₁²₂]+)\s*=\s*(.*)$", clause)
                if m_space and not m_space.group(1).startswith("="):
                    candidate_id = _clean_id(m_space.group(1))
                    if candidate_id and not any(op in candidate_id for op in ("=", "<", ">")):
                        cid = candidate_id
                        body = f"{m_space.group(2)}={m_space.group(3)}"

            # Pattern C: Comma separator: "16a, R3 = H" or "ZL55, from M20a, R1 = Me"
            if not cid and "," in clause and "=" in clause:
                m_comma = re.match(r"^([A-Za-z0-9_-]+)\s*,\s*(?:from\s+[^,]+,\s*)?(.*)$", clause)
                if m_comma:
                    cid = _clean_id(m_comma.group(1))
                    body = m_comma.group(2).strip()

            if not cid or not body:
                continue

            r_dict, prop_dict = _parse_assignments_in_body(body)
            if not r_dict and not prop_dict:
                continue

            if "R" in r_dict and expected_r_symbols:
                if len(expected_r_symbols) == 1 and expected_r_symbols[0] != "R":
                    r_dict[expected_r_symbols[0]] = r_dict.pop("R")
                elif "R1" in [s.upper() for s in expected_r_symbols]:
                    r_dict["R1"] = r_dict.pop("R")

            for k in r_dict.keys():
                if k not in detected_r:
                    detected_r.append(k)

            for pk in prop_dict.keys():
                if pk not in detected_props:
                    detected_props.append(pk)

            for expanded_id in _expand_id_range(cid):
                entries.append(
                    SubstituentTableEntry(
                        compound_id=expanded_id,
                        r_groups=dict(r_dict),
                        properties=dict(prop_dict),
                    )
                )

    return SubstituentExtractionResult(
        entries=entries,
        r_groups_detected=detected_r,
        properties_detected=detected_props,
        scaffold_context=scaffold_cxsmiles,
    )
