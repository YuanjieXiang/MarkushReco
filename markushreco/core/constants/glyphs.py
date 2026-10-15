# -*- coding: utf-8 -*-
"""Glyphs and Unicode normalization constants for chemical OCR and Markush processing.

Consolidates previously duplicated character maps across postprocessor, substituent_cleaner,
ocr_corrector, and substituent_text modules.
"""

from __future__ import annotations

from typing import Dict, Set

# ---------------------------------------------------------------------------
# Case-confusable glyphs (identical or near-identical upper/lower appearances)
# ---------------------------------------------------------------------------

# Letters whose lowercase and uppercase forms share the same glyph shape in standard fonts
SAME_GLYPH_LETTERS: str = "CcIiKkOoPpSsUuVvWwXxYyZz"
SAME_GLYPH_LETTER_SET: Set[str] = set(SAME_GLYPH_LETTERS)

# Translation table to convert lowercase confusable letters to uppercase.
# Guaranteed to be strictly derived from SAME_GLYPH_LETTERS to prevent divergence between modules.
SAME_GLYPH_UPPER_TRANS: Dict[int, int] = str.maketrans({
    c.lower(): c.upper() for c in SAME_GLYPH_LETTERS
})

# Superatom and bracket delimiters
SUPERATOM_ALLOWED_CHARS: Set[str] = set("*()+-\n\r\t '\u2019")
TRAILING_SYMBOLS: Set[str] = set("*'\u2019")
HYPHEN: str = '-'

# ---------------------------------------------------------------------------
# Unicode Character Normalization Maps
# ---------------------------------------------------------------------------

SUBSCRIPTS: Dict[str, str] = {
    '₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4',
    '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9',
}

SUPERSCRIPTS: Dict[str, str] = {
    '⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4',
    '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9',
    '⁺': '+', '⁻': '-', '⁼': '=',
}

DASHES: Dict[str, str] = {
    '–': '-', '—': '-', '−': '-', 'ー': '-', '―': '-', '‐': '-', '‑': '-',
}

QUOTES: Dict[str, str] = {
    '“': '"', '”': '"', '‘': "'", '’': "'", '′': "'", '″': '"', '‵': "'",
}

FULLWIDTH_TO_ASCII: Dict[str, str] = {
    '（': '(', '）': ')', '［': '[', '］': ']', '｛': '{', '｝': '}',
    '：': ':', '；': ';', '，': ',', '。': '.', '／': '/', '＼': '\\',
    '＝': '=', '＋': '+', '－': '-', '＊': '*', '％': '%',
}
