# -*- coding: utf-8 -*-
"""Deterministic rule-based extraction for chemical text lines, labels, and footnotes."""

import re
from typing import Dict, List, Optional, Set, Tuple

from markushreco.substituent_extraction.rules.patterns import (
    EMPTY_SUBSTITUENT_VALUES,
    NON_R_COLUMN_KEYWORDS,
    R_SYMBOL_PATTERN,
    SUBSCRIPT_MAP,
    clean_citation_suffix,
    clean_property_key,
    is_assay_or_property_key,
    normalize_subscripts,
)
from markushreco.substituent_extraction.schemas import (
    SubstituentExtractionResult,
    SubstituentTableEntry,
    _expand_id_range,
)

_RE_CLEAN_ID_PREFIX = re.compile(r"^\(?[0-9]+\)[\s.:]+")
_RE_CLEAN_ID_SUFFIX = re.compile(r"\s*\([^)]*\)$")
_RE_YIELD = re.compile(r"\(\s*(\d+(?:\.\d+)?\s*%\s*(?:yield)?|\d+(?:\.\d+)?\s*yield)\s*\)", re.IGNORECASE)
_RE_DIRECT_ASSIGN = re.compile(r"^([RrXxYyZzWw]\d*)\s*=\s*(.+)$")
_RE_CLAUSE_SPLIT = re.compile(r";\s*|\s+(?=[0-9]+[a-zA-Z]?:\s*)")
_RE_COMMA_SPLIT = re.compile(r"(?<!\d),\s*|,(?!\d)\s*")



def _normalize_symbol(sym: str) -> str:
    """Normalize variable symbol (e.g. R¹ -> R1, r2 -> R2, x -> X, keeping n/m lowercase)."""
    s = normalize_subscripts(sym.strip())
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
    s = _RE_CLEAN_ID_PREFIX.sub("", s).strip()
    s = _RE_CLEAN_ID_SUFFIX.sub("", s).strip()
    return s.rstrip(";,.: ")


def _clean_val(v: str) -> str:
    """Clean value string, repairing frequent chemical OCR typos (e.g. CI -> Cl)."""
    val = v.strip().rstrip(";,")
    if val == "CI":
        val = "Cl"
    return val


def _is_r_symbol(key: str, expected_r: Optional[List[str]] = None) -> bool:
    """Determine if a key represents an R-group or Markush variable symbol."""
    k = key.strip()
    if expected_r and k.upper() in [x.upper() for x in expected_r]:
        return True
    kl = k.lower()
    return bool(R_SYMBOL_PATTERN.match(k) or kl in ("r", "x", "y", "z", "w", "n", "m", "ar"))


def _parse_multi_assignment(item: str, expected_r: Optional[List[str]] = None) -> List[Tuple[str, str, str]]:
    """Parse an assignment token or chained assignment (e.g. 'R1 = R2 = H', 'cAMP EC50 = 7.1 nM', 'cAMP EC50: 33 nM').
    Returns a list of (kind, key, val) where kind is 'r' or 'prop'.
    """
    s = item.strip()
    if not s:
        return []

    # Check for '=' first: handles chained equality (R1 = R2 = H) and single assignment
    if "=" in s:
        parts = [p.strip() for p in s.split("=") if p.strip()]
        if len(parts) >= 2:
            val = _clean_val(parts[-1])
            if val.lower() in EMPTY_SUBSTITUENT_VALUES:
                return []
            results: List[Tuple[str, str, str]] = []
            for k in parts[:-1]:
                k_clean = k.strip()
                if _is_r_symbol(k_clean, expected_r):
                    results.append(("r", _normalize_symbol(k_clean), val))
                elif is_assay_or_property_key(k_clean):
                    results.append(("prop", clean_property_key(k_clean), val))
                else:
                    last_tok = k_clean.split()[-1]
                    if _is_r_symbol(last_tok, expected_r):
                        results.append(("r", _normalize_symbol(last_tok), val))
                    else:
                        results.append(("prop", clean_property_key(k_clean), val))
            return results

    # Check for ':' indicator (e.g. 'cAMP EC50: 33 nM')
    if ":" in s:
        parts = s.split(":", 1)
        k_cand = parts[0].strip()
        v_cand = _clean_val(parts[1])
        if is_assay_or_property_key(k_cand) or any(u in parts[1] for u in ("nM", "μM", "uM", "mM", "%", "mg", "Inactive", "active")):
            if v_cand.lower() not in EMPTY_SUBSTITUENT_VALUES:
                return [("prop", clean_property_key(k_cand), v_cand)]

    return []


def _parse_assignments_in_body(body: str) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Backward compatibility helper: parse assignments into (r_dict, prop_dict)."""
    r_dict: Dict[str, str] = {}
    prop_dict: Dict[str, str] = {}
    m_yield = _RE_YIELD.search(body)
    if m_yield:
        prop_dict["Yield"] = m_yield.group(1).strip()
        body = body[:m_yield.start()] + body[m_yield.end():]
    for sc in body.split(","):
        for kind, k, v in _parse_multi_assignment(sc.strip()):
            if kind == "r":
                r_dict[k] = v
            else:
                prop_dict[k] = v
    return r_dict, prop_dict


def parse_footnote_text(
    text: str,
    expected_r_symbols: Optional[List[str]] = None,
    scaffold_cxsmiles: Optional[str] = None,
) -> SubstituentExtractionResult:
    """Parse text / footnote blocks into structured compound entries with multi-compound lifecycle."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return SubstituentExtractionResult()

    entries: List[SubstituentTableEntry] = []
    detected_r: List[str] = []
    detected_props: List[str] = []

    current_id: Optional[str] = None
    current_alias: Optional[str] = None
    current_r: Dict[str, str] = {}
    current_prop: Dict[str, str] = {}
    auto_id_counter = 1

    def _flush_current():
        nonlocal current_id, current_alias, current_r, current_prop, auto_id_counter
        has_content = bool(current_r or current_prop)
        has_valid_id = bool(
            current_id
            and len(current_id) <= 35
            and not any(w in current_id.lower() for w in ("paragraph", "descriptive", "synthesis", "without", "chemical", "mixture", "isolated"))
        )
        if has_content or (current_id and has_valid_id and (re.match(r"^[0-9]+[a-zA-Z]?$", current_id) or " " not in current_id)):
            cid = current_id or f"cpd_{auto_id_counter}"
            if not current_id:
                auto_id_counter += 1
            props = dict(current_prop)
            if current_alias and "alias" not in props:
                props["alias"] = current_alias
            for exp_id in _expand_id_range(cid):
                entries.append(
                    SubstituentTableEntry(
                        compound_id=exp_id,
                        r_groups=dict(current_r),
                        properties=props,
                    )
                )
        current_id = None
        current_alias = None
        current_r = {}
        current_prop = {}

    for line in lines:
        line = normalize_subscripts(line)

        # Pattern 0: Direct single variable assignment without compound ID: "R = 4-F"
        m_direct = _RE_DIRECT_ASSIGN.match(line)
        if m_direct and not any(kw in line for kw in (":", ";")) and len(line) < 60:
            rk = _normalize_symbol(m_direct.group(1))
            rv = _clean_val(m_direct.group(2))
            _flush_current()
            entries.append(SubstituentTableEntry(compound_id=f"cpd_{auto_id_counter}", r_groups={rk: rv}))
            if rk not in detected_r:
                detected_r.append(rk)
            auto_id_counter += 1
            continue

        # Split line by primary clause delimiters
        clauses = [c.strip() for c in _RE_CLAUSE_SPLIT.split(line) if c.strip()]
        for clause in clauses:
            # Check for colon prefix compound ID e.g. "12: R1=H, R2=Me" or "(1) albubactin A: ..."
            m_colon_id = re.match(r"^(?:\([0-9]+\)\s*)?([A-Za-z0-9_\s()-]+?)\s*:\s*(.+)$", clause)
            if m_colon_id and not is_assay_or_property_key(m_colon_id.group(1)):
                _flush_current()
                current_id = _clean_id(m_colon_id.group(1))
                clause = m_colon_id.group(2).strip()

            m_yield = _RE_YIELD.search(clause)
            if m_yield:
                current_prop["Yield"] = m_yield.group(1).strip()
                if "Yield" not in detected_props:
                    detected_props.append("Yield")
                clause = clause[:m_yield.start()] + clause[m_yield.end():]

            # Split clause by comma (without splitting numeric locants like 2,6-Cl)
            sub_chunks = [sc.strip() for sc in _RE_COMMA_SPLIT.split(clause) if sc.strip()]
            first_chunk = sub_chunks[0] if sub_chunks else ""
            assigns = _parse_multi_assignment(first_chunk, expected_r_symbols)

            if not assigns:
                if "=" in first_chunk:
                    # Fallback space split only when multiple unseparated assignments occur
                    space_parts = first_chunk.split()
                    lead_id = space_parts[0]
                    if not any(c in lead_id for c in ("=", ":", "<", ">")):
                        _flush_current()
                        current_id = _clean_id(lead_id)
                        rest_str = " ".join(space_parts[1:])
                        for tok in re.findall(r"([A-Za-z0-9_¹₁²₂]+)\s*=\s*([^=\s]+(?:\s+[^=\s]+)*)", rest_str):
                            for as_res in _parse_multi_assignment(f"{tok[0]}={tok[1]}", expected_r_symbols):
                                if as_res[0] == "r":
                                    current_r[as_res[1]] = as_res[2]
                                    if as_res[1] not in detected_r:
                                        detected_r.append(as_res[1])
                                else:
                                    current_prop[as_res[1]] = as_res[2]
                                    if as_res[1] not in detected_props:
                                        detected_props.append(as_res[1])
                    sub_chunks = sub_chunks[1:]
                else:
                    cand_id = _clean_id(first_chunk)
                    is_new_compound = False
                    if not current_id:
                        is_new_compound = True
                    elif current_r or current_prop:
                        is_new_compound = True
                    elif current_id.isdigit() and cand_id.isdigit():
                        is_new_compound = True
                    elif any(c.startswith("R") or "=" in c for c in sub_chunks[1:]):
                        is_new_compound = True

                    if is_new_compound:
                        if current_id or current_r or current_prop:
                            _flush_current()
                        current_id = cand_id
                    elif not current_alias and cand_id != current_id:
                        current_alias = clean_citation_suffix(cand_id)
                    sub_chunks = sub_chunks[1:]
            else:
                for as_res in assigns:
                    if as_res[0] == "r":
                        current_r[as_res[1]] = as_res[2]
                        if as_res[1] not in detected_r:
                            detected_r.append(as_res[1])
                    else:
                        current_prop[as_res[1]] = as_res[2]
                        if as_res[1] not in detected_props:
                            detected_props.append(as_res[1])
                sub_chunks = sub_chunks[1:]

            for sc in sub_chunks:
                sc_assigns = _parse_multi_assignment(sc, expected_r_symbols)
                if sc_assigns:
                    for as_res in sc_assigns:
                        if as_res[0] == "r":
                            current_r[as_res[1]] = as_res[2]
                            if as_res[1] not in detected_r:
                                detected_r.append(as_res[1])
                        else:
                            current_prop[as_res[1]] = as_res[2]
                            if as_res[1] not in detected_props:
                                detected_props.append(as_res[1])
                else:
                    clean_note = _clean_id(sc)
                    if clean_note and not current_alias:
                        current_alias = clean_citation_suffix(clean_note)

    _flush_current()

    if expected_r_symbols:
        for ent in entries:
            if "R" in ent.r_groups:
                if len(expected_r_symbols) == 1 and expected_r_symbols[0] != "R":
                    ent.r_groups[expected_r_symbols[0]] = ent.r_groups.pop("R")
                elif "R1" in [s.upper() for s in expected_r_symbols]:
                    ent.r_groups["R1"] = ent.r_groups.pop("R")

    return SubstituentExtractionResult(
        entries=entries,
        r_groups_detected=detected_r,
        properties_detected=detected_props,
        scaffold_context=scaffold_cxsmiles,
    )
