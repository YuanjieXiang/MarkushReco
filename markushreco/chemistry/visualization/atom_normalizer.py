# -*- coding: utf-8 -*-
"""Atom Normalizer and Chemical Symbol Parser.

Decoupled core module in markushreco.chemistry.visualization.
Standardizes atom symbols, substituents, labels, formal charges,
and superatoms for unified depiction across pipelines and annotators.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Set, Tuple

from markushreco.core.constants.elements import ELEMENT_SYMBOLS as STANDARD_ELEMENTS
from markushreco.core.constants.abbreviations import COMMON_CHEM_ABBREVIATIONS

_AMBIGUOUS_ABBR_ELEMENTS: Set[str] = {"Ac", "Pr", "Ts", "Ar", "W", "Y"}
_PURE_PERIODIC_ELEMENTS: Set[str] = STANDARD_ELEMENTS - _AMBIGUOUS_ABBR_ELEMENTS

# Common superatoms that should be treated as text labels rather than periodic elements
FORCED_SUPERATOMS: Set[str] = (
    {
        a for a in COMMON_CHEM_ABBREVIATIONS
        if a not in _PURE_PERIODIC_ELEMENTS
        and not (len(a) <= 3 and any(ch in "+-" for ch in a) and a[0].upper() in STANDARD_ELEMENTS)
    }
    | {
        "Me", "Et", "Pr", "iPr", "nPr", "Bu", "iBu", "sBu", "tBu", "nBu",
        "Ph", "Bn", "Bz", "Tol", "Xy", "Mes", "Tr", "Cp",
        "Ac", "Tf", "Ts", "Ms", "Bs", "Ns",
        "Boc", "Cbz", "Fmoc", "Alloc", "Teoc",
        "OMe", "OEt", "OPr", "OiPr", "OBu", "OtBu", "OBn", "OPh", "OAc", "OTs", "OTf", "OMs",
        "SMe", "SEt", "SPh", "SBn",
        "NMe2", "NEt2", "NHMe", "NHEt", "NHAc", "NHBoc", "NHCbz",
        "CF3", "CCl3", "CHF2", "CH2F",
        "NO2", "NO", "SO2", "SO3", "SO3H", "PO3", "PO3H2", "PO4",
        "COOH", "COOMe", "COOEt", "COOtBu", "COOBn", "COOPh",
        "CONH2", "CONHMe", "CONMe2", "CONHEt", "CONNEt2",
        "CHO", "CN", "NC", "SCN", "NCS", "N3",
        "TMS", "TES", "TIPS", "TBDMS", "TBS", "TBDPS",
    }
) - _PURE_PERIODIC_ELEMENTS


def clean_chiral_symbol(raw: str) -> str:
    """Strip stereochemical @ markers from atomic symbols."""
    if not raw:
        return raw
    s = str(raw).strip()
    m = re.match(r"^([A-Z][a-z]?)@{1,2}$", s)
    if m:
        return m.group(1)
    m = re.match(r"^\[([A-Z][a-z]?)@{1,2}\]$", s)
    if m:
        return m.group(1)
    m = re.match(r"^\[([A-Z][a-z]?)@{1,2}H\d*\]$", s)
    if m:
        return m.group(1)
    inner = s[1:-1].strip() if s.startswith("[") and s.endswith("]") else s
    inner_no_at = re.sub(r"@{1,2}", "", inner)
    if inner_no_at.capitalize() in STANDARD_ELEMENTS:
        return inner_no_at.capitalize()
    return f"[{inner_no_at}]" if s.startswith("[") and s.endswith("]") else inner_no_at


def parse_charged_element(
    raw_sym: str,
    default_charge: int = 0,
) -> Tuple[Optional[str], int, int, bool]:
    """Parse charged elemental formulas like [O-], [NH4+], [Cl-], [N+] into (symbol, charge, hs, is_elem)."""
    if not raw_sym:
        return None, 0, 0, False
    s = str(raw_sym).strip()
    if s in FORCED_SUPERATOMS or s in ("*", "_AP"):
        return None, 0, 0, False
    if s.startswith("R") and (len(s) == 1 or s[1:].isdigit() or s[1:] in "abcdef"):
        return None, 0, 0, False
    if s.endswith("*") and s[:-1].isdigit():
        return None, 0, 0, False

    inner = s
    if inner.startswith("[") and inner.endswith("]"):
        inner = inner[1:-1].strip()

    if inner in FORCED_SUPERATOMS or inner in ("*", "_AP"):
        return None, 0, 0, False

    if "@" in inner:
        inner = re.sub(r"@{1,2}", "", inner)

    m = re.match(r"^([A-Za-z][a-z]?)(H\d*)?([+-]+\d*|\d+[+-]+)?$", inner)
    if not m:
        norm_elem = inner.capitalize() if len(inner) <= 2 else inner
        if norm_elem in STANDARD_ELEMENTS:
            return norm_elem, int(default_charge), 0, True
        return None, 0, 0, False

    elem_raw, h_raw, chg_raw = m.group(1), m.group(2), m.group(3)
    elem = elem_raw.capitalize()
    if elem not in STANDARD_ELEMENTS:
        return None, 0, 0, False

    hs = 0
    if h_raw:
        h_str = h_raw[1:]
        hs = int(h_str) if h_str else 1

    chg = int(default_charge)
    if chg_raw:
        if set(chg_raw) == {"+"}:
            chg = len(chg_raw)
        elif set(chg_raw) == {"-"}:
            chg = -len(chg_raw)
        elif chg_raw.endswith("+"):
            val_str = chg_raw.rstrip("+")
            chg = int(val_str) if val_str.isdigit() else chg_raw.count("+")
        elif chg_raw.endswith("-"):
            val_str = chg_raw.rstrip("-")
            chg = -int(val_str) if val_str.isdigit() else -chg_raw.count("-")
        elif chg_raw.startswith("+"):
            val_str = chg_raw.lstrip("+")
            chg = int(val_str) if val_str.isdigit() else chg_raw.count("+")
        elif chg_raw.startswith("-"):
            val_str = chg_raw.lstrip("-")
            chg = -int(val_str) if val_str.isdigit() else -chg_raw.count("-")

    return elem, chg, hs, True


def normalize_atom_dict(a: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize raw atom dictionary, mapping R-groups and superatoms to standard labels.
    
    Examples:
    - [1*] or 1* -> symbol='*', label='R1'
    - [*] or _AP -> symbol='*', label='_AP'
    - OMe -> symbol='*', label='OMe'
    - C -> symbol='C', label=None
    """
    raw_sym = str(a.get("atom_symbol") or a.get("symbol") or "C").strip()
    raw_lbl = a.get("label")
    charge_val = int(a.get("charge", 0) or 0)
    existing_hs = int(a.get("num_hs", 0) or 0)
    existing_no_implicit = bool(a.get("no_implicit", False))

    if raw_sym.startswith("[") and raw_sym.endswith("]"):
        inner = raw_sym[1:-1].strip()
        if inner.endswith("*") and inner[:-1].isdigit():
            raw_sym = f"R{inner[:-1]}"
        elif inner in ("*", "_AP"):
            raw_sym = "*"

    if raw_lbl:
        s_lbl = str(raw_lbl).strip()
        if s_lbl.startswith("[") and s_lbl.endswith("]"):
            inner = s_lbl[1:-1].strip()
            if inner.endswith("*") and inner[:-1].isdigit():
                raw_lbl = f"R{inner[:-1]}"
            elif inner:
                raw_lbl = inner

    # Attachment point detection
    if raw_sym in ("*", "_AP", "AP") or raw_lbl in ("*", "_AP", "AP") or bool(a.get("attachment_point")) or bool(a.get("is_attachment_point")):
        a["symbol"] = "*"
        clean_lbl = str(raw_lbl or (raw_sym if raw_sym not in ("*", "_AP", "AP") else "")).strip()
        a["label"] = clean_lbl if clean_lbl else "_AP"
        a["is_attachment_point"] = True
        return a

    had_brackets = raw_sym.startswith("[") and raw_sym.endswith("]")
    elem, chg, hs, is_elem = parse_charged_element(raw_sym, charge_val)
    if is_elem:
        a["symbol"] = elem
        a["label"] = None
        a["charge"] = chg
        final_hs = hs if hs > 0 else existing_hs
        a["num_hs"] = final_hs
        if had_brackets or chg != 0 or final_hs > 0 or existing_no_implicit:
            a["no_implicit"] = True
        return a

    is_rgroup = False
    if raw_sym.startswith("R") and (len(raw_sym) == 1 or raw_sym[1:].isdigit() or raw_sym[1:] in "abcdef"):
        is_rgroup = True
    elif raw_sym.endswith("*") and raw_sym[:-1].isdigit():
        raw_sym = "R" + raw_sym[:-1]
        is_rgroup = True

    if (
        is_rgroup
        or raw_sym in FORCED_SUPERATOMS
        or any(ch.isdigit() for ch in raw_sym)
        or len(raw_sym) > 2
        or raw_sym not in STANDARD_ELEMENTS
    ):
        a["symbol"] = "*"
        a["label"] = raw_sym
    else:
        norm_sym = raw_sym.capitalize() if len(raw_sym) <= 2 else raw_sym
        a["symbol"] = norm_sym
        a["label"] = None
        if charge_val != 0:
            a["charge"] = charge_val
            a["no_implicit"] = True

    return a
