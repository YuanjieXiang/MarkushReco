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

_MARKUSH_FORCED_RLABEL = {"B", "*"}
_RGROUP_VARIABLE_BASES = {'A', 'B', 'E', 'Q', 'R', 'V', 'W', 'X', 'Y', 'Z', 'L'}

from markushreco.core.constants.elements import ELEMENT_SYMBOLS

_COMMON_SINGLE_ATOMS = ELEMENT_SYMBOLS


def auto_fix_brackets(s: str) -> str:
    """自动补全缺失的单侧括号 (例如 CH2)x -> (CH2)x, CH2) -> (CH2), (CH2x -> (CH2)x)。"""
    if not s:
        return s
    raw = str(s).strip()
    is_bracketed = raw.startswith('[') and raw.endswith(']')
    inner = raw[1:-1].strip() if is_bracketed else raw

    m = re.match(r'^([A-Za-z0-9\*\+]+)\)([a-zA-Z0-9]*)$', inner)
    if m:
        inner = f"({m.group(1)}){m.group(2)}"
    else:
        m2 = re.match(r'^\(([A-Za-z0-9\*\+]+)([a-zA-Z0-9]+)$', inner)
        if m2 and not inner.endswith(')'):
            inner = f"({m2.group(1)}){m2.group(2)}"

    return f"[{inner}]" if is_bracketed else inner


def _is_markush_rgroup_label(symbol: str) -> bool:
    """判断 symbol 是否应当作 Markush R 基团标签处理 (写入 |$...$| 区, 而非 SMILES 骨架)。"""
    if not symbol:
        return False
    s = str(symbol).strip()
    if s.startswith('[') and s.endswith(']'):
        s = s[1:-1].strip()
    if s in RGROUP_SYMBOLS:
        return True
    if s in _MARKUSH_FORCED_RLABEL:
        return True
    if s.startswith(('R', 'r')):
        rest = s[1:].replace("'", "").replace("*", "")
        if not rest or rest.isalnum():
            return True
    if s and s[0] in _RGROUP_VARIABLE_BASES:
        rest = s[1:].replace("'", "").replace("*", "")
        if not rest or rest.isdigit():
            return True
    return False


def _contains_rgroup(symbol: str) -> bool:
    """检测 symbol 中是否嵌入了 R 基团标记 (如 OR1, NR2, SR, R1O, CH2R1a 等)。"""
    if not symbol:
        return False
    tokens = re.findall(r'[A-Z][a-z0-9]*', str(symbol))
    for token in tokens:
        if _is_markush_rgroup_label(token):
            return True
    return False


def _normalize_atom_symbol(raw_symbol: Any) -> str:
    """对原子符号做规范化：脱方括号、把 1*/2* 形式改写成 R1/R2。"""
    if raw_symbol is None:
        return ""
    s = str(raw_symbol).strip()
    if s.startswith('[') and s.endswith(']'):
        s = s[1:-1]
    if s.endswith('*') and s[:-1].isdigit():
        s = "R" + s[:-1]
    return s


def _is_valid_atom_token(token: str) -> bool:
    """判断单个 token 是否为合法元素符号或已知缩写。"""
    if not token or not isinstance(token, str):
        return False
    if token in ABBREVIATIONS:
        return True
    try:
        return _periodic_table.GetAtomicNumber(token) > 0
    except Exception:
        return False


def _validate_formula_list(formula_list: Any) -> Tuple[bool, List[str]]:
    """递归校验 formula_list 中所有叶子 token 是否合法。"""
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
    """判断 atom_symbol 是否应让位给 OCR 结果重新解析。"""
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
            m = re.match(r'^([A-Z][a-z]?)(?:H\d*)?[+\-]?\d*[+\-]?\d*$', inner)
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
    """检查原子符号是否为内含重复变异基团的超原子，例如 [(CH2)m] -> ('CH2', 'm')。"""
    raw = str(raw_symbol).strip()
    is_bracketed = raw.startswith('[') and raw.endswith(']')
    inner = raw[1:-1].strip() if is_bracketed else raw
    inner = auto_fix_brackets(inner)

    m_prefix = re.match(r'^([a-zA-Z0-9]+)\((.+)\)$', inner)
    if m_prefix and not m_prefix.group(1).isdigit():
        subscript = m_prefix.group(1).strip().lower()
        content = m_prefix.group(2).strip()
        if content and subscript:
            return content, subscript

    m = re.match(r'^\((.+)\)(.+)$', inner)
    if m:
        content = m.group(1).strip()
        subscript = m.group(2).strip().lower()
        if content and subscript and not subscript.isdigit():
            return content, subscript

    m = re.match(r'^\[(.+)\](.+)$', inner)
    if m:
        content = m.group(1).strip()
        subscript = m.group(2).strip().lower()
        if content and subscript and not subscript.isdigit():
            return content, subscript

    return None


def _try_expand_formula(symbol: str) -> Optional[str]:
    """将公式/缩写展开为 SMILES，失败返回 None。"""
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
    except Exception:
        pass
    return None


def _add_fragment_to_mol(
    mol: Chem.RWMol,
    expanded_smi: str,
    orig_idx: int,
    orig_to_main_idx: Dict[int, int],
    orig_to_all_idx: Dict[int, List[int]],
) -> Tuple[List[int], bool]:
    """将 SMILES 片段展开并添加到 RDKit RWMol 中。"""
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
