# -*- coding: utf-8 -*-
"""Chemical element and valence constants derived from RDKit PeriodicTable.

Provides authoritative chemical element symbols (1-118), case-mapping dictionaries,
valence lists, and maximum heavy atom degree helpers.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Set

logger = logging.getLogger(__name__)

# Try importing RDKit's PeriodicTable
try:
    from rdkit import Chem
    _PT = Chem.GetPeriodicTable()
except ImportError:
    _PT = None
    logger.warning("RDKit is not available. Using fallback periodic table constants.")

# 118 standard chemical element symbols (1 to 118)
if _PT is not None:
    ELEMENT_SYMBOLS: Set[str] = {_PT.GetElementSymbol(i) for i in range(1, 119)}
else:
    ELEMENT_SYMBOLS = {
        "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne",
        "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar", "K", "Ca",
        "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn",
        "Ga", "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr",
        "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn",
        "Sb", "Te", "I", "Xe", "Cs", "Ba", "La", "Ce", "Pr", "Nd",
        "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb",
        "Lu", "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg",
        "Tl", "Pb", "Bi", "Po", "At", "Rn", "Fr", "Ra", "Ac", "Th",
        "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm",
        "Md", "No", "Lr", "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds",
        "Rg", "Cn", "Nh", "Fl", "Mc", "Lv", "Ts", "Og"
    }

# Heavy radioactive, actinide, lanthanide, and superheavy elements that never appear
# in small-molecule drug / organic Markush patent scaffolds.
EXCLUDED_HEAVY_RADIOACTIVE_ELEMENTS: Set[str] = {
    # Actinides (89-103)
    "Ac", "Th", "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm", "Md", "No", "Lr",
    # Lanthanides (57-71)
    "La", "Ce", "Pr", "Nd", "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb", "Lu",
    # High radioactivity / Transactinides / Superheavies
    "Po", "At", "Rn", "Fr", "Ra",
    "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds", "Rg", "Cn", "Nh", "Fl", "Mc", "Lv", "Ts", "Og",
}

# Pruned element symbols for organic small-molecule chemistry
PRUNED_ELEMENT_SYMBOLS: Set[str] = ELEMENT_SYMBOLS - EXCLUDED_HEAVY_RADIOACTIVE_ELEMENTS

# Uppercase mapping (e.g. 'CL' -> 'Cl', 'FE' -> 'Fe') for case-insensitive lookup & OCR repair
UPPER_TO_ELEMENT_SYMBOL: Dict[str, str] = {sym.upper(): sym for sym in ELEMENT_SYMBOLS}

# Standard organic and common heavy elements frequently appearing in small molecules
COMMON_ORGANIC_ELEMENTS: Set[str] = {"C", "N", "O", "S", "P", "F", "Cl", "Br", "I", "B"}

# Special coordination / charged heavy atom degree overrides (e.g., quaternary ammonium N has 4 bonds)
_DEGREE_ADJUSTMENTS: Dict[str, int] = {
    "N": 4,  # R4N+ or nitro
    "P": 5,  # Phosphoranes / phosphates
}

# Fallback valence mapping for core elements
_FALLBACK_VALENCES: Dict[str, List[int]] = {
    "H": [1], "Li": [1], "Be": [2], "B": [3], "C": [4], "N": [3, 5], "O": [2], "F": [1],
    "Na": [1], "Mg": [2], "Al": [3], "Si": [4], "P": [3, 5], "S": [2, 4, 6], "Cl": [1],
    "K": [1], "Ca": [2], "Br": [1], "I": [1, 3, 5],
}

# Standard neutral valence limits for common elements (used for position variation validation)
DEFAULT_VALENCE_LIMITS: Dict[str, int] = {
    "H": 1, "F": 1, "Cl": 1, "Br": 1, "I": 1,
    "O": 2, "S": 6, "Se": 4,
    "N": 3, "P": 5, "As": 5,
    "C": 4, "Si": 4, "B": 3,
}


def get_element_valences(symbol: str) -> List[int]:
    """Return standard valences for an element from RDKit PeriodicTable."""
    norm_sym = UPPER_TO_ELEMENT_SYMBOL.get(symbol.upper(), symbol)
    if _PT is not None:
        try:
            val_list = list(_PT.GetValenceList(norm_sym))
            if val_list:
                return val_list
        except (KeyError, RuntimeError, ValueError):
            pass  # Non-standard or wildcard symbol not in periodic table
    return _FALLBACK_VALENCES.get(norm_sym, [1])


def get_max_heavy_degree(symbol: str, default: int = 6) -> int:
    """Return the maximum heavy atom bonding degree for an element.

    Replaces ad-hoc hardcoded dictionaries such as _MAX_HEAVY_DEGREE in MolScribe adapter.
    """
    clean_sym = symbol.strip().strip("[]").strip()
    # Strip trailing hydrogens / charges / chiral markers if present (e.g. "[NH]", "CH3", "C@@")
    core_sym = "".join(c for c in clean_sym if c.isalpha())
    if len(core_sym) > 1 and core_sym.endswith(("H", "h")):
        candidate = core_sym[:-1]
        if candidate.upper() in UPPER_TO_ELEMENT_SYMBOL:
            clean_sym = candidate
    elif core_sym:
        clean_sym = core_sym

    norm_sym = UPPER_TO_ELEMENT_SYMBOL.get(clean_sym.upper(), clean_sym)
    if norm_sym in _DEGREE_ADJUSTMENTS:
        return _DEGREE_ADJUSTMENTS[norm_sym]

    if _PT is not None:
        try:
            val_list = [v for v in _PT.GetValenceList(norm_sym) if v > 0]
            if val_list:
                return max(val_list)
        except (KeyError, RuntimeError, ValueError):
            pass  # Non-standard or wildcard symbol not in periodic table
    fallback_list = _FALLBACK_VALENCES.get(norm_sym)
    if fallback_list:
        valid_fb = [v for v in fallback_list if v > 0]
        if valid_fb:
            return max(valid_fb)
    return default
