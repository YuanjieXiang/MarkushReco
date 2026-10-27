# -*- coding: utf-8 -*-
"""Chemical formula parsing and condensed formula graph conversion for MarkushReco.

Self-contained cheminformatics routines for parsing condensed substituent formulas,
expanding carbon chains, resolving chemical shorthand substitutions, and constructing
SMILES representations with valence checks.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple, Union

from .constant import (
    ABBREVIATIONS,
    RGROUP_SYMBOLS,
    SUBSCRIPTS,
    VALENCES,
)


def build_formula_regex(abbreviation_keys: Optional[List[str]] = None) -> re.Pattern:
    """Build a regex pattern for formula tokenization, sorting abbreviations by length descending

    to avoid prefix truncation (e.g. matching 'COOH' before 'CO', 'OEt' before 'O').
    """
    abbr_keys = list(abbreviation_keys or ABBREVIATIONS.keys())
    # Sort descending by length so longer abbreviations match first
    sorted_abbrs = sorted(abbr_keys, key=len, reverse=True)
    abbr_pattern = '|'.join(map(re.escape, sorted_abbrs)) if sorted_abbrs else ''

    patterns = []
    if abbr_pattern:
        patterns.append(abbr_pattern)
    patterns.extend([r'R[0-9]*', r'[A-Z][a-z]+', r'[A-Z]', r'[0-9]+', r'[\(\)]'])
    return re.compile('(' + '|'.join(patterns) + ')')


_DEFAULT_FORMULA_REGEX: Optional[re.Pattern] = None


def _get_default_formula_regex() -> re.Pattern:
    global _DEFAULT_FORMULA_REGEX
    if _DEFAULT_FORMULA_REGEX is None:
        _DEFAULT_FORMULA_REGEX = build_formula_regex()
    return _DEFAULT_FORMULA_REGEX


def __getattr__(name: str):
    if name == "DEFAULT_FORMULA_REGEX":
        return _get_default_formula_regex()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# Subscript character translation table
_SUBSCRIPT_TRANS = str.maketrans(SUBSCRIPTS)

# Fast greedy prefix-hash tokenizer structures for formula parsing
_ABBR_SET: set[str] = set(ABBREVIATIONS.keys())
_MAX_ABBR_LEN: int = max(len(k) for k in _ABBR_SET) if _ABBR_SET else 0

_ABBR_LENGTHS_BY_CHAR: Dict[str, Tuple[int, ...]] = {}
for _k in _ABBR_SET:
    _ABBR_LENGTHS_BY_CHAR.setdefault(_k[0], set()).add(len(_k))
_ABBR_LENGTHS_BY_CHAR = {
    _c: tuple(sorted(_lens, reverse=True))
    for _c, _lens in _ABBR_LENGTHS_BY_CHAR.items()
}


def tokenize_formula(formula: str) -> List[str]:
    """Tokenize condensed chemical formula using greedy prefix-hash matching.

    Performs O(1) prefix lookup against known chemical abbreviations, R-group symbols,
    standard element symbols, numbers, and structural parentheses.
    """
    if not formula:
        return []

    if not formula.isascii():
        formula = formula.translate(_SUBSCRIPT_TRANS)

    tokens: List[str] = []
    n = len(formula)
    i = 0
    while i < n:
        ch = formula[i]

        # 1. Greedy longest match in chemical abbreviations
        matched = False
        lens = _ABBR_LENGTHS_BY_CHAR.get(ch)
        if lens is not None:
            remaining = n - i
            for l in lens:
                if l <= remaining:
                    candidate = formula[i : i + l]
                    if candidate in _ABBR_SET:
                        tokens.append(candidate)
                        i += l
                        matched = True
                        break
        if matched:
            continue

        # 2. R variable token (R[0-9]*)
        if ch == 'R':
            j = i + 1
            while j < n and formula[j].isdigit():
                j += 1
            tokens.append(formula[i:j])
            i = j
            continue

        # 3. Element tokens ([A-Z][a-z]+ or [A-Z])
        if 'A' <= ch <= 'Z':
            if i + 1 < n and formula[i + 1].islower():
                j = i + 2
                while j < n and formula[j].islower():
                    j += 1
                tokens.append(formula[i:j])
                i = j
            else:
                tokens.append(ch)
                i += 1
            continue

        # 4. Digits token ([0-9]+)
        if ch.isdigit():
            j = i + 1
            while j < n and formula[j].isdigit():
                j += 1
            tokens.append(formula[i:j])
            i = j
            continue

        # 5. Parentheses
        if ch in '()':
            tokens.append(ch)
            i += 1
            continue

        # 6. Skip non-alphanumeric or unhandled characters
        i += 1

    return tokens


def _parse_formula(formula: str, regex: Optional[re.Pattern] = None) -> List[Tuple[Union[str, list], int]]:
    """Parse condensed formula into a structured list of pairs `(elt, num)`

    where `num` is the subscript/multiplicity of the atom or nested condensed formula `elt`.

    Supports arbitrary nested parentheses, e.g.:
        "C2H4O"           -> [('C', 2), ('H', 4), ('O', 1)]
        "CH(CH3)2"        -> [('C', 1), ('H', 1), ([('C', 1), ('H', 3)], 2)]
        "CH2(CH(CH3)2)2"  -> [('C', 1), ('H', 2), ([('C', 1), ('H', 1), ([('C', 1), ('H', 3)], 2)], 2)]
    """
    if not formula:
        return []

    # 1. Normalize unicode subscript digits (e.g., ₂ -> 2, ₃ -> 3)
    clean_formula = formula.translate(_SUBSCRIPT_TRANS) if not formula.isascii() else formula

    if regex is not None:
        tokens = regex.findall(clean_formula)
    else:
        tokens = tokenize_formula(clean_formula)

    if not tokens:
        return []

    # 2. Stack-based matching for nested parenthesized groups
    stack: List[List[Tuple[Union[str, list], int]]] = [[]]
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok == '(':
            stack.append([])
            i += 1
        elif tok == ')':
            if len(stack) > 1:
                nested = stack.pop()
                num = 1
                if i + 1 < n and tokens[i + 1].isdigit():
                    num = int(tokens[i + 1])
                    i += 1
                stack[-1].append((nested, num))
            i += 1
        else:
            elt = tok
            num = 1
            if i + 1 < n and tokens[i + 1].isdigit():
                num = int(tokens[i + 1])
                i += 1
            stack[-1].append((elt, num))
            i += 1

    # 3. Handle unclosed parenthesis edge cases gracefully
    while len(stack) > 1:
        unclosed = stack.pop()
        stack[-1].extend(unclosed)

    return stack[0]


def _expand_carbon(elements: list) -> list:
    """Given a list of pairs `(elt, num)`, output a single list of all atoms in order,

    expanding carbon sequences (CaXb where a > 1 and X is halogen/hydrogen) if necessary.
    Example: [('C', 2), ('H', 4), ('O', 1)] -> ['C', 'H', 'H', 'C', 'H', 'H', 'O']
    """
    expanded = []
    i = 0
    while i < len(elements):
        elt, num = elements[i]
        if num > 100000:
            i += 1
            continue
        # Expand carbon sequence CaXb (e.g. C2H5 -> C H H C H H H)
        if elt == 'C' and num > 1 and i + 1 < len(elements):
            next_elt, next_num = elements[i + 1]
            if next_num > 100000:
                i += 1
                continue
            quotient, remainder = next_num // num, next_num % num
            for _ in range(num):
                expanded.append('C')
                for _ in range(quotient):
                    expanded.append(next_elt)
            for _ in range(remainder):
                expanded.append(next_elt)
            i += 2
        elif isinstance(elt, list):
            new_elt = _expand_carbon(elt)
            for _ in range(num):
                expanded.append(new_elt)
            i += 1
        else:
            for _ in range(num):
                expanded.append(elt)
            i += 1
    return expanded


def _expand_abbreviation(abbrev: str) -> str:
    """Expand abbreviation into its SMILES fragment; also converts [Rn] to [n*]."""
    if abbrev in ABBREVIATIONS:
        return ABBREVIATIONS[abbrev].smiles
    if abbrev in RGROUP_SYMBOLS or (abbrev.startswith('R') and abbrev[1:].isdigit()):
        if abbrev.startswith('R') and abbrev[1:].isdigit():
            return f'[{abbrev[1:]}*]'
        return '*'
    return f'[{abbrev}]'


def _get_bond_symb(bond_num: int) -> str:
    """Get SMILES bond symbol given bond order."""
    if bond_num == 0:
        return '.'
    if bond_num == 1:
        return ''
    if bond_num == 2:
        return '='
    if bond_num == 3:
        return '#'
    return ''


def _condensed_formula_list_to_smiles(
    formula_list: list,
    start_bond: int,
    end_bond: Optional[int] = None,
    direction: Optional[int] = None,
) -> Tuple[Optional[str], Optional[int], int, bool]:
    """Converts condensed formula (in the form of a list of symbols) to SMILES.

    Args:
        formula_list: e.g. ['C', 'H', 'H', 'N', ['C', 'H', 'H', 'H'], ['C', 'H', 'H', 'H']] for CH2N(CH3)2
        start_bond: number of bonds attached to beginning of formula
        end_bond: number of bonds attached to end of formula (deduced automatically if None)
        direction: 1 (left to right), -1 (right to left), or None (deduced automatically)

    Returns:
        smiles: SMILES string corresponding to input condensed formula
        bonds_left: remaining bonds on connecting atom
        num_trials: search iterations
        success: whether conversion succeeded
    """
    if direction is None:
        num_trials = 1
        for dir_choice in [1, -1]:
            smiles, bonds_left, trials, success = _condensed_formula_list_to_smiles(
                formula_list, start_bond, end_bond, dir_choice
            )
            num_trials += trials
            if success:
                return smiles, bonds_left, num_trials, success
        return None, None, num_trials, False

    assert direction in (1, -1)

    def dfs(smiles, bonds_left, cur_idx, add_idx):
        num_trials = 1
        if (direction == 1 and add_idx == len(formula_list)) or (direction == -1 and add_idx == -1):
            if end_bond is not None and end_bond != bonds_left:
                return smiles, bonds_left, num_trials, False
            return smiles, bonds_left, num_trials, True

        if bonds_left <= 0:
            return smiles, bonds_left, num_trials, False

        to_add = formula_list[add_idx]

        if isinstance(to_add, list):
            if bonds_left > 1:
                add_str, val, trials, success = _condensed_formula_list_to_smiles(to_add, 1, None, direction)
                if val is not None and val > 0:
                    add_str = _get_bond_symb(val + 1) + add_str
                num_trials += trials
                if not success:
                    return smiles, bonds_left, num_trials, False
                result = dfs(smiles + f'({add_str})', bonds_left - 1, cur_idx, add_idx + direction)
            else:
                add_str, bonds_left_next, trials, success = _condensed_formula_list_to_smiles(to_add, 1, None, direction)
                num_trials += trials
                if not success:
                    return smiles, bonds_left, num_trials, False
                result = dfs(smiles + add_str, bonds_left_next, add_idx, add_idx + direction)
            smiles_res, bonds_left_res, trials_res, success_res = result
            num_trials += trials_res
            return smiles_res, bonds_left_res, num_trials, success_res

        for val in VALENCES.get(to_add, [1]):
            add_str = _expand_abbreviation(to_add)
            if bonds_left > val:
                if cur_idx >= 0:
                    add_str = _get_bond_symb(val) + add_str
                result = dfs(smiles + f'({add_str})', bonds_left - val, cur_idx, add_idx + direction)
            else:
                if cur_idx >= 0:
                    add_str = _get_bond_symb(bonds_left) + add_str
                result = dfs(smiles + add_str, val - bonds_left, add_idx, add_idx + direction)
            trials = result[2]
            success = result[3]
            num_trials += trials
            if success:
                return result[0], result[1], num_trials, success
            if num_trials > 10000:
                break
        return smiles, bonds_left, num_trials, False

    cur_idx = -1 if direction == 1 else len(formula_list)
    add_idx = 0 if direction == 1 else len(formula_list) - 1
    return dfs('', start_bond, cur_idx, add_idx)
