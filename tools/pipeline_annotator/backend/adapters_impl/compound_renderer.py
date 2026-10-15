# -*- coding: utf-8 -*-
"""High-contrast Chemical Structure SVG Depicter & Substituent Highlighter.

Renders high-resolution 2D chemical structure diagrams on clean white backgrounds
with soft pastel highlights for variable substituents, ring-center dashed bonds
for variable attachment positions, and multi-fragment repeating unit brackets.
"""

from __future__ import annotations

import json
import logging
import math
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from rdkit import Chem
from rdkit.Chem import rdDepictor
from rdkit.Chem.Draw import rdMolDraw2D

from markushreco.chemistry.depict import (
    _parse_cx_or_smiles,
    calculate_mol_props as base_calculate_mol_props,
)
from .common import normalize_atom_dict, parse_charged_element
from .markush_render import (
    extract_position_variations,
    extract_repeating_units,
    render_svg_markush_overlays,
)

log = logging.getLogger(__name__)

# Default pastel highlight color (soft cyan-teal)
DEFAULT_HIGHLIGHT_RGB = (0.28, 0.72, 0.90)


def calculate_mol_props(smiles: str) -> Dict[str, Any]:
    """Calculate molecular formula, molecular weight, and canonical SMILES."""
    props = base_calculate_mol_props(smiles)
    return {
        "valid": props["valid"],
        "smiles": props["smiles"],
        "formula": props["formula"],
        "mw": round(float(props["mw"]), 2) if props["valid"] else None,
    }


def _detach_pos_var_bonds(rw: Chem.RWMol, pos_vars: List[Dict[str, Any]]) -> None:
    """Remove solid bonds connecting variable-position anchors to candidate ring atoms."""
    n_atoms = rw.GetNumAtoms()
    for pv in pos_vars or []:
        anc = pv.get("anchor_idx")
        cands = pv.get("ring_atoms") or []
        if anc is None or not (0 <= int(anc) < n_atoms):
            continue
        r_anc = int(anc)
        for rc in cands:
            rc_i = int(rc)
            if 0 <= rc_i < n_atoms and rc_i != r_anc and rw.GetBondBetweenAtoms(r_anc, rc_i):
                rw.RemoveBond(r_anc, rc_i)


def build_mol_with_predicted_coords(mol_dict: Dict[str, Any]) -> Optional[Chem.Mol]:
    """Build an RDKit Mol from predicted graph atoms/bonds with a 2D Conformer from predicted (x, y) coordinates."""
    if not isinstance(mol_dict, dict):
        return None
    atoms = mol_dict.get("atoms") or []
    bonds = mol_dict.get("bonds") or []
    raw_smi = str(mol_dict.get("cxsmiles") or mol_dict.get("smiles") or "")
    if not atoms:
        return _parse_cx_or_smiles(raw_smi)

    try:
        rw = Chem.RWMol()
        atom_idx_map: Dict[int, int] = {}
        coords: Dict[int, Tuple[float, float]] = {}

        for i, a in enumerate(atoms):
            norm_a = normalize_atom_dict(dict(a))
            sym = norm_a.get("symbol", "C")
            label = norm_a.get("label")
            charge = int(norm_a.get("charge", 0))
            num_hs = int(norm_a.get("num_hs", 0))
            no_implicit = bool(norm_a.get("no_implicit", False))

            if (sym == "*" or label) and label:
                elem, chg, hs, is_elem = parse_charged_element(str(label), charge)
                if is_elem:
                    sym, label, charge, num_hs, no_implicit = elem, None, chg, hs, True

            if sym == "*" or label:
                atom = Chem.Atom(0)
                clean_lbl = str(label or "").strip()
                if clean_lbl.startswith("[") and clean_lbl.endswith("]"):
                    clean_lbl = clean_lbl[1:-1].strip()
                if clean_lbl and clean_lbl not in ("_AP", "AP", "*"):
                    atom.SetProp("atomLabel", clean_lbl)
            else:
                try:
                    atom = Chem.Atom(sym)
                    if charge:
                        atom.SetFormalCharge(charge)
                    if no_implicit or num_hs > 0:
                        atom.SetNumExplicitHs(num_hs)
                        atom.SetNoImplicit(True)
                except Exception:
                    atom = Chem.Atom(0)
                    if sym and sym != "C":
                        atom.SetProp("atomLabel", str(sym))

            idx = rw.AddAtom(atom)
            atom_idx_map[i] = idx
            coords[idx] = (float(a.get("x", 0.0)), float(a.get("y", 0.0)))

        bond_type_map = {
            1: Chem.BondType.SINGLE,
            2: Chem.BondType.DOUBLE,
            3: Chem.BondType.TRIPLE,
            4: Chem.BondType.AROMATIC,
            5: Chem.BondType.SINGLE,
            6: Chem.BondType.SINGLE,
            7: Chem.BondType.SINGLE,
        }
        t_str_map = {"single": 1, "double": 2, "triple": 3, "aromatic": 4, "wedge": 5, "dash": 6, "hash": 6}

        for b in bonds:
            if isinstance(b, list) and len(b) >= 2:
                u, v, order, b_str = b[0], b[1], (b[2] if len(b) > 2 else 1), ""
            elif isinstance(b, dict):
                u = b.get("endpoint_atoms", [0, 1])[0] if "endpoint_atoms" in b else b.get("u", b.get("atom1", 0))
                v = b.get("endpoint_atoms", [0, 1])[1] if "endpoint_atoms" in b else b.get("v", b.get("atom2", 1))
                raw_ord = b.get("bond_type", b.get("order", b.get("type", 1)))
                b_str = str(raw_ord).lower() if isinstance(raw_ord, str) else ""
                order = t_str_map.get(b_str, 1) if isinstance(raw_ord, str) else raw_ord
            else:
                continue

            try:
                u_i, v_i, ord_i = int(u), int(v), int(order)
            except (TypeError, ValueError):
                continue

            if u_i in atom_idx_map and v_i in atom_idx_map and u_i != v_i:
                ru, rv = atom_idx_map[u_i], atom_idx_map[v_i]
                if not rw.GetBondBetweenAtoms(ru, rv):
                    rw.AddBond(ru, rv, bond_type_map.get(ord_i, Chem.BondType.SINGLE))
                    b_obj = rw.GetBondBetweenAtoms(ru, rv)
                    if b_obj is not None:
                        if ord_i == 5 or "wedge" in b_str or "solid" in b_str:
                            b_obj.SetBondDir(Chem.BondDir.BEGINWEDGE)
                        elif ord_i == 6 or "dash" in b_str or "hash" in b_str:
                            b_obj.SetBondDir(Chem.BondDir.BEGINDASH)
                    if ord_i == 4:
                        rw.GetAtomWithIdx(ru).SetIsAromatic(True)
                        rw.GetAtomWithIdx(rv).SetIsAromatic(True)

        pos_vars = extract_position_variations(mol_dict, raw_smi)
        repeat_units = extract_repeating_units(mol_dict, raw_smi)

        # Ensure variable-position R-groups are NOT fixed with solid bonds to a single ring vertex
        mapped_pos_vars: List[Dict[str, Any]] = []
        for pv in pos_vars:
            anc = pv.get("anchor_idx")
            cands = pv.get("ring_atoms") or []
            if anc in atom_idx_map:
                r_anc = atom_idx_map[anc]
                valid_cands = [atom_idx_map[c] for c in cands if c in atom_idx_map and atom_idx_map[c] != r_anc]
                if valid_cands:
                    mapped_pos_vars.append({"anchor_idx": r_anc, "ring_atoms": valid_cands, "label": pv.get("label", "")})
        _detach_pos_var_bonds(rw, mapped_pos_vars)

        mol = rw.GetMol()
        n_atoms = mol.GetNumAtoms()
        if n_atoms > 0 and any(coords[i] != (0.0, 0.0) for i in coords):
            b_lengths = []
            for bond in mol.GetBonds():
                p1 = coords.get(bond.GetBeginAtomIdx(), (0.0, 0.0))
                p2 = coords.get(bond.GetEndAtomIdx(), (0.0, 0.0))
                dist = math.hypot(p1[0] - p2[0], p1[1] - p2[1])
                if dist > 1e-3:
                    b_lengths.append(dist)
            b_lengths.sort()
            med_len = b_lengths[len(b_lengths) // 2] if b_lengths else 28.0

            # Push floating variable-position anchor atoms slightly outside the ring if too close to centroid
            for pv in mapped_pos_vars:
                r_anc = pv["anchor_idx"]
                cands = pv["ring_atoms"]
                rcx = sum(coords[c][0] for c in cands) / len(cands)
                rcy = sum(coords[c][1] for c in cands) / len(cands)
                ax, ay = coords.get(r_anc, (rcx, rcy - med_len * 1.6))
                dx, dy = ax - rcx, ay - rcy
                dist = math.hypot(dx, dy)
                min_dist = med_len * 1.45
                if dist < 1e-2:
                    coords[r_anc] = (rcx, rcy - min_dist)
                elif dist < min_dist:
                    coords[r_anc] = (rcx + (dx / dist) * min_dist, rcy + (dy / dist) * min_dist)

            scale = 1.5 / max(med_len, 1.0)
            cx = sum(coords[i][0] for i in range(n_atoms)) / n_atoms
            cy = sum(coords[i][1] for i in range(n_atoms)) / n_atoms
            conf = Chem.Conformer(n_atoms)
            for i in range(n_atoms):
                px, py = coords.get(i, (0.0, 0.0))
                conf.SetAtomPosition(i, (float(px - cx) * scale, float(-(py - cy)) * scale, 0.0))
            mol.AddConformer(conf, assignId=True)

        if mapped_pos_vars:
            mol.SetProp("_markush_pos_vars", json.dumps(mapped_pos_vars))
        if repeat_units:
            mol.SetProp("_markush_repeat_units", json.dumps(repeat_units))

        try:
            Chem.SanitizeMol(
                mol,
                sanitizeOps=Chem.SANITIZE_ALL ^ Chem.SANITIZE_KEKULIZE ^ Chem.SANITIZE_SETAROMATICITY,
            )
            if mol.GetNumConformers() > 0:
                Chem.AssignChiralTypesFromBondDirs(mol)
                Chem.AssignStereochemistry(mol, force=True)
        except Exception as e:
            log.debug("SanitizeMol warning in build_mol_with_predicted_coords: %s", e)

        return mol
    except Exception as e:
        log.debug("build_mol_with_predicted_coords fallback: %s", e)
        return _parse_cx_or_smiles(raw_smi)


def get_substituent_highlights(core_smi: str, assembled_smi: str) -> Tuple[List[int], List[int]]:
    """Identify substituent atom and bond indices in an assembled derivative molecule."""
    if not core_smi or not assembled_smi:
        return [], []
    try:
        deriv_mol = _parse_cx_or_smiles(assembled_smi) or Chem.MolFromSmiles(assembled_smi)
        if deriv_mol is None:
            return [], []
        core_mol = _parse_cx_or_smiles(core_smi)
        sub_atoms: List[int] = []
        if core_mol is not None:
            dummy_q = Chem.MolFromSmarts("[#0]")
            core_no_dummy = Chem.DeleteSubstructs(core_mol, dummy_q) if dummy_q else core_mol
            core_no_h = Chem.RemoveHs(core_no_dummy)
            match = deriv_mol.GetSubstructMatch(core_no_h)
            if match:
                matched_set = set(match)
                sub_atoms = [i for i in range(deriv_mol.GetNumAtoms()) if i not in matched_set]
        sub_bonds: List[int] = []
        if sub_atoms:
            sub_set = set(sub_atoms)
            for bond in deriv_mol.GetBonds():
                if bond.GetBeginAtomIdx() in sub_set or bond.GetEndAtomIdx() in sub_set:
                    sub_bonds.append(bond.GetIdx())
        return sub_atoms, sub_bonds
    except Exception as e:
        log.debug("get_substituent_highlights error: %s", e)
        return [], []


def render_clean_svg(
    smiles_or_mol: Union[str, Chem.Mol, Dict[str, Any]],
    width: int = 360,
    height: int = 240,
    highlight_atoms: Optional[List[int]] = None,
    highlight_bonds: Optional[List[int]] = None,
    highlight_rgb: Tuple[float, float, float] = DEFAULT_HIGHLIGHT_RGB,
    core_mol: Optional[Chem.Mol] = None,
    undetermined_pos_vars: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Render a 2D SVG with ring-center dashed variable bonds and multi-fragment repeating unit brackets."""
    if not smiles_or_mol:
        return ""
    try:
        raw_cx = smiles_or_mol if isinstance(smiles_or_mol, str) else ""
        if isinstance(smiles_or_mol, dict):
            mol = build_mol_with_predicted_coords(smiles_or_mol)
        elif isinstance(smiles_or_mol, str):
            mol = _parse_cx_or_smiles(smiles_or_mol)
        else:
            mol = smiles_or_mol
        if mol is None:
            return ""

        mol_copy = Chem.Mol(mol)
        pos_vars: List[Dict[str, Any]] = []
        repeat_units: List[Dict[str, Any]] = []
        if mol_copy.HasProp("_markush_pos_vars"):
            pos_vars = json.loads(mol_copy.GetProp("_markush_pos_vars"))
        elif raw_cx:
            pos_vars = extract_position_variations(None, raw_cx)
        if mol_copy.HasProp("_markush_repeat_units"):
            repeat_units = json.loads(mol_copy.GetProp("_markush_repeat_units"))
        elif raw_cx:
            repeat_units = extract_repeating_units(None, raw_cx)

        if mol_copy.GetNumConformers() == 0:
            rdDepictor.Compute2DCoords(mol_copy)
            if pos_vars:
                try:
                    Chem.Kekulize(mol_copy, clearAromaticFlags=True)
                except Exception:
                    pass
                rw_tmp = Chem.RWMol(mol_copy)
                _detach_pos_var_bonds(rw_tmp, pos_vars)
                mol_copy = rw_tmp.GetMol()
                mol_copy.UpdatePropertyCache(strict=False)

        hl_atoms = list(highlight_atoms) if highlight_atoms else []
        hl_bonds = list(highlight_bonds) if highlight_bonds else []
        atom_colors: Dict[int, Tuple[float, float, float]] = {a: highlight_rgb for a in hl_atoms}
        bond_colors: Dict[int, Tuple[float, float, float]] = {b: highlight_rgb for b in hl_bonds}

        # Apply per-fragment highlights for repeating units
        for ru in repeat_units:
            ru_rgb = tuple(ru.get("rgb") or (0.99, 0.85, 0.45))
            ru_set = {int(i) for i in (ru.get("atom_indices") or []) if 0 <= int(i) < mol_copy.GetNumAtoms()}
            for ai in ru_set:
                if ai not in atom_colors:
                    hl_atoms.append(ai)
                atom_colors[ai] = ru_rgb
            for bond in mol_copy.GetBonds():
                if bond.GetBeginAtomIdx() in ru_set and bond.GetEndAtomIdx() in ru_set:
                    bi = bond.GetIdx()
                    if bi not in bond_colors:
                        hl_bonds.append(bi)
                    bond_colors[bi] = ru_rgb

        drawer = rdMolDraw2D.MolDraw2DSVG(int(width), int(height))
        opts = drawer.drawOptions()
        opts.clearBackground = True
        opts.setBackgroundColour((1.0, 1.0, 1.0, 1.0))
        opts.bondLineWidth = 2.0
        opts.highlightRadius = 0.38
        opts.padding = 0.10

        if hl_atoms or hl_bonds:
            drawer.DrawMolecule(
                mol_copy,
                highlightAtoms=hl_atoms,
                highlightAtomColors=atom_colors,
                highlightBonds=hl_bonds,
                highlightBondColors=bond_colors,
            )
        else:
            drawer.DrawMolecule(mol_copy)

        drawer.FinishDrawing()
        svg = re.sub(r"<\?xml.*?\?>", "", drawer.GetDrawingText()).strip()
        return render_svg_markush_overlays(svg, drawer, mol_copy, pos_vars, repeat_units)
    except Exception as e:
        log.warning("render_clean_svg error: %s", e)
        return ""


def render_aligned_svg(
    cmpd_mol: Any,
    core_mol: Optional[Any] = None,
    size: Tuple[int, int] = (220, 160),
    highlight_color: Tuple[float, float, float] = (0.13, 0.77, 0.88),
) -> str:
    """Backward-compatible wrapper around render_clean_svg with core alignment."""
    return render_clean_svg(
        cmpd_mol,
        width=size[0],
        height=size[1],
        highlight_rgb=highlight_color,
        core_mol=core_mol,
    )
