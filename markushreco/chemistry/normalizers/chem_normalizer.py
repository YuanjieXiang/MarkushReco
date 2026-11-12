# -*- coding: utf-8 -*-
"""Chemical and Topological Graph Normalization Module.

Includes:
1. normalize_explicit_hydrogen: Standardizes explicit hydrogens such as
   [NH]/[NH2]/[CH3]/[OH]/[SH] to non-H forms, delegating implicit H allocation to RDKit valence.
2. normalize_chirality: Normalizes stereochemical flags (C@@, C@, [C@@], [C@H]) to canonical base elements.
3. dedup_coincident_atoms: Merges coincident decoded atom coordinates from autoregressive decoding.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

# Trailing H patterns: [NH] / [NH2] / [CH3] / [OH] / [SH] ... (element + explicit H, without charge/isotope/radical)
_EXPLICIT_H_TAIL_RE = re.compile(r"^\[([A-Z][a-z]?)(H\d?)\]$")
# Leading H patterns: [HN] / [H2N] / [H3C] / [HO] / [HS]
_EXPLICIT_H_HEAD_RE = re.compile(r"^\[H\d*([A-Z])\]$")

from markushreco.core.constants import (
    COMMON_ORGANIC_ELEMENTS as _H_NORMALIZABLE_ELEMENTS,
    EXCLUDED_HEAVY_RADIOACTIVE_ELEMENTS,
    is_markush_rgroup_label,
    get_max_heavy_degree,
)

_DEFAULT_MAX_HEAVY_DEGREE = 6

_CHIRAL_BARE_RE = re.compile(r"^([A-Z][a-z]?)@{1,2}$")
_CHIRAL_BRACKET_RE = re.compile(r"^\[([A-Z][a-z]?)@{1,2}\]$")
_CHIRAL_BRACKET_H_TAIL_RE = re.compile(r"^\[([A-Z][a-z]?)@{1,2}H\d*\]$")
_CHIRAL_BRACKET_H_HEAD_RE = re.compile(r"^\[H\d*@{1,2}([A-Z][a-z]?)\]$")
_BARE_BRACKET_ELEMENT_RE = re.compile(r"^\[(C|N|O|S|P|F|Cl|Br|I|B)\]$")
_CHIRAL_AT_RE = re.compile(r"@{1,2}")


def dedup_coincident_atoms(
    mol_pred: Dict[str, Any], image_shape: Optional[Tuple[int, int]] = None, thr_px: float = 2.0
) -> Tuple[Dict[str, Any], int]:
    """Merge coincident atom coordinates (MolScribe autoregressive duplicated decoding merge)."""
    atoms, bonds = list(mol_pred.get("atoms") or []), list(mol_pred.get("bonds") or [])
    n = len(atoms)
    if n < 2:
        return mol_pred, 0

    scale = max(float(image_shape[0]), float(image_shape[1]), 1.0) if image_shape else 1000.0
    thr = max(thr_px / scale, 1e-9)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    xs, ys = [float(a.get("x", 0.0)) for a in atoms], [float(a.get("y", 0.0)) for a in atoms]
    for i in range(n):
        for j in range(i + 1, n):
            if abs(xs[i] - xs[j]) <= thr and abs(ys[i] - ys[j]) <= thr:
                union(i, j)

    nbrs = {i: set() for i in range(n)}
    for b in bonds:
        ep = b.get("endpoint_atoms") or (b.get("source"), b.get("target"))
        if ep is None or None in ep:
            continue
        u, v = int(ep[0]), int(ep[1])
        if 0 <= u < n and 0 <= v < n and u != v:
            nbrs[u].add(v)
            nbrs[v].add(u)

    groups: Dict[int, list] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    if all(len(v) == 1 for v in groups.values()):
        return mol_pred, 0

    def _is_c(k: int) -> bool:
        return str(atoms[k].get("atom_symbol", "")).strip("[]").strip().upper() == "C"

    def _max_v(k: int) -> int:
        el = "".join(ch for ch in str(atoms[k].get("atom_symbol", "")).strip("[]").strip() if ch.isalpha()).capitalize()
        return get_max_heavy_degree(el, default=_DEFAULT_MAX_HEAVY_DEGREE)

    removed, keeper_of = set(), {}
    for root, idxs in groups.items():
        if len(idxs) == 1:
            keeper_of[root] = idxs[0]
            continue
        keep = min(idxs, key=lambda k: (0 if not _is_c(k) else 1, k))
        gset = set(idxs)
        merged_deg = len(set().union(*[nbrs[k] - gset for k in idxs]))
        keeper_of[root] = keep
        if merged_deg <= _max_v(keep):
            for k in idxs:
                if k != keep:
                    removed.add(k)

    if not removed:
        return mol_pred, 0

    old2new = {i: idx for idx, i in enumerate(i for i in range(n) if i not in removed)}
    new_atoms = [a for i, a in enumerate(atoms) if i not in removed]
    new_bonds, seen = [], set()
    for b in bonds:
        ep = b.get("endpoint_atoms") or (b.get("source"), b.get("target"))
        u = keeper_of[find(int(ep[0]))] if int(ep[0]) in removed else int(ep[0])
        v = keeper_of[find(int(ep[1]))] if int(ep[1]) in removed else int(ep[1])
        if u == v:
            continue
        key = (min(u, v), max(u, v), str(b.get("bond_type", "single")))
        if key in seen:
            continue
        seen.add(key)
        nb = dict(b)
        nb["endpoint_atoms"] = [old2new[u], old2new[v]]
        nb["source"], nb["target"] = old2new[u], old2new[v]
        new_bonds.append(nb)

    out = dict(mol_pred)
    out["atoms"], out["bonds"] = new_atoms, new_bonds
    return out, len(removed)


def normalize_explicit_hydrogen(mol_pred: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    """Normalize explicit hydrogen notation ([NH]/[NH2]/[CH3]/[OH]/[SH] and [HN]/[H2N]) and bare bracket elements."""
    changed = 0
    for a in mol_pred.get("atoms") or []:
        s = str(a.get("atom_symbol", "")).strip()
        m = _EXPLICIT_H_TAIL_RE.match(s) or _EXPLICIT_H_HEAD_RE.match(s)
        if m and m.group(1) in _H_NORMALIZABLE_ELEMENTS:
            a["atom_symbol"] = m.group(1)
            changed += 1
            continue
        m_bare = _BARE_BRACKET_ELEMENT_RE.match(s)
        if m_bare and int(a.get("charge", 0) or 0) == 0:
            a["atom_symbol"] = m_bare.group(1)
            changed += 1
    return mol_pred, changed


def normalize_chirality(mol_pred: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    """Normalize chiral markers (C@@, C@, [C@@], [C@], [C@@H], [C@H], [N@@]) to base elements."""
    changed = 0
    for a in mol_pred.get("atoms") or []:
        s = str(a.get("atom_symbol", "")).strip()
        if "@" not in s:
            continue

        m = _CHIRAL_BARE_RE.match(s)
        if m:
            a["atom_symbol"] = m.group(1)
            changed += 1
            continue

        m = _CHIRAL_BRACKET_RE.match(s)
        if m:
            elem = m.group(1)
            a["atom_symbol"] = elem if elem in _H_NORMALIZABLE_ELEMENTS else f"[{elem}]"
            changed += 1
            continue

        m = _CHIRAL_BRACKET_H_TAIL_RE.match(s)
        if m:
            elem = m.group(1)
            a["atom_symbol"] = elem if elem in _H_NORMALIZABLE_ELEMENTS else f"[{elem}H]"
            changed += 1
            continue

        m = _CHIRAL_BRACKET_H_HEAD_RE.match(s)
        if m:
            elem = m.group(1)
            a["atom_symbol"] = elem if elem in _H_NORMALIZABLE_ELEMENTS else f"[{elem}]"
            changed += 1
            continue

        cleaned = _CHIRAL_AT_RE.sub("", s)
        if cleaned != s:
            inner = cleaned[1:-1].strip() if cleaned.startswith("[") and cleaned.endswith("]") else cleaned
            if inner in _H_NORMALIZABLE_ELEMENTS:
                cleaned = inner
            a["atom_symbol"] = cleaned
            changed += 1

    return mol_pred, changed


def prune_excluded_heavy_elements(mol_pred: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    """Prune and remap impossible radioactive/actinide/lanthanide elements in drug Markush scaffolds.

    Rules:
    1. If symbol is 'Ra', 'U', etc., representing Markush variables (R_a, U),
       normalize to Markush placeholders to prevent RDKit parser failure on Radium/Uranium;
    2. Otherwise restore unparseable radioactive heavy atoms to base carbon 'C'.
    """
    atoms = mol_pred.get("atoms", [])
    if not atoms:
        return mol_pred, 0

    count = 0
    for a in atoms:
        raw_sym = str(a.get("atom_symbol", a.get("symbol", ""))).strip("[]").strip()
        raw_lbl = str(a.get("label", "")).strip("[]").strip()
        target_sym = raw_lbl or raw_sym

        if target_sym in EXCLUDED_HEAVY_RADIOACTIVE_ELEMENTS:
            count += 1
            if is_markush_rgroup_label(target_sym):
                a["atom_symbol"] = "*"
                a["label"] = target_sym
                a["attachment_point"] = True
                logger.debug("Heavy element pruning: remap %s to Markush variable (*, label=%s)", target_sym, target_sym)
            else:
                a["atom_symbol"] = "C"
                if "symbol" in a:
                    a["symbol"] = "C"
                a["label"] = ""
                logger.debug("Heavy element pruning: fallback impossible heavy element %s to C", target_sym)

    return mol_pred, count


__all__ = [
    "dedup_coincident_atoms",
    "normalize_explicit_hydrogen",
    "prune_excluded_heavy_elements",
    "normalize_chirality",
    "_H_NORMALIZABLE_ELEMENTS",
]
