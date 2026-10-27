# -*- coding: utf-8 -*-
"""Regular expressions, keyword dictionaries, and character maps for rule-based extraction."""

import difflib
import re

# Keywords indicating an identifier column in table headers
ID_HEADER_KEYWORDS = {
    "id", "cpd", "cpd.", "cmpd", "cmpd.", "compd", "compd.",
    "compound", "compounds", "compound_id", "cpd_id", "cmpd_id",
    "entry", "no", "no.", "number", "num", "item", "#",
    "ex", "ex.", "example", "examples", "code", "analog", "analogue", "derivative",
}

_FUZZY_ID_TARGETS = (
    "compound", "compounds", "cmpd", "compd", "cpd",
    "example", "examples", "entry", "number", "item",
    "analog", "analogue", "derivative", "code",
)

# Generic substituent column headers that should align to scaffold R-groups
GENERIC_R_HEADERS = {
    "r", "group", "substituent", "substituents", "ar", "r-group", "r_group"
}

# Column headers to exclude (biological assay activity, physicochemical properties, etc.)
NON_R_COLUMN_KEYWORDS = {
    "ic50", "ec50", "ec5o", "ecs0", "ic5o", "ics0", "mic", "cc50", "ki", "kd", "gi50", "ed50",
    "yield", "purity", "ee", "dr", "mp", "bp", "mw", "logp", "clogp", "t1/2", "t_/2",
    "activity", "potency", "efficacy", "inhibition", "sd", "sem",
    "fold", "selectivity", "ratio", "structure", "formula",
    "lle", "mlm", "hlm", "rlm", "clint", "auc", "cmax", "pka",
    "tpsa", "psa", "solubility", "herg", "cyp",
    "arrestin", "recruitment", "binding", "camp", "emax",
}

# Values representing empty / unoccupied substituents
EMPTY_SUBSTITUENT_VALUES = {
    "-", "—", "–", "--", "---", "none", "null", "nil", "n/a", "na", ""
}

# Subscript / superscript character map
SUBSCRIPT_MAP = {
    '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4',
    '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9',
    '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4',
    '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
}

SUBSCRIPT_TRANS = str.maketrans(SUBSCRIPT_MAP)


def normalize_subscripts(text: str) -> str:
    """Normalize unicode subscripts and superscripts to standard ASCII characters."""
    return text.translate(SUBSCRIPT_TRANS)

# Frequent chemical OCR typo repairs
CHEM_OCR_REPLACEMENTS = [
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
    (r"(?<=[0-9A-Za-z])-(?:C1|c1)\b", "-Cl"),
    (r"\b3-C1\b", "3-Cl"),
    (r"\b4-C1\b", "4-Cl"),
    (r"\b5-C1\b", "5-Cl"),
    (r"\b6-C1\b", "6-Cl"),
    (r"\bmethy1\b", "methyl"),
    (r"\bbipheny1\b", "biphenyl"),
]

# Regex to detect R-variable symbols: R, R1, R2, X, Y, n, m, Ar, Z, W, R1a, etc.
R_SYMBOL_PATTERN = re.compile(
    r"^(?:[RrXxYyZzWw]\d*[a-zA-Z]?|[Nn]|[Mm]|Ar\d*|region[A-Za-z]?)$"
)

# Regex to match assignment tokens: "R1 = OMe", "X=Cl", "R¹=3-F"
ASSIGNMENT_TOKEN_PATTERN = re.compile(
    r"([A-Za-z0-9_¹₁²₂³₃⁴₄⁵₅⁶₆⁷₇⁸₈]+)\s*=\s*([^,;]+)"
)

_NON_ALNUM_RE = re.compile(r"[^a-z0-9#]+")


def is_id_header(col_name: str) -> bool:
    """Determine if a table column header represents a compound identifier column using exact and fuzzy matching."""
    if not col_name:
        return False
    raw = str(col_name).strip()
    if not raw:
        return False
    low = raw.lower()
    if low in GENERIC_R_HEADERS or R_SYMBOL_PATTERN.match(raw):
        return False
    if low in ID_HEADER_KEYWORDS:
        return True
    cleaned = _NON_ALNUM_RE.sub(" ", low).strip()
    if not cleaned:
        return False
    if cleaned in ID_HEADER_KEYWORDS:
        return True
    tokens = [t for t in cleaned.split() if t]
    for tok in tokens:
        if tok in ID_HEADER_KEYWORDS and tok not in GENERIC_R_HEADERS:
            return True
        if len(tok) >= 3:
            for target in _FUZZY_ID_TARGETS:
                if difflib.SequenceMatcher(None, tok, target).ratio() >= 0.76:
                    return True
    return False


_RE_CITE_HYPHEN_CODE = re.compile(r"^(.*?[-_A-Za-z])(\d{1,5})(\d{2})$")
_RE_CITE_ALPHA_WORD = re.compile(r"^(.*?[A-Za-z])(\d{1,2})$")


def clean_citation_suffix(alias: str) -> str:
    """Strip literature citation footnote superscript digits attached to chemical names/aliases (e.g. acid11 -> acid, PSB-1643429 -> PSB-16434)."""
    s = (alias or "").strip()
    if not s:
        return ""
    m1 = _RE_CITE_HYPHEN_CODE.match(s)
    if m1:
        return f"{m1.group(1)}{m1.group(2)}"
    m2 = _RE_CITE_ALPHA_WORD.match(s)
    if m2:
        return m2.group(1)
    return s


def clean_property_key(k: str) -> str:
    """Normalize common OCR typos and characters in assay/property key names."""
    k_clean = (k or "").strip()
    k_clean = re.sub(r"\bEC5[oO]\b", "EC50", k_clean)
    k_clean = re.sub(r"\bECs0\b", "EC50", k_clean)
    k_clean = re.sub(r"\bIC5[oO]\b", "IC50", k_clean)
    k_clean = re.sub(r"\bICs0\b", "IC50", k_clean)
    k_clean = re.sub(r"\bt_/2\b", "t1/2", k_clean)
    return k_clean


def is_assay_or_property_key(key: str) -> bool:
    """Check if a string represents a biological assay activity or physicochemical property name."""
    kl = (key or "").strip().lower()
    kl_norm = kl.replace("5o", "50").replace("s0", "50").replace("so", "50")
    if any(kw in kl_norm for kw in ("ic50", "ec50", "mic", "gi50", "ed50", "ki", "kd", "t1/2", "t_/2", "mlm", "hlm", "rlm", "yield", "purity")):
        return True
    if any(kw in kl for kw in NON_R_COLUMN_KEYWORDS):
        return True
    return False


