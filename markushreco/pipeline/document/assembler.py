# -*- coding: utf-8 -*-
"""Topological R-Group Substitution and Molecule Assembler.

Assembles candidate compound structures from Markush scaffold CXSMILES and
extracted R-group definitions using RDKit RWMol topology manipulation.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from rdkit import Chem

from markushreco.chemistry.serialization.cxsmiles_helpers import _is_markush_rgroup_label
from markushreco.core.constants import COMMON_CHEM_ABBREVIATIONS
from .grafting_engine import (
    _ELEMENT_FORMULA_REGEX,
    _extract_scaffold_pos_vars,
    _find_target_atom_idx,
    _map_derivative_pos_vars,
    _resolve_substituent_smiles,
    apply_repeat_unit_variation,
    substitute_r_group,
)

log = logging.getLogger(__name__)

_SG_REPEAT_RE = re.compile(r"\bSg:n:([0-9,]+):([^:]*):")
_DOLLAR_EXT_RE = re.compile(r"\$([^$]+)\$")
_AP_EXT_RE = re.compile(r"_AP\d+")
_MAP_R_RE = re.compile(r"\[\*?:(\d+)\]")
_BRACKET_R_RE = re.compile(r"\[([RrXxYy]\d*[a-z']*)\]")
_DIGITS_ONLY_RE = re.compile(r"^\d+$")


def _extract_sg_repeat_units(cxsmiles: str) -> List[Tuple[List[int], str]]:
    """Extract (atom_indices, normalized_subscript) pairs from CXSMILES Sg:n blocks."""
    units: List[Tuple[List[int], str]] = []
    if not cxsmiles or "|" not in cxsmiles:
        return units
    for m in _SG_REPEAT_RE.finditer(cxsmiles):
        idxs = [int(x) for x in m.group(1).split(",") if x.strip().isdigit()]
        raw_sub = m.group(2).strip()
        sub = "n" if (not raw_sub or raw_sub.lower() in ("r", "ht", "hh", "eu")) else raw_sub
        if idxs:
            units.append((idxs, sub))
    return units


def extract_r_symbols_from_cxsmiles(cxsmiles: str) -> List[str]:
    """Extract distinct genuine R-group and repeating unit symbols from CXSMILES."""
    if not cxsmiles:
        return []
    symbols: List[str] = []
    seen = set()

    label_match = _DOLLAR_EXT_RE.search(cxsmiles)
    if label_match:
        for lbl in label_match.group(1).split(";"):
            clean = lbl.strip()
            if (
                clean
                and clean not in ("*", "_AP", "AP")
                and not _AP_EXT_RE.match(clean)
                and clean not in seen
            ):
                if clean not in COMMON_CHEM_ABBREVIATIONS and _is_markush_rgroup_label(clean):
                    seen.add(clean)
                    symbols.append(clean)

    for m in _MAP_R_RE.findall(cxsmiles):
        lbl = f"R{m}"
        if lbl not in seen:
            seen.add(lbl)
            symbols.append(lbl)

    for r_sym in _BRACKET_R_RE.findall(cxsmiles):
        norm = r_sym.upper()
        if norm not in seen and _is_markush_rgroup_label(norm):
            seen.add(norm)
            symbols.append(norm)

    for _, sub in _extract_sg_repeat_units(cxsmiles):
        if sub not in seen:
            seen.add(sub)
            symbols.append(sub)

    return symbols


def is_markush_cxsmiles(cxsmiles: str) -> bool:
    """Determine whether a CXSMILES represents a genuine Markush scaffold structure."""
    if not cxsmiles:
        return False
    if extract_r_symbols_from_cxsmiles(cxsmiles):
        return True
    return (",m:" in cxsmiles) or ("|...,Sg:" in cxsmiles) or ("Sg:n:" in cxsmiles)


def assemble_compound_with_highlights(
    scaffold_cxsmiles: str,
    r_groups: Dict[str, Any],
    include_pos_vars: bool = False,
) -> Union[Tuple[str, bool, List[int], List[int]], Tuple[str, bool, List[int], List[int], List[Dict[str, Any]]]]:
    """Assemble compound SMILES and return (canonical_smiles, modified, highlight_atoms, highlight_bonds[, deriv_pos_vars])."""
    if not scaffold_cxsmiles:
        empty_res = ("", False, [], [])
        return (*empty_res, []) if include_pos_vars else empty_res

    mol = Chem.MolFromSmiles(scaffold_cxsmiles)
    if mol is None:
        base_smi = scaffold_cxsmiles.split(" |")[0].strip()
        mol = Chem.MolFromSmiles(base_smi)
    if mol is None:
        raw_res = (scaffold_cxsmiles, False, [], [])
        return (*raw_res, []) if include_pos_vars else raw_res

    for a in mol.GetAtoms():
        a.SetIntProp("_orig_idx", a.GetIdx())

    sg_units = _extract_sg_repeat_units(scaffold_cxsmiles)
    current_mol = mol
    modified = False

    for r_lbl, subst_val in (r_groups or {}).items():
        clean_k = str(r_lbl).strip()
        val_s = str(subst_val).strip() if subst_val is not None else ""
        matched_sg = None
        if sg_units and _DIGITS_ONLY_RE.match(val_s):
            for u_idxs, u_sub in sg_units:
                if (
                    clean_k.lower() == u_sub.lower()
                    or clean_k.lower().endswith(f"_{u_sub.lower()}")
                    or (len(sg_units) == 1 and clean_k.lower() in ("n", "m"))
                ):
                    matched_sg = u_idxs
                    break
        if matched_sg is not None:
            new_mol = apply_repeat_unit_variation(current_mol, matched_sg, int(val_s))
        else:
            new_mol = substitute_r_group(current_mol, clean_k, subst_val)
        if new_mol is not current_mol:
            current_mol = new_mol
            modified = True

    try:
        assembled_smiles = Chem.MolToSmiles(current_mol)
        order = list(current_mol.GetPropsAsDict(True, True).get("_smilesAtomOutputOrder", []))
        can_mol = Chem.MolFromSmiles(assembled_smiles)
        hl_atoms: List[int] = []
        hl_bonds: List[int] = []
        if can_mol is not None and len(order) == can_mol.GetNumAtoms():
            regular_hl = set()
            bridge_hl = set()
            for new_i, old_i in enumerate(order):
                old_a = current_mol.GetAtomWithIdx(int(old_i))
                if old_a.HasProp("_hl_sub"):
                    hl_atoms.append(new_i)
                    if old_a.HasProp("_hl_bridge"):
                        bridge_hl.add(new_i)
                    else:
                        regular_hl.add(new_i)
            for b in can_mol.GetBonds():
                u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
                if u in regular_hl or v in regular_hl or (u in bridge_hl and v in bridge_hl):
                    hl_bonds.append(b.GetIdx())

        if include_pos_vars:
            deriv_pvs = _map_derivative_pos_vars(scaffold_cxsmiles, current_mol, order)
            return assembled_smiles, modified, hl_atoms, hl_bonds, deriv_pvs
        return assembled_smiles, modified, hl_atoms, hl_bonds
    except Exception as e:
        log.warning("Failed to canonicalize assembled compound: %s", e)
        fail_res = (scaffold_cxsmiles, False, [], [])
        return (*fail_res, []) if include_pos_vars else fail_res


def assemble_compound_smiles(
    scaffold_cxsmiles: str,
    r_groups: Dict[str, Any],
) -> Tuple[str, bool]:
    """Assemble a complete compound SMILES by substituting R-groups into scaffold."""
    smi, mod, _, _ = assemble_compound_with_highlights(scaffold_cxsmiles, r_groups, include_pos_vars=False)
    return smi, mod


__all__ = [
    "_ELEMENT_FORMULA_REGEX",
    "_resolve_substituent_smiles",
    "_find_target_atom_idx",
    "apply_repeat_unit_variation",
    "substitute_r_group",
    "_extract_scaffold_pos_vars",
    "_map_derivative_pos_vars",
    "_SG_REPEAT_RE",
    "_extract_sg_repeat_units",
    "extract_r_symbols_from_cxsmiles",
    "is_markush_cxsmiles",
    "assemble_compound_with_highlights",
    "assemble_compound_smiles",
]
