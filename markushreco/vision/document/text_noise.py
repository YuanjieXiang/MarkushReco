# -*- coding: utf-8 -*-
"""Discard atom-glyph noise from locally recognised document text.

In a reaction scheme the text detector fires on every drawn atom label ("N", "Cl",
"OH") as well as on the real compound identifiers ("46a, 49a", "52d"). Geometry
alone cannot separate the two - substituent symbols sit outside the skeleton box
just like identifiers do - so after recognition the token itself decides:

* a token that is nothing but a chemical element symbol is a drawn atom label;
* a single lower-case letter is a bond caption (a/b/c...) inside Scheme blocks;
* directional merging glues an atom symbol on top of a real identifier
  ("O\\n54"), so leading atom-only lines are stripped while the identifier stays.

Compound identifiers such as ``52``/``46a``/``JC124`` are never touched, and
single capital letters are left alone because they may be Markush variables
(R, X, A in "A + B -> C").
"""

from __future__ import annotations

import re
from typing import Optional

from markushreco.core.constants.abbreviations import (
    COMMON_CHEM_ABBREVIATIONS,
    MARKUSH_VARIABLE_LETTERS,
    _PURE_ELEMENT_NOISE,
)

# Single lower-case letter: bond captions ("a", "b", "c") in schemes - never an ID.
_BOND_LETTER_RE = re.compile(r"^[a-z]$")

# A *list* of bond captions ("c,d", "a, b", "a/b"): the letters name the bonds of a
# drawn skeleton, so the whole token is drawing noise, not an identifier.
_BOND_CAPTION_LIST_RE = re.compile(r"^[a-z](?:\s*[,;/]\s*[a-z])+$")

# Element symbol alone, optionally bracketed/charged/hydrogenated: "O", "Cl", "NH2", "[O-]".
_ATOM_TOKEN_RE = re.compile(r"^[\[\(]?[A-Z][a-z]?[H\d]*[+\-]?[\]\)]?$")

# Drawn atom groups that appear as glyphs, not as compound identifiers.
_SCHEME_ATOM_GROUPS = {
    "OH", "NH", "NH2", "NH3", "CH2", "CH3", "CF3", "CCl3", "CN", "NO2",
    "SO2", "SO3H", "COOH", "CO2H", "CO2Et", "OMe", "OEt", "SH", "SMe",
}


def is_atom_noise_text(text: str) -> bool:
    """Return True when a recognised token is a drawn atom label rather than a compound ID."""
    s = (text or "").strip()
    if not s or "\n" in s:
        return False
    if _BOND_LETTER_RE.match(s):
        return True
    if _BOND_CAPTION_LIST_RE.match(s):
        return True
    core = s.strip("[]()").rstrip("+-")
    if not core:
        return False
    if core in _PURE_ELEMENT_NOISE:
        return True
    if core in MARKUSH_VARIABLE_LETTERS:
        # "R", "X", "A" can be real labels/variables.
        return False
    if core in _SCHEME_ATOM_GROUPS:
        return True
    # Drawn abbreviations ("OMe", "CO2Et"). Identifiers start with a digit ("52d") and
    # therefore never reach this branch.
    if len(core) <= 6 and not core[0].isdigit() and core in COMMON_CHEM_ABBREVIATIONS:
        return True
    return False


def _is_leading_glyph(token: str) -> bool:
    """True when a first line can only be a drawn glyph, never an identifier.

    Single capitals (O/N) and stray zeros are glyphs; a one-digit compound number
    ("2" over its name) is not, so digits 1-9 must survive.
    """
    if is_atom_noise_text(token):
        return True
    return len(token) == 1 and (token == "0" or not token.isdigit())


def strip_leading_atom_lines(text: str) -> str:
    """Drop leading glyph lines glued above an identifier, keeping the identifier.

    Merging stacks vertically adjacent boxes, so a stray circle/element glyph ends up
    as the first line of a real label ("0\\n46c, 49c"). A one-character first line
    followed by more content can only be such a glyph - except a compound number.
    """
    s = (text or "").strip()
    if not s or "\n" not in s:
        return s
    kept = []
    started = False
    for line in s.split("\n"):
        token = line.strip()
        if not started and token and _is_leading_glyph(token):
            continue
        started = True
        kept.append(line)
    return "\n".join(kept).strip()


def strip_trailing_bond_lines(text: str) -> str:
    """Drop a bond caption glued *below* an identifier ("46b, 49b\\nd").

    Merging stacks vertically adjacent boxes, so a caption drawn under a label
    becomes its last line. Only single lower-case letters are removed; identifiers
    and multi-character lines are kept.
    """
    s = (text or "").strip()
    if not s or "\n" not in s:
        return s
    lines = s.split("\n")
    while len(lines) > 1 and _BOND_LETTER_RE.match(lines[-1].strip()):
        lines.pop()
    return "\n".join(lines).strip()


def clean_scheme_text(text: Optional[str]) -> str:
    """Clean one scheme-block text token; returns '' when nothing meaningful remains."""
    cleaned = strip_trailing_bond_lines(strip_leading_atom_lines(text or ""))
    if not cleaned or is_atom_noise_text(cleaned):
        return ""
    return cleaned
