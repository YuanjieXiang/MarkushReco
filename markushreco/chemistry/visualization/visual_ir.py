# -*- coding: utf-8 -*-
"""Unified Visual Molecule Intermediate Representation (VisualMolIR).

Normalizes all external molecular representations into a single canonical internal form
before entering any renderer:
- CXSMILES with ``connect_position_variations=True`` (representative ring bond attached)
- CXSMILES with ``connect_position_variations=False`` (disconnected ``.*`` MarkushGrapher syntax)
- GT CXSMILES with virtual carbon placeholders (``C[1*]``)
- Prediction dictionaries (``mol_pred`` / ``MolGraph.to_pred()``)
- RDKit ``Chem.Mol`` objects (with ``_markush_pos_vars`` or ``_raw_cxsmiles`` properties)
- Domain objects exposing ``.to_pred()`` or ``.cxsmiles``
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from rdkit import Chem

from markushreco.chemistry.depict import _parse_cx_or_smiles
from .coordinate_conformer import build_mol_with_coordinates
from .gt_cleaner import clean_gt_cxsmiles_molecule
from .markush_svg_overlay import extract_position_variations, extract_repeating_units
from .standard_2d_depict import arrange_variable_positions_standard_2d
from .valence_guard import detach_pos_var_bonds_safe, sanitize_mol_safe

log = logging.getLogger(__name__)


@dataclass
class VisualMolIR:
    """Canonical visualization intermediate representation shared across renderers."""

    mol: Optional[Chem.Mol] = None
    pos_vars: List[Dict[str, Any]] = field(default_factory=list)
    repeat_units: List[Dict[str, Any]] = field(default_factory=list)
    raw_graph: Optional[Dict[str, Any]] = None
    raw_cxsmiles: str = ""
    has_real_coords: bool = False
    has_saved_pvs: bool = False
    atom_index_map: Optional[Dict[int, int]] = None
    bond_index_map: Optional[Dict[int, int]] = None


def _parse_mol_prop_list(mol: Chem.Mol, prop_name: str) -> List[Dict[str, Any]]:
    """Safely deserialize a JSON list property from an RDKit Mol."""
    if not mol.HasProp(prop_name):
        return []
    try:
        val = json.loads(mol.GetProp(prop_name))
        return val if isinstance(val, list) else []
    except Exception:
        return []


def _detach_connected_pv_bonds(
    mol: Optional[Chem.Mol], pos_vars: List[Dict[str, Any]]
) -> Optional[Chem.Mol]:
    """Ensure representative bonds from ``connect_position_variations=True`` are detached."""
    if mol is None or not pos_vars:
        return mol
    n_atoms = mol.GetNumAtoms()
    needs_detach = False
    for pv in pos_vars:
        anc = pv.get("anchor_idx")
        cands = {int(c) for c in (pv.get("ring_atoms") or pv.get("candidate_atoms") or [])}
        if anc is None or not (0 <= int(anc) < n_atoms):
            continue
        atom = mol.GetAtomWithIdx(int(anc))
        if any(nb.GetIdx() in cands for nb in atom.GetNeighbors()):
            needs_detach = True
            break
    if not needs_detach:
        return mol
    rw = Chem.RWMol(mol)
    detach_pos_var_bonds_safe(rw, pos_vars)
    return sanitize_mol_safe(rw.GetMol())


def _arrange_and_track(
    mol: Optional[Chem.Mol],
    pos_vars: List[Dict[str, Any]],
    arrange_2d: bool,
) -> Tuple[Optional[Chem.Mol], Optional[Dict[int, int]], Optional[Dict[int, int]]]:
    """Arrange or detach variable-position bonds while tracking old-to-new atom and bond indices."""
    if mol is None:
        return None, None, None
    orig_bond_pairs = {
        b.GetIdx(): (b.GetBeginAtomIdx(), b.GetEndAtomIdx())
        for b in mol.GetBonds()
    }
    for a in mol.GetAtoms():
        a.SetIntProp("_ir_orig_a", a.GetIdx())

    out_mol = (
        arrange_variable_positions_standard_2d(mol, pos_vars)
        if arrange_2d
        else _detach_connected_pv_bonds(mol, pos_vars)
    )
    if out_mol is None:
        return None, None, None

    atom_map: Dict[int, int] = {}
    for a in out_mol.GetAtoms():
        if a.HasProp("_ir_orig_a"):
            atom_map[a.GetIntProp("_ir_orig_a")] = a.GetIdx()
            a.ClearProp("_ir_orig_a")

    bond_map: Dict[int, int] = {}
    for old_bi, (ou, ov) in orig_bond_pairs.items():
        nu, nv = atom_map.get(ou), atom_map.get(ov)
        if nu is not None and nv is not None:
            nb = out_mol.GetBondBetweenAtoms(nu, nv)
            if nb is not None:
                bond_map[old_bi] = nb.GetIdx()
    return out_mol, atom_map, bond_map


def _normalize_from_string(
    raw_cx: str,
    mode: str,
    is_gt: bool,
    explicit_pos_vars: Optional[List[Dict[str, Any]]],
    explicit_repeat_units: Optional[List[Dict[str, Any]]],
) -> VisualMolIR:
    s = raw_cx.strip()
    if is_gt or (",m:" in s or "|m:" in s):
        clean_mol, clean_pvs, clean_rus = clean_gt_cxsmiles_molecule(s)
        if clean_mol is not None:
            mol, pos_vars, repeat_units = clean_mol, clean_pvs, clean_rus
        else:
            mol = _parse_cx_or_smiles(s)
            pos_vars = extract_position_variations(None, s)
            repeat_units = extract_repeating_units(None, s)
    else:
        mol = _parse_cx_or_smiles(s)
        pos_vars = extract_position_variations(None, s)
        repeat_units = extract_repeating_units(None, s)

    if explicit_pos_vars:
        pos_vars = explicit_pos_vars
    if explicit_repeat_units:
        repeat_units = explicit_repeat_units

    atom_map: Optional[Dict[int, int]] = None
    bond_map: Optional[Dict[int, int]] = None
    if mol is not None:
        arrange_2d = (mode == "standard_2d" or mol.GetNumConformers() == 0)
        mol, atom_map, bond_map = _arrange_and_track(mol, pos_vars, arrange_2d=arrange_2d)

    return VisualMolIR(
        mol=mol,
        pos_vars=pos_vars,
        repeat_units=repeat_units,
        raw_cxsmiles=s,
        has_real_coords=False,
        atom_index_map=atom_map,
        bond_index_map=bond_map,
    )


def _normalize_from_dict(
    data: Dict[str, Any],
    mode: str,
    is_gt: bool,
    explicit_pos_vars: Optional[List[Dict[str, Any]]],
    explicit_repeat_units: Optional[List[Dict[str, Any]]],
) -> VisualMolIR:
    raw_cx = str(data.get("cxsmiles") or data.get("smiles") or "").strip()

    if mode == "real_coords":
        pvs = explicit_pos_vars if explicit_pos_vars else extract_position_variations(data, raw_cx)
        rus = explicit_repeat_units if explicit_repeat_units else extract_repeating_units(data, raw_cx)
        mol = build_mol_with_coordinates(data, pos_vars=pvs, repeat_units=rus)
        # Re-read mapped props in conformer index space when build_mol_with_coordinates succeeded
        if mol is not None:
            saved_pvs = _parse_mol_prop_list(mol, "_markush_pos_vars")
            saved_rus = _parse_mol_prop_list(mol, "_markush_repeat_units")
            if saved_pvs:
                pvs = saved_pvs
            if saved_rus:
                rus = saved_rus
        return VisualMolIR(
            mol=mol,
            pos_vars=pvs,
            repeat_units=rus,
            raw_graph=data,
            raw_cxsmiles=raw_cx,
            has_real_coords=bool(mol is not None and mol.GetNumConformers() > 0),
            has_saved_pvs=bool(mol is not None and mol.HasProp("_markush_pos_vars")),
        )

    # standard_2d on dict: prefer canonical CXSMILES string when present so m:/Sg:n: stay aligned
    if raw_cx and not explicit_pos_vars and not explicit_repeat_units:
        ir = _normalize_from_string(raw_cx, mode="standard_2d", is_gt=is_gt, explicit_pos_vars=None, explicit_repeat_units=None)
        if ir.mol is not None:
            ir.raw_graph = data
            return ir

    pvs = explicit_pos_vars if explicit_pos_vars else extract_position_variations(data, raw_cx)
    rus = explicit_repeat_units if explicit_repeat_units else extract_repeating_units(data, raw_cx)
    base_mol = _parse_cx_or_smiles(raw_cx) if raw_cx else build_mol_with_coordinates(data, pos_vars=pvs, repeat_units=rus)
    mol, atom_map, bond_map = _arrange_and_track(base_mol, pvs, arrange_2d=True) if base_mol is not None else (None, None, None)
    return VisualMolIR(
        mol=mol,
        pos_vars=pvs,
        repeat_units=rus,
        raw_graph=data,
        raw_cxsmiles=raw_cx,
        has_real_coords=False,
        atom_index_map=atom_map,
        bond_index_map=bond_map,
    )


def normalize_to_visual_ir(
    data: Any,
    mode: str = "standard_2d",
    is_gt: bool = False,
    pos_vars: Optional[List[Dict[str, Any]]] = None,
    repeat_units: Optional[List[Dict[str, Any]]] = None,
) -> VisualMolIR:
    """Normalize any supported molecular representation into a canonical ``VisualMolIR``."""
    explicit_pvs = [dict(pv) for pv in pos_vars] if pos_vars else None
    explicit_rus = [dict(ru) for ru in repeat_units] if repeat_units else None

    if isinstance(data, VisualMolIR):
        pvs = explicit_pvs if explicit_pvs is not None else data.pos_vars
        rus = explicit_rus if explicit_rus is not None else data.repeat_units
        mol = Chem.Mol(data.mol) if data.mol is not None else None
        if mol is not None and (mol.GetNumConformers() == 0 or (mode == "standard_2d" and explicit_pvs is not None)):
            mol = arrange_variable_positions_standard_2d(mol, pvs)
        return VisualMolIR(
            mol=mol,
            pos_vars=pvs,
            repeat_units=rus,
            raw_graph=data.raw_graph,
            raw_cxsmiles=data.raw_cxsmiles,
            has_real_coords=data.has_real_coords,
            has_saved_pvs=data.has_saved_pvs,
        )

    # Duck-typed domain wrappers (e.g., MolGraph, Molecule)
    if not isinstance(data, (str, dict, Chem.Mol)) and data is not None:
        raw_graph = data.to_pred() if hasattr(data, "to_pred") else None
        cx = getattr(data, "cxsmiles", None) or getattr(data, "smiles", None) or ""
        if mode == "real_coords" and raw_graph is not None:
            return _normalize_from_dict(raw_graph, mode="real_coords", is_gt=is_gt, explicit_pos_vars=explicit_pvs, explicit_repeat_units=explicit_rus)
        if cx:
            ir = _normalize_from_string(str(cx), mode=mode, is_gt=is_gt, explicit_pos_vars=explicit_pvs, explicit_repeat_units=explicit_rus)
            ir.raw_graph = raw_graph
            return ir
        if raw_graph is not None:
            return _normalize_from_dict(raw_graph, mode=mode, is_gt=is_gt, explicit_pos_vars=explicit_pvs, explicit_repeat_units=explicit_rus)

    if isinstance(data, dict):
        return _normalize_from_dict(data, mode=mode, is_gt=is_gt, explicit_pos_vars=explicit_pvs, explicit_repeat_units=explicit_rus)

    if isinstance(data, str):
        return _normalize_from_string(data, mode=mode, is_gt=is_gt, explicit_pos_vars=explicit_pvs, explicit_repeat_units=explicit_rus)

    if isinstance(data, Chem.Mol):
        mol = Chem.Mol(data)
        raw_cx = mol.GetProp("_raw_cxsmiles") if mol.HasProp("_raw_cxsmiles") else ""
        has_saved_pvs = mol.HasProp("_markush_pos_vars")
        has_saved_rus = mol.HasProp("_markush_repeat_units")
        pvs = _parse_mol_prop_list(mol, "_markush_pos_vars") if has_saved_pvs else extract_position_variations(None, raw_cx)
        rus = _parse_mol_prop_list(mol, "_markush_repeat_units") if has_saved_rus else extract_repeating_units(None, raw_cx)
        if not pvs and raw_cx:
            pvs = extract_position_variations(None, raw_cx)
        if not rus and raw_cx:
            rus = extract_repeating_units(None, raw_cx)
        if explicit_pvs:
            pvs = explicit_pvs
        if explicit_rus:
            rus = explicit_rus

        arrange_2d = mol.GetNumConformers() == 0 or (mode == "standard_2d" and (not has_saved_pvs or bool(explicit_pvs)))
        mol, atom_map, bond_map = _arrange_and_track(mol, pvs, arrange_2d=arrange_2d)

        return VisualMolIR(
            mol=mol,
            pos_vars=pvs,
            repeat_units=rus,
            raw_cxsmiles=raw_cx,
            has_real_coords=bool(has_saved_pvs and mol is not None and mol.GetNumConformers() > 0),
            has_saved_pvs=has_saved_pvs,
            atom_index_map=atom_map,
            bond_index_map=bond_map,
        )

    return VisualMolIR()


__all__ = [
    "VisualMolIR",
    "normalize_to_visual_ir",
]
