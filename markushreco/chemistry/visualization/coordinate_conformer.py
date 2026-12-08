# -*- coding: utf-8 -*-
"""Coordinate Conformer Injector for Molecular Structure Depiction.

Decoupled core module in markushreco.chemistry.visualization.
Constructs an RDKit Mol from predicted graph atoms and bonds with a 2D Conformer
that strictly maintains the geometric positions, orientations, and aspect ratios
of the image pixel coordinates, correctly applying atomLabel text for substituents
and R-groups.
"""

from __future__ import annotations

import json
import logging
import math
from typing import Any, Dict, List, Optional, Tuple

from rdkit import Chem

from .atom_normalizer import normalize_atom_dict, parse_charged_element
from .markush_svg_overlay import extract_position_variations, extract_repeating_units
from .valence_guard import detach_pos_var_bonds_safe, sanitize_mol_safe

log = logging.getLogger(__name__)

BOND_TYPE_MAP = {
    1: Chem.BondType.SINGLE,
    2: Chem.BondType.DOUBLE,
    3: Chem.BondType.TRIPLE,
    4: Chem.BondType.AROMATIC,
    5: Chem.BondType.SINGLE,
    6: Chem.BondType.SINGLE,
    7: Chem.BondType.SINGLE,
}
BOND_STR_MAP = {
    "single": 1,
    "double": 2,
    "triple": 3,
    "aromatic": 4,
    "wedge": 5,
    "solid": 5,
    "dash": 6,
    "hash": 6,
}


def build_mol_with_coordinates(
    mol_dict: Dict[str, Any],
    pos_vars: Optional[List[Dict[str, Any]]] = None,
    repeat_units: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Chem.Mol]:
    """Construct an RDKit Mol from predicted graph dictionary with a 2D Conformer.

    Preserves exact geometric spatial coordinates while ensuring proper valence,
    stereochemistry, and RDKit atomLabel properties for substituents.
    """
    if not isinstance(mol_dict, dict):
        return None

    atoms = mol_dict.get("atoms") or []
    bonds = mol_dict.get("bonds") or []
    if not atoms:
        return None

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

        # Precompute atom degrees so wedge/dash bond tips always originate at the higher-degree chiral center
        atom_deg: Dict[int, int] = {}
        for b in bonds:
            if isinstance(b, (list, tuple)) and len(b) >= 2:
                u0, v0 = b[0], b[1]
            elif isinstance(b, dict):
                ep0 = b.get("endpoint_atoms", (b.get("source", b.get("u", 0)), b.get("target", b.get("v", 1))))
                u0, v0 = ep0[0], ep0[1]
            else:
                continue
            try:
                ui0, vi0 = int(u0), int(v0)
                atom_deg[ui0] = atom_deg.get(ui0, 0) + 1
                atom_deg[vi0] = atom_deg.get(vi0, 0) + 1
            except (TypeError, ValueError):
                continue

        # Build chemical bonds
        for b in bonds:
            if isinstance(b, (list, tuple)) and len(b) >= 2:
                u, v, order, b_str = b[0], b[1], (b[2] if len(b) > 2 else 1), ""
            elif isinstance(b, dict):
                ep = b.get("endpoint_atoms", (b.get("source", b.get("u", 0)), b.get("target", b.get("v", 1))))
                u, v = ep[0], ep[1]
                raw_ord = b.get("bond_type", b.get("order", b.get("type", 1)))
                b_str = str(raw_ord).lower() if isinstance(raw_ord, str) else ""
                order = BOND_STR_MAP.get(b_str, 1) if isinstance(raw_ord, str) else raw_ord
            else:
                continue

            try:
                u_i, v_i, ord_i = int(u), int(v), int(order)
            except (TypeError, ValueError):
                continue

            if u_i in atom_idx_map and v_i in atom_idx_map and u_i != v_i:
                ru, rv = atom_idx_map[u_i], atom_idx_map[v_i]
                is_dash = (ord_i == 6) or ("dash" in b_str) or ("hash" in b_str)
                is_wedge = (not is_dash) and ((ord_i == 5) or ("wedge" in b_str) or ("solid" in b_str))
                # Orient stereo bond so BeginAtom (narrow tip) is the chiral center (higher degree)
                if (is_dash or is_wedge) and atom_deg.get(v_i, 0) > atom_deg.get(u_i, 0):
                    ru, rv = rv, ru
                if not rw.GetBondBetweenAtoms(ru, rv):
                    b_type = BOND_TYPE_MAP.get(ord_i, Chem.BondType.SINGLE)
                    rw.AddBond(ru, rv, b_type)
                    b_obj = rw.GetBondBetweenAtoms(ru, rv)
                    if b_obj is not None:
                        if is_dash:
                            b_obj.SetBondDir(Chem.BondDir.BEGINDASH)
                        elif is_wedge:
                            b_obj.SetBondDir(Chem.BondDir.BEGINWEDGE)
                    if ord_i == 4:
                        rw.GetAtomWithIdx(ru).SetIsAromatic(True)
                        rw.GetAtomWithIdx(rv).SetIsAromatic(True)

        # Extract position variations & repeat units if not explicitly provided
        raw_cx = str(mol_dict.get("cxsmiles") or mol_dict.get("smiles") or "").strip()
        effective_pos_vars = list(pos_vars) if pos_vars is not None else list(mol_dict.get("position_variations") or [])
        effective_repeat_units = list(repeat_units) if repeat_units is not None else list(mol_dict.get("repeat_units") or [])
        if not effective_pos_vars and "m:" in raw_cx:
            effective_pos_vars = extract_position_variations(mol_dict, raw_cx)
        if not effective_repeat_units and "Sg:n:" in raw_cx:
            effective_repeat_units = extract_repeating_units(mol_dict, raw_cx)

        # Map atom indices in pos_vars
        mapped_pos_vars: List[Dict[str, Any]] = []
        for pv in effective_pos_vars:
            anc = pv.get("anchor_idx")
            cands = pv.get("ring_atoms") or pv.get("candidate_atoms") or []
            if anc in atom_idx_map:
                r_anc = atom_idx_map[anc]
                valid_cands = [atom_idx_map[c] for c in cands if c in atom_idx_map and atom_idx_map[c] != r_anc]
                if valid_cands:
                    mapped_pos_vars.append({
                        "anchor_idx": r_anc,
                        "ring_atoms": valid_cands,
                        "label": pv.get("label", ""),
                        "is_bond_endpoint": pv.get("is_bond_endpoint", False),
                    })

        # Safely detach bonds for variable position groups so solid bond doesn't lock to one candidate
        detach_pos_var_bonds_safe(rw, mapped_pos_vars)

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
            med_len = b_lengths[len(b_lengths) // 2] if b_lengths else (35.0 if any(coords[i][0] > 2.0 for i in coords) else 0.06)

            # Elastic bond length relaxation:
            # If two bonded atoms are predicted too close together, gently push them apart along their bond vector
            min_allowed_dist = med_len * 0.70
            for _ in range(3):
                for bond in mol.GetBonds():
                    u, v = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
                    p1 = coords.get(u, (0.0, 0.0))
                    p2 = coords.get(v, (0.0, 0.0))
                    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
                    d = math.hypot(dx, dy)
                    if d < 1e-4:
                        coords[v] = (p1[0] + min_allowed_dist, p1[1])
                    elif d < min_allowed_dist:
                        deficit = (min_allowed_dist - d) / 2.0
                        ux, uy = dx / d, dy / d
                        coords[u] = (p1[0] - ux * deficit, p1[1] - uy * deficit)
                        coords[v] = (p2[0] + ux * deficit, p2[1] + uy * deficit)

            # Push floating variable-position anchor atoms outside the ring if too close to centroid
            for pv in mapped_pos_vars:
                r_anc = pv["anchor_idx"]
                cands = pv["ring_atoms"]
                if not cands or r_anc not in coords:
                    continue
                rcx = sum(coords[c][0] for c in cands) / len(cands)
                rcy = sum(coords[c][1] for c in cands) / len(cands)
                ax, ay = coords[r_anc]
                dx, dy = ax - rcx, ay - rcy
                dist = math.hypot(dx, dy)
                min_dist = med_len * 1.55
                if dist < 1e-4:
                    coords[r_anc] = (rcx, rcy - min_dist)
                elif dist < min_dist:
                    coords[r_anc] = (rcx + (dx / dist) * min_dist, rcy + (dy / dist) * min_dist)

            scale = 1.5 / max(med_len, 1e-4)
            cx = sum(coords[i][0] for i in range(n_atoms)) / n_atoms
            cy = sum(coords[i][1] for i in range(n_atoms)) / n_atoms

            conf = Chem.Conformer(n_atoms)
            for i in range(n_atoms):
                px, py = coords.get(i, (0.0, 0.0))
                # Note: Invert Y so screen coords (+y down) match RDKit 2D (+y up)
                conf.SetAtomPosition(i, (float(px - cx) * scale, float(-(py - cy)) * scale, 0.0))

            mol.AddConformer(conf, assignId=True)

        if mapped_pos_vars:
            mol.SetProp("_markush_pos_vars", json.dumps(mapped_pos_vars))
        if effective_repeat_units:
            mol.SetProp("_markush_repeat_units", json.dumps(effective_repeat_units))
        if raw_cx:
            mol.SetProp("_raw_cxsmiles", raw_cx)

        mol = sanitize_mol_safe(mol)
        if mapped_pos_vars and not mol.HasProp("_markush_pos_vars"):
            mol.SetProp("_markush_pos_vars", json.dumps(mapped_pos_vars))
        if effective_repeat_units and not mol.HasProp("_markush_repeat_units"):
            mol.SetProp("_markush_repeat_units", json.dumps(effective_repeat_units))
        if raw_cx and not mol.HasProp("_raw_cxsmiles"):
            mol.SetProp("_raw_cxsmiles", raw_cx)
        if mol.GetNumConformers() > 0:
            try:
                Chem.AssignChiralTypesFromBondDirs(mol)
                Chem.AssignStereochemistry(mol, force=True)
            except (ValueError, RuntimeError) as e:
                log.debug("Conformer: chiral/stereochemistry assignment skipped: %s", e)
            except Exception as e:
                log.debug("Conformer: unexpected stereochemistry assignment failure: %s", e)

        return mol
    except Exception as e:
        log.warning("build_mol_with_coordinates failed: %s", e)
        return None
