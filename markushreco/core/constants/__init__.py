# -*- coding: utf-8 -*-
"""Centralized constants package for MarkushReco.

Acts as the Single Source of Truth (SSOT) for:
- Chemical elements, valences, and degree limits (derived from RDKit PeriodicTable)
- Chemical abbreviations and superatoms (derived from data/abbreviations.csv + RDKit rdAbbreviations)
- Case-confusable glyphs and Unicode normalization maps
"""

from __future__ import annotations

from .elements import (
    ELEMENT_SYMBOLS,
    PRUNED_ELEMENT_SYMBOLS,
    EXCLUDED_HEAVY_RADIOACTIVE_ELEMENTS,
    UPPER_TO_ELEMENT_SYMBOL,
    COMMON_ORGANIC_ELEMENTS,
    DEFAULT_VALENCE_LIMITS,
    get_element_valences,
    get_max_heavy_degree,
)
from .abbreviations import (
    COMMON_CHEM_ABBREVIATIONS,
    CSV_ABBREVIATIONS_MAP,
    RARE_METALS_CONFUSED_WITH_ORGANIC,
    MARKUSH_VARIABLE_LETTERS,
    MARKUSH_MULTI_CHAR_BASES,
    is_markush_rgroup_label,
    generate_standard_rgroup_symbols,
    CHEMICAL_BOND_SYMBOLS,
    TEXT_PROTECTION_SYMBOLS,
    load_abbreviations_from_csv,
)
from .glyphs import (
    SAME_GLYPH_LETTERS,
    SAME_GLYPH_LETTER_SET,
    SAME_GLYPH_UPPER_TRANS,
    SUPERATOM_ALLOWED_CHARS,
    TRAILING_SYMBOLS,
    HYPHEN,
    SUBSCRIPTS,
    SUPERSCRIPTS,
    DASHES,
    QUOTES,
    FULLWIDTH_TO_ASCII,
)

__all__ = [
    # Elements & Valence
    "ELEMENT_SYMBOLS",
    "PRUNED_ELEMENT_SYMBOLS",
    "EXCLUDED_HEAVY_RADIOACTIVE_ELEMENTS",
    "UPPER_TO_ELEMENT_SYMBOL",
    "COMMON_ORGANIC_ELEMENTS",
    "DEFAULT_VALENCE_LIMITS",
    "get_element_valences",
    "get_max_heavy_degree",
    # Abbreviations & Whitelists
    "COMMON_CHEM_ABBREVIATIONS",
    "CSV_ABBREVIATIONS_MAP",
    "RARE_METALS_CONFUSED_WITH_ORGANIC",
    "MARKUSH_VARIABLE_LETTERS",
    "MARKUSH_MULTI_CHAR_BASES",
    "is_markush_rgroup_label",
    "generate_standard_rgroup_symbols",
    "CHEMICAL_BOND_SYMBOLS",
    "TEXT_PROTECTION_SYMBOLS",
    "load_abbreviations_from_csv",
    # Glyphs & Unicode
    "SAME_GLYPH_LETTERS",
    "SAME_GLYPH_LETTER_SET",
    "SAME_GLYPH_UPPER_TRANS",
    "SUPERATOM_ALLOWED_CHARS",
    "TRAILING_SYMBOLS",
    "HYPHEN",
    "SUBSCRIPTS",
    "SUPERSCRIPTS",
    "DASHES",
    "QUOTES",
    "FULLWIDTH_TO_ASCII",
]
