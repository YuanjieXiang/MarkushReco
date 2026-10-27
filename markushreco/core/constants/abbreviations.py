# -*- coding: utf-8 -*-
"""Chemical abbreviations, superatoms, and whitelists.

Combines:
1. data/abbreviations.csv (over 2800 authoritative entries with SMILES attachment points)
2. RDKit built-in abbreviations (rdAbbreviations)
3. Domain-specific protecting groups and Markush shorthand

Respects case sensitivity to avoid chemical ambiguity (e.g., preserving distinctions
such as 'Co' cobalt vs 'CO' carbonyl, 'No' vs 'NO', 'In' vs 'in').
"""

from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Dict, Optional, Set

from .elements import ELEMENT_SYMBOLS, EXCLUDED_HEAVY_RADIOACTIVE_ELEMENTS

logger = logging.getLogger(__name__)

def _find_default_csv_path() -> Path:
    cur = Path(__file__).resolve()
    for parent in cur.parents:
        cand = parent / "data" / "abbreviations.csv"
        if cand.exists():
            return cand
    return cur.parents[2] / "data" / "abbreviations.csv"


DEFAULT_CSV_PATH = _find_default_csv_path()


# Pure single-atom elements from periodic table that are not chemical shorthand abbreviations
# (Excluding them prevents regex collisions in formula parsing, e.g. 'S' eating 'Si' in 'OSi')
_PURE_ELEMENT_NOISE: Set[str] = {"Br", "C", "Cl", "F", "H", "N", "O", "S"}


def load_abbreviations_from_csv(csv_path: Optional[Path] = None) -> Dict[str, str]:
    """Load abbreviation -> smiles mapping from abbreviations.csv."""
    path = csv_path or DEFAULT_CSV_PATH
    abbr_map: Dict[str, str] = {}
    if not path.exists():
        logger.debug("Abbreviations CSV not found at %s", path)
        return abbr_map

    try:
        with open(path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                abbr = (row.get("abbreviation") or "").strip()
                smi = (row.get("smiles") or "").strip()
                if abbr and smi and abbr not in _PURE_ELEMENT_NOISE:
                    abbr_map[abbr] = smi
    except Exception as exc:
        logger.warning("Failed to load abbreviations from %s: %s", path, exc)
    return abbr_map


# Primary mapping loaded from CSV (2800+ entries)
CSV_ABBREVIATIONS_MAP: Dict[str, str] = load_abbreviations_from_csv()

# Attempt to load built-in RDKit abbreviations
_RDKIT_ABBRS: Set[str] = set()
try:
    from rdkit.Chem import rdAbbreviations
    for defn in rdAbbreviations.GetDefaultAbbreviations():
        if defn.label:
            _RDKIT_ABBRS.add(defn.label)
except (ImportError, Exception) as exc:
    logger.debug("Could not load RDKit default abbreviations: %s", exc)

# Unified vocabulary of chemical abbreviations (case-sensitive, derived purely from CSV and RDKit)
COMMON_CHEM_ABBREVIATIONS: Set[str] = (
    set(CSV_ABBREVIATIONS_MAP.keys()) | _RDKIT_ABBRS
)

# Rare metals often mistakenly recognized in place of simple organic elements (e.g., Co vs C, Ni vs N)
RARE_METALS_CONFUSED_WITH_ORGANIC: Set[str] = {
    'Cr', 'Co', 'Cu', 'Cd', 'Cs', 'Ca', 'Ce', 'Ni', 'Na', 'Nb', 'Nd', 'Os',
    'Pd', 'Pt', 'Pb', 'Po', 'Pr', 'Sn', 'Sb', 'Sr', 'Sc', 'Sm', 'Fe', 'Fr',
    'Ir', 'In', 'Ba', 'Be', 'Bi',
}

# Base single-letter prefixes for Markush generic variables (e.g. R, R1, X, Y, Z, Q, A, B, E, V, W, L, U)
MARKUSH_VARIABLE_LETTERS: Set[str] = {
    'A', 'B', 'E', 'Q', 'R', 'V', 'W', 'X', 'Y', 'Z', 'L', 'U'
}

# Multi-character generic Markush group bases (Aryl, Heteroaryl, Halogen)
MARKUSH_MULTI_CHAR_BASES: Set[str] = {'Ar', 'Het', 'Hal'}

# Non-Markush element symbols that might share prefixes (guard against false positives like Al, Zn, etc.)
# Pruned to exclude heavy/radioactive/lanthanide/actinide elements (e.g., Ra, U), Markush variables (B, V, W, Y, U, Rb),
# and multi-character Markush bases (Ar for Aryl, Het, Hal).
_NON_MARKUSH_ELEMENTS: Set[str] = (
    (ELEMENT_SYMBOLS - EXCLUDED_HEAVY_RADIOACTIVE_ELEMENTS)
    - {'B', 'V', 'W', 'Y', 'U', 'Rb'}
    - MARKUSH_MULTI_CHAR_BASES
)


def is_markush_rgroup_label(symbol: str) -> bool:
    """Strictly checks whether a given string is a Markush generic substituent variable.
    
    Supports:
    1. Bare letters: R, X, Y, Z, Q, A, B, E, V, W, L, U, Ar, Het, Hal
    2. Numerical index: R1..Rn, X1..Xn, Ar1..Arn
    3. Letter index: Ra..Rz, Xa..Xz
    4. Mixed index: R1a, R2b, R'
    5. Preserves asterisks/brackets: [R1], R1*
    """
    if not symbol:
        return False
    s = str(symbol).strip()
    if s.startswith('[') and s.endswith(']'):
        s = s[1:-1].strip()
    if not s:
        return False

    # 1. R-groups with any suffix (e.g. R, R1, Ra, Rb, Rn, R1a, R') always take absolute precedence
    if s.startswith(('R', 'r')):
        rest = s[1:].replace("'", "").replace("*", "")
        if not rest:
            return True
        if rest.isdigit():
            return True
        if rest.islower() and len(rest) <= 2:
            return True
        if rest[0].isdigit() and rest[1:].isalpha():
            return True

    # Check multi-character bases first (Ar, Het, Hal)
    for multi in MARKUSH_MULTI_CHAR_BASES:
        if s == multi:
            return True
        if s.startswith(multi):
            rest = s[len(multi):].replace("'", "").replace("*", "")
            if not rest or rest.isdigit() or (rest[0].isdigit() and rest[1:].isalpha()) or rest.isalpha():
                return True

    # Guard against real elements (e.g. Al, Zn, Xe, Yb, Zr, Ba, etc.)
    if s in _NON_MARKUSH_ELEMENTS:
        return False

    # Check single-character bases
    if s[0] in MARKUSH_VARIABLE_LETTERS:
        rest = s[1:].replace("'", "").replace("*", "")
        if not rest:
            return True
        # Allow numbers (e.g. R1, X2, Z12)
        if rest.isdigit():
            return True
        # Allow single/double lowercase letters (e.g. Ra, Rb, Xa)
        if rest.islower() and len(rest) <= 2:
            return True
        # Allow digit + letter combinations (e.g. R1a, R2b)
        if rest[0].isdigit() and rest[1:].isalpha():
            return True

    return False


def generate_standard_rgroup_symbols() -> List[str]:
    """Generates a comprehensive standard list of Markush R-group symbols for iterate/match compatibility."""
    symbols = []
    # 1. Base letters
    for b in sorted(MARKUSH_VARIABLE_LETTERS):
        symbols.append(b)
        for num in range(1, 21):
            symbols.append(f"{b}{num}")
        for char_code in range(ord('a'), ord('z') + 1):
            symbols.append(f"{b}{chr(char_code)}")
        for num in range(1, 5):
            for ch in ('a', 'b', 'c', 'd'):
                symbols.append(f"{b}{num}{ch}")

    # 2. Multi-character bases
    for mb in sorted(MARKUSH_MULTI_CHAR_BASES):
        symbols.append(mb)
        for num in range(1, 11):
            symbols.append(f"{mb}{num}")
        for ch in ('a', 'b', 'c', 'd'):
            symbols.append(f"{mb}{ch}")

    return sorted(list(set(symbols)), key=lambda x: (len(x), x))


# Punctuation and connection signs valid in chemical structures
CHEMICAL_BOND_SYMBOLS: Set[str] = {"+", "-", "=", "#", "~", "<H", "O.", "*"}

# Unambiguous uppercase OCR confusion tokens for text protection
_SAFE_OCR_UPPER_ALIASES: Set[str] = {
    "CL", "CI", "C1", "BR", "OH", "ME", "ET", "PR", "BU", "PH", "BN", "AC",
    "TS", "TF", "MS", "OME", "OET", "OPR", "OBU", "OPH", "OBN", "OAC", "NH2",
    "NO2", "CF3", "CN", "COOH", "COOME", "COOET", "COOCH3", "SO2", "SO3H",
    "SO2ME", "TMS", "OTF", "OTS", "OMS", "N3", "SH", "BOC", "CBZ"
}

# Full whitelist for non-molecule text protection engine
TEXT_PROTECTION_SYMBOLS: Set[str] = (
    ELEMENT_SYMBOLS
    | COMMON_CHEM_ABBREVIATIONS
    | CHEMICAL_BOND_SYMBOLS
    | _SAFE_OCR_UPPER_ALIASES
)
