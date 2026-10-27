# -*- coding: utf-8 -*-
"""Positional / locant substituent expression parser and data structures.

Parses multi-position / locant substitution expressions (e.g., '3,4-Cl', '2,3-methyl')
and maps them to positional substituent objects.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import re
from typing import List, Tuple

from markushreco.settings import settings
from .constant import (
    ABBRS,
    CONVERTIBLE_ELEMENTS,
    FORMULA_ISOMERS,
    MULTIPLIERS,
)

log = logging.getLogger(__name__)


class SubstituentSmiles(str):
    """SMILES string with fuzzy equivalence for halogen radicals ([Cl] == *Cl)."""

    def __eq__(self, other):
        if super().__eq__(other):
            return True
        if not isinstance(other, str):
            return False
        s1 = self.replace('*', '').replace('[', '').replace(']', '')
        s2 = other.replace('*', '').replace('[', '').replace(']', '')
        return s1 in ('Cl', 'Br', 'F', 'I') and s1 == s2


@dataclass
class PositionalSubstituent:
    """Single substituent with locant position index."""

    position: str
    substituent: str
    smiles: SubstituentSmiles

    def __init__(self, position: str, substituent: str, smiles: str):
        self.position, self.substituent, self.smiles = str(position), str(substituent), SubstituentSmiles(smiles)

    def __iter__(self):
        return iter((self.position, self.substituent, self.smiles))

    def __repr__(self):
        return f"PositionalSubstituent(position={self.position!r}, substituent={self.substituent!r}, smiles={self.smiles!r})"


class PositionalResult(list):
    """Collection of positional substituent results with convenience formatting helpers."""

    @property
    def smiles(self) -> str:
        if not self:
            return ""
        return str(self[0].smiles) if len(self) == 1 else "; ".join(f"{s.position}:{s.smiles}" for s in self)

    def __str__(self):
        return self.smiles

    def to_dict(self) -> dict:
        return {s.position: str(s.smiles) for s in self}


POSITIONAL_LEAD_RE = re.compile(
    r'^(?:[0-9]+(?:\s*,\s*[0-9]+)*|[omp](?:\s*,\s*[omp])*)\s*-'
)
_COMMA_SEMI_SPLIT_RE = re.compile(r'[,;]')

_POSITIONAL_CLAUSE_RE = re.compile(
    r'(?P<locants>[0-9]+(?:\s*,\s*[0-9]+)*|[omp](?:\s*,\s*[omp])*)'
    r'\s*-\s*'
    r'(?P<subst>[A-Za-z0-9_#+=\(\)\[\]]+(?:\s+[A-Za-z0-9_#+=\(\)\[\]]+)*)'
)


def is_positional(text: str) -> bool:
    """Determine whether a string is a positional substituent expression (e.g. '3,4-Cl', '4-Cl, 2,3-methyl')."""
    t = text.strip()
    if POSITIONAL_LEAD_RE.match(t):
        return True
    if ',' in t or ';' in t:
        return any(POSITIONAL_LEAD_RE.match(p) for p in _COMMA_SEMI_SPLIT_RE.split(t) if p.strip())
    return False


def decompose_positional_tokens(text: str) -> list[tuple[list[str], str]]:
    """Decompose compound positional substituent text into [(positions_list, substituent_str), ...].

    Examples:
        '3,4-Cl' -> [(['3', '4'], 'Cl')]
        '2,3,4-Cl' -> [(['2', '3', '4'], 'Cl')]
        '4-Cl, 2,3-methyl' -> [(['4'], 'Cl'), (['2', '3'], 'methyl')]
        '3,4,5-methyl' -> [(['3', '4', '5'], 'methyl')]
        '3,5-trifluoromethyl' -> [(['3', '5'], 'trifluoromethyl')]
    """
    raw = text.strip()
    matches = list(_POSITIONAL_CLAUSE_RE.finditer(raw))
    if not matches:
        return [([''], raw)]

    results = []
    for m in matches:
        locants_str = m.group('locants')
        locs = [x.strip() for x in locants_str.split(',') if x.strip()]
        sub = m.group('subst').strip()
        # Check multiplier prefixes (di, tri, tetra, etc.)
        for mult_name, mult_count in MULTIPLIERS.items():
            if sub.lower().startswith(mult_name + '-') and mult_count == len(locs):
                sub = sub[len(mult_name) + 1:]
                break
            elif sub.lower().startswith(mult_name) and mult_count == len(locs) and not sub.lower().startswith('trifluoromethyl'):
                candidate = sub[len(mult_name):]
                if candidate.lower() in ('chloro', 'bromo', 'fluoro', 'iodo', 'methyl', 'ethyl', 'propyl', 'butyl', 'phenyl'):
                    sub = candidate
                    break
        results.append((locs, sub))

    return results


def resolve_single_substituent(sub_text: str) -> str:
    """Resolve single substituent name, condensed formula, or abbreviation to canonical SMILES."""
    sub = sub_text.strip()
    if not sub:
        return ""
    if sub in settings.base.abbr_dict:
        return settings.base.abbr_dict[sub]
    if sub in CONVERTIBLE_ELEMENTS:
        return f"*{sub}"

    from .parsing import formula2smiles, iupac2smiles

    if sub in ABBRS:
        smi = iupac2smiles(ABBRS[sub])
        if smi:
            return smi
    if sub in FORMULA_ISOMERS:
        return FORMULA_ISOMERS[sub][0]['smiles']
    form_smi = formula2smiles(sub, link_bond_num=1)
    if form_smi:
        return form_smi
    opsin_smi = iupac2smiles(sub)
    if opsin_smi:
        return opsin_smi
    return ""


def parse_positional(raw_text: str) -> PositionalResult:
    """Parse positional substituent text, decomposing into locant attachments and corresponding SMILES."""
    clauses = decompose_positional_tokens(raw_text)
    results = PositionalResult()
    for positions, sub_str in clauses:
        sub_smi = resolve_single_substituent(sub_str)
        if not sub_smi:
            log.warning(f"Failed to resolve substituent {sub_str} in {raw_text}")
            continue
        for pos in positions:
            results.append(PositionalSubstituent(position=pos, substituent=sub_str, smiles=sub_smi))
    return results


__all__ = [
    "SubstituentSmiles",
    "PositionalSubstituent",
    "PositionalResult",
    "POSITIONAL_LEAD_RE",
    "is_positional",
    "decompose_positional_tokens",
    "resolve_single_substituent",
    "parse_positional",
]
