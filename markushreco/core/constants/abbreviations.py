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

from .elements import ELEMENT_SYMBOLS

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

# Domain-specific chemical abbreviations and protecting groups frequently found in Markush structures
_EXTENDED_CHEM_ABBRS: Set[str] = {
    # Alkyl / Aliphatic / Aryl
    "Me", "Et", "Pr", "iPr", "nPr", "cPr",
    "Bu", "iBu", "sBu", "tBu", "cBu", "Pent", "Hex", "Cy", "Ph", "Bn", "Bz",
    # Oxygen & Sulfur moieties
    "OH", "OMe", "OEt", "OPr", "OiPr", "OBu", "OtBu", "OPh", "OBn", "OAc",
    "SH", "SMe", "SEt", "SPh", "SO2", "SO2Me", "SO2NH2", "SO3H", "SCF3",
    "OCF3", "OCHF2", "CH2F", "CHF2",
    # Nitrogen & Carbonyl moieties
    "NH2", "NHMe", "NMe2", "NHEt", "NEt2", "NO2", "CN", "NC", "CF3",
    "COOH", "COOMe", "COOEt", "COOtBu", "CONH2", "CONHMe", "CONMe2", "CHO",
    "NHAc", "Ac",
    # Protecting groups
    "Boc", "NHBoc", "NBoc", "Cbz", "Fmoc", "Ms", "OMs", "Tf", "OTf", "Ts", "OTs",
    "TBS", "TBDMS", "TMS", "TES", "SEM", "PMB", "Py", "Ar", "THP", "TFA",
    "Mes", "Suc", "TBZ", "Cbm",
    # Saturated heterocycles
    "morpholino", "piperidino", "piperazino",
}

# Unified vocabulary of chemical abbreviations (case-sensitive)
COMMON_CHEM_ABBREVIATIONS: Set[str] = (
    set(CSV_ABBREVIATIONS_MAP.keys()) | _RDKIT_ABBRS | _EXTENDED_CHEM_ABBRS
)

# Rare metals often mistakenly recognized in place of simple organic elements (e.g., Co vs C, Ni vs N)
RARE_METALS_CONFUSED_WITH_ORGANIC: Set[str] = {
    'Cr', 'Co', 'Cu', 'Cd', 'Cs', 'Ca', 'Ce', 'Ni', 'Na', 'Nb', 'Nd', 'Os',
    'Pd', 'Pt', 'Pb', 'Po', 'Pr', 'Sn', 'Sb', 'Sr', 'Sc', 'Sm', 'Fe', 'Fr',
    'Ir', 'In', 'Ba', 'Be', 'Bi',
}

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
