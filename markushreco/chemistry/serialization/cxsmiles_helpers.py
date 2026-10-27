# -*- coding: utf-8 -*-
"""
Helper utilities for CXSMILES generation, formula parsing, and superatom expansion.
Decoupled from convert2cxsmiles.py to respect file length limits (<300 lines).
"""

from __future__ import annotations
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from rdkit import Chem
from rdkit.Chem import GetPeriodicTable

from markushreco.chemistry.substituents.chemistry import (
    RGROUP_SYMBOLS,
    ABBREVIATIONS,
    _expand_carbon,
    _parse_formula,
    _condensed_formula_list_to_smiles,
)

logger = logging.getLogger(__name__)

_periodic_table = GetPeriodicTable()

from markushreco.core.constants import (
    MARKUSH_VARIABLE_LETTERS as _RGROUP_VARIABLE_BASES,
    is_markush_rgroup_label as _core_is_markush_rgroup_label,
)
from markushreco.core.constants.elements import ELEMENT_SYMBOLS, PRUNED_ELEMENT_SYMBOLS

_MARKUSH_FORCED_RLABEL = {"B", "*"}
_COMMON_SINGLE_ATOMS = PRUNED_ELEMENT_SYMBOLS


_RE_AUTO_FIX_CLOSE = re.compile(r'^([A-Za-z0-9\*\+]+)\)([a-zA-Z0-9]*)$')
_RE_AUTO_FIX_OPEN = re.compile(r'^\(([A-Za-z0-9\*\+]+)([a-zA-Z0-9]+)$')
_RE_ATOM_ION = re.compile(r'^([A-Z][a-z]?)(?:H\d*)?[+\-]?\d*[+\-]?\d*$')
_RE_REPEAT_PREFIX = re.compile(r'^([a-zA-Z0-9]+)\((.+)\)$')
_RE_REPEAT_PAREN = re.compile(r'^\((.+)\)(.+)$')
_RE_REPEAT_BRACKET = re.compile(r'^\[(.+)\](.+)$')
_RE_TOKEN_FINDALL = re.compile(r'[A-Z][a-z0-9]*')
_RE_TRAILING_ONE = re.compile(r'[A-Za-z]1(?!\d)')


def auto_fix_brackets(s: str) -> str:
    """Autocompletes missing bracket pairs (e.g. CH2)x -> (CH2)x, CH2) -> (CH2))."""
    if not s:
        return s
    raw = str(s).strip()
    if ')' not in raw and '(' not in raw:
        return s
    is_bracketed = raw.startswith('[') and raw.endswith(']')
    inner = raw[1:-1].strip() if is_bracketed else raw

    m = _RE_AUTO_FIX_CLOSE.match(inner)
    if m:
        inner = f"({m.group(1)}){m.group(2)}"
    else:
        m2 = _RE_AUTO_FIX_OPEN.match(inner)
        if m2 and not inner.endswith(')'):
            inner = f"({m2.group(1)}){m2.group(2)}"

    return f"[{inner}]" if is_bracketed else inner


def _is_markush_rgroup_label(symbol: str) -> bool:
    """Determine if symbol represents a Markush R-group label (written to |$...$| region)."""
    if not symbol:
        return False
    s = str(symbol).strip()
    if s in _MARKUSH_FORCED_RLABEL or s in ('[*]', '*'):
        return True
    return _core_is_markush_rgroup_label(s)


def _contains_rgroup(symbol: str) -> bool:
    """Detect whether an R-group tag is embedded within symbol (e.g. OR1, NR2, SR, R1O)."""
    if not symbol:
        return False
    tokens = _RE_TOKEN_FINDALL.findall(str(symbol))
    for token in tokens:
        if _is_markush_rgroup_label(token):
            return True
    return False


def _normalize_atom_symbol(raw_symbol: Any) -> str:
    """Normalize atom symbol: strip brackets, rewrite 1*/2* notation to R1/R2."""
    if raw_symbol is None:
        return ""
    s = str(raw_symbol).strip()
    if s.startswith('[') and s.endswith(']'):
        s = s[1:-1]
    if s.endswith('*') and s[:-1].isdigit():
        s = "R" + s[:-1]
    return s


def _is_valid_atom_token(token: str) -> bool:
    """Determine if a single token is a valid element symbol or known chemical abbreviation."""
    if not token or not isinstance(token, str):
        return False
    if token in ABBREVIATIONS:
        return True
    try:
        return _periodic_table.GetAtomicNumber(token) > 0
    except Exception:
        return False


def _validate_formula_list(formula_list: Any) -> Tuple[bool, List[str]]:
    """Recursively validate whether all leaf tokens in formula_list are valid chemical entities."""
    invalid = []

    def _recurse(item):
        if isinstance(item, list):
            for sub in item:
                _recurse(sub)
        elif isinstance(item, str):
            if not _is_valid_atom_token(item):
                invalid.append(item)

    _recurse(formula_list)
    return len(invalid) == 0, invalid


def is_unresolvable_or_rgroup(symbol: str) -> bool:
    """Determine whether atom_symbol should yield to OCR result for re-parsing."""
    raw = str(symbol).strip() if symbol else ""
    s = _normalize_atom_symbol(symbol)
    if not s:
        return True
    if _is_markush_rgroup_label(s):
        return True
    if s == "*":
        return True
    if raw.startswith('[') and raw.endswith(']'):
        inner = raw[1:-1].strip()
        if inner and inner not in _COMMON_SINGLE_ATOMS:
            m = _RE_ATOM_ION.match(inner)
            if not (m and m.group(1) in _COMMON_SINGLE_ATOMS):
                return True
    try:
        if s in ABBREVIATIONS:
            return False
        if len(s) <= 20:
            formula_list = _expand_carbon(_parse_formula(s))
            if formula_list:
                is_valid, _ = _validate_formula_list(formula_list)
                if is_valid:
                    _, _, _, success = _condensed_formula_list_to_smiles(
                        formula_list, 1, None,
                    )
                    if success:
                        return False
    except Exception as e:
        logger.debug("is_unresolvable_or_rgroup parse failed for '%s': %s", s, e)
    return True


def _parse_superatom_repeat_variation(raw_symbol: Any) -> Optional[Tuple[str, str]]:
    """Check if atom symbol is a repeating superatom group, e.g. [(CH2)m] -> ('CH2', 'm')."""
    raw = str(raw_symbol).strip()
    is_bracketed = raw.startswith('[') and raw.endswith(']')
    inner = raw[1:-1].strip() if is_bracketed else raw
    inner = auto_fix_brackets(inner)

    if ')' not in inner and ']' not in inner:
        return None

    m_prefix = _RE_REPEAT_PREFIX.match(inner)
    if m_prefix:
        subscript = m_prefix.group(1).strip().lower()
        content = m_prefix.group(2).strip()
        if content and subscript:
            if not subscript.isdigit() or _is_markush_rgroup_label(content) or content.upper() in ('CH2', 'CH2CH2', 'CF2'):
                return content, subscript

    m = _RE_REPEAT_PAREN.match(inner)
    if m:
        content = m.group(1).strip()
        subscript = m.group(2).strip().lower()
        if content and subscript:
            if not subscript.isdigit() or _is_markush_rgroup_label(content) or content.upper() in ('CH2', 'CH2CH2', 'CF2'):
                return content, subscript

    m = _RE_REPEAT_BRACKET.match(inner)
    if m:
        content = m.group(1).strip()
        subscript = m.group(2).strip().lower()
        if content and subscript:
            if not subscript.isdigit() or _is_markush_rgroup_label(content) or content.upper() in ('CH2', 'CH2CH2', 'CF2'):
                return content, subscript

    return None


def _try_expand_formula(symbol: str) -> Optional[str]:
    """Expand formula/abbreviation into SMILES; returns None on failure.
    Core formula expansion constraint:
    In chemical formulas, stoichiometric subscripts are >= 2 (e.g. H2O, CH3, C2H5).
    Isolated single atoms never take subscript 1 in formulas (no P1, C1, O1);
    A trailing digit 1 (P1, OP1, R1, Z1) is an entity locant/label, never a stoichiometry multiplier.
    """
    if not symbol:
        return None
    if _RE_TRAILING_ONE.search(symbol):
        return None
    try:
        if symbol in ABBREVIATIONS:
            return ABBREVIATIONS[symbol].smiles
        if len(symbol) <= 20:
            formula_list = _expand_carbon(_parse_formula(symbol))
            if formula_list:
                is_valid, _ = _validate_formula_list(formula_list)
                if not is_valid:
                    return None
            smi, _, _, success = _condensed_formula_list_to_smiles(formula_list, 1, None)
            if success:
                return smi
    except (ValueError, TypeError, IndexError) as e:
        logger.debug("Condensed formula conversion failed for formula_list %r: %s", formula_list, e)
    except Exception as e:
        logger.debug("Unexpected error during formula to smiles conversion: %s", e)
    return None


def _add_fragment_to_mol(
    mol: Chem.RWMol,
    expanded_smi: str,
    orig_idx: int,
    orig_to_main_idx: Dict[int, int],
    orig_to_all_idx: Dict[int, List[int]],
) -> Tuple[List[int], bool]:
    """Expand SMILES fragment and append to RDKit RWMol instance."""
    frag = Chem.MolFromSmiles(expanded_smi)
    if not frag:
        return [], False

    dummy_indices = [atm.GetIdx() for atm in frag.GetAtoms() if
                     atm.GetSymbol() == '*' or atm.GetAtomicNum() == 0]
    attachment_idx = 0
    if dummy_indices:
        neighbors = frag.GetAtomWithIdx(dummy_indices[0]).GetNeighbors()
        if neighbors:
            attachment_idx = neighbors[0].GetIdx()

    frag_to_new = {}
    all_new = []
    main_new = -1

    for atm in frag.GetAtoms():
        if atm.GetIdx() in dummy_indices:
            continue
        new_atm = Chem.Atom(atm.GetAtomicNum())
        new_atm.SetFormalCharge(atm.GetFormalCharge())
        new_atm.SetIsotope(atm.GetIsotope())
        new_atm.SetIsAromatic(atm.GetIsAromatic())
        new_atm.SetIntProp("orig_idx", orig_idx)
        new_idx = mol.AddAtom(new_atm)
        frag_to_new[atm.GetIdx()] = new_idx
        all_new.append(new_idx)
        if atm.GetIdx() == attachment_idx:
            main_new = new_idx

    if main_new == -1 and all_new:
        main_new = all_new[0]

    if main_new == -1:
        return [], False

    for b_frag in frag.GetBonds():
        u_f = b_frag.GetBeginAtomIdx()
        v_f = b_frag.GetEndAtomIdx()
        if u_f in dummy_indices or v_f in dummy_indices:
            continue
        mol.AddBond(frag_to_new[u_f], frag_to_new[v_f], b_frag.GetBondType())

    orig_to_main_idx[orig_idx] = main_new
    orig_to_all_idx[orig_idx] = all_new
    return all_new, True
