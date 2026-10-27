# -*- coding: utf-8 -*-
"""Heuristic Chemical Repair Engine.

Provides automatic remediation for common model artifacts:
1. Pruning disconnected single-atom noise
2. Balancing quaternary nitrogen formal charges
3. Deduplicating and downgrading hypervalent carbon bonds
"""

from __future__ import annotations

import copy
import logging
from typing import Any, Dict, List, Set, Tuple

from markushreco.core.constants import UPPER_TO_ELEMENT_SYMBOL, is_markush_rgroup_label
from .helpers import COMMON_SALTS, parse_bond_order, parse_endpoints

logger = logging.getLogger(__name__)


def prune_disconnected_noise(
    atoms: List[Dict[str, Any]],
    bonds: List[Dict[str, Any]],
    pv: List[Dict[str, Any]],
    ap: List[Dict[str, Any]],
    ru: List[Dict[str, Any]],
    repairs: List[str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Prune isolated artifact atoms without connectivity, preserving salts and Markush anchors."""
    if len(atoms) <= 1:
        return atoms, bonds, pv, ap, ru

    deg_map = {i: 0 for i in range(len(atoms))}
    id_map = {a.get("id", i): i for i, a in enumerate(atoms)}
    for b in bonds:
        u_raw, v_raw = parse_endpoints(b)
        u_idx, v_idx = id_map.get(u_raw), id_map.get(v_raw)
        if u_idx is not None and v_idx is not None and u_idx != v_idx:
            deg_map[u_idx] += 1
            deg_map[v_idx] += 1

    prot: Set[int] = set()
    for idx, a in enumerate(atoms):
        raw_sym = str(a.get("symbol") or a.get("atom_symbol") or a.get("label") or "C")
        clean_sym = raw_sym.strip("[] ")
        sym = UPPER_TO_ELEMENT_SYMBOL.get(clean_sym.upper(), clean_sym.capitalize())
        if clean_sym in ("*", "_AP", "AP") or a.get("is_attachment_point") or is_markush_rgroup_label(raw_sym) or sym in COMMON_SALTS:
            prot.add(idx)

    for p in pv:
        prot.add(id_map.get(p.get("anchor_idx"), -1))
        for c in p.get("candidate_atoms", []):
            prot.add(id_map.get(c, -1))
    for a in ap:
        prot.add(id_map.get(a.get("atom_id"), -1))

    noise_idx = {i for i, d in deg_map.items() if d == 0 and i not in prot}
    if not noise_idx or len(noise_idx) >= len(atoms):
        return atoms, bonds, pv, ap, ru

    old_to_new, new_atoms = {}, []
    for i, a in enumerate(atoms):
        if i not in noise_idx:
            new_idx = len(new_atoms)
            old_to_new[i] = new_idx
            old_id = a.get("id")
            if old_id is not None:
                old_to_new[old_id] = new_idx
            a["id"] = new_idx
            new_atoms.append(a)

    new_bonds = []
    for b in bonds:
        u_raw, v_raw = parse_endpoints(b)
        if u_raw in old_to_new and v_raw in old_to_new:
            b["u"] = old_to_new[u_raw]
            b["v"] = old_to_new[v_raw]
            b["endpoint_atoms"] = (old_to_new[u_raw], old_to_new[v_raw])
            new_bonds.append(b)

    new_pv = []
    for p in pv:
        anc = p.get("anchor_idx")
        if anc in old_to_new:
            p["anchor_idx"] = old_to_new[anc]
            p["candidate_atoms"] = [old_to_new[c] for c in p.get("candidate_atoms", []) if c in old_to_new]
            p["ring_atoms"] = [old_to_new[c] for c in p.get("ring_atoms", []) if c in old_to_new]
            new_pv.append(p)

    new_ap = []
    for a in ap:
        aid = a.get("atom_id")
        if aid in old_to_new:
            a["atom_id"] = old_to_new[aid]
            new_ap.append(a)

    for r in ru:
        if "atom_ids" in r:
            r["atom_ids"] = [old_to_new[c] for c in r.get("atom_ids", []) if c in old_to_new]
        if "inside_atoms" in r:
            r["inside_atoms"] = [old_to_new[c] for c in r.get("inside_atoms", []) if c in old_to_new]

    repairs.append(f"Pruned {len(noise_idx)} disconnected noise atom(s): {sorted(list(noise_idx))}")
    return new_atoms, new_bonds, new_pv, new_ap, ru


def repair_quaternary_nitrogens(
    atoms: List[Dict[str, Any]],
    bonds: List[Dict[str, Any]],
    repairs: List[str],
) -> None:
    """Assign formal charge +1 to neutral 4-coordinate / valence>=4 nitrogen atoms."""
    atom_bonds: Dict[int, List[Dict[str, Any]]] = {}
    for b in bonds:
        u, v = parse_endpoints(b)
        atom_bonds.setdefault(u, []).append(b)
        atom_bonds.setdefault(v, []).append(b)

    for idx, atom in enumerate(atoms):
        raw_sym = str(atom.get("symbol") or atom.get("atom_symbol") or "").strip("[]").upper()
        if raw_sym == "N":
            chg = int(atom.get("charge", atom.get("formal_charge", 0)))
            atom_id = atom.get("id", idx)
            if idx == atom_id:
                n_bonds = atom_bonds.get(idx, [])
            else:
                seen_bonds: Set[int] = set()
                n_bonds = []
                for b in atom_bonds.get(idx, []) + atom_bonds.get(atom_id, []):
                    b_id = id(b)
                    if b_id not in seen_bonds:
                        seen_bonds.add(b_id)
                        n_bonds.append(b)
            n_val = sum(parse_bond_order(b) for b in n_bonds)
            if chg == 0 and (len(n_bonds) == 4 or n_val >= 4.0):
                atom["charge"] = 1
                atom["formal_charge"] = 1
                repairs.append(f"Balanced quaternary nitrogen charge at atom {atom_id} to +1")


def repair_hypervalent_carbons(
    atoms: List[Dict[str, Any]],
    bonds: List[Dict[str, Any]],
    max_carbon_valence: int,
    repairs: List[str],
) -> List[Dict[str, Any]]:
    """Deduplicate coincident bonds and downgrade double bonds to single on hypervalent carbons."""
    seen_pairs: Dict[Tuple[int, int], Dict[str, Any]] = {}
    unique_bonds = []
    for b in bonds:
        u, v = parse_endpoints(b)
        pair = (min(u, v), max(u, v))
        if pair in seen_pairs:
            repairs.append(f"Removed duplicate bond between atoms {pair[0]} and {pair[1]}")
        else:
            seen_pairs[pair] = b
            unique_bonds.append(b)
    bonds = unique_bonds

    atom_bonds: Dict[int, List[Dict[str, Any]]] = {}
    for b in bonds:
        u, v = parse_endpoints(b)
        atom_bonds.setdefault(u, []).append(b)
        atom_bonds.setdefault(v, []).append(b)

    for idx, atom in enumerate(atoms):
        raw_sym = str(atom.get("symbol") or atom.get("atom_symbol") or atom.get("label") or "C").strip("[]").upper()
        if raw_sym == "C":
            atom_id = atom.get("id", idx)
            if idx == atom_id:
                c_bonds = atom_bonds.get(idx, [])
            else:
                seen_bonds: Set[int] = set()
                c_bonds = []
                for b in atom_bonds.get(idx, []) + atom_bonds.get(atom_id, []):
                    b_id = id(b)
                    if b_id not in seen_bonds:
                        seen_bonds.add(b_id)
                        c_bonds.append(b)
            val = sum(parse_bond_order(b) for b in c_bonds)
            if val > max_carbon_valence:
                for b in c_bonds:
                    if val <= max_carbon_valence:
                        break
                    bo = parse_bond_order(b)
                    if bo > 1.0:
                        b["order"] = 1
                        if "type" in b:
                            b["type"] = 1
                        if "bond_type" in b:
                            b["bond_type"] = "single"
                        val -= (bo - 1.0)
                        repairs.append(f"Downgraded double bond on hypervalent carbon {atom_id} to single bond")
    return bonds


def sanitize_and_repair_molecule(
    molecule: Any,
    max_carbon_valence: int = 4,
    prune_single_atom_noise: bool = True,
) -> Any:
    """Core dispatch function for heuristic chemical sanitization and auto-repair."""
    from markushreco.domain.helpers import parse_topology_from_cxsmiles, recompute_pruned_cxsmiles
    from markushreco.domain.molecule import MarkushMolecule

    if isinstance(molecule, str):
        mol = MarkushMolecule.from_cxsmiles(molecule)
        rep = sanitize_and_repair_molecule(mol, max_carbon_valence, prune_single_atom_noise)
        return rep.cxsmiles or rep.smiles

    is_mol_obj = isinstance(molecule, MarkushMolecule)
    if is_mol_obj:
        target = copy.deepcopy(molecule)
        if not target.atoms and (target.cxsmiles or target.smiles):
            target.atoms, target.bonds, p_pv = parse_topology_from_cxsmiles(target.cxsmiles, target.smiles)
            if not target.position_variations:
                target.position_variations = p_pv
        atoms, bonds = target.atoms, target.bonds
        pv, ap, ru = target.position_variations, target.attachment_points, target.repeat_units
        brackets, meta = target.brackets, target.metadata
    elif isinstance(molecule, dict):
        target = copy.deepcopy(molecule)
        atoms = target.setdefault("atoms", [])
        bonds = target.setdefault("bonds", [])
        pv = target.setdefault("position_variations", [])
        ap = target.setdefault("attachment_points", [])
        ru = target.setdefault("repeat_units", [])
        brackets = target.setdefault("brackets", [])
        meta = target.setdefault("metadata", {})
    else:
        return molecule

    repairs: List[str] = list(meta.get("repairs", []))

    if prune_single_atom_noise:
        atoms, bonds, pv, ap, ru = prune_disconnected_noise(atoms, bonds, pv, ap, ru, repairs)

    repair_quaternary_nitrogens(atoms, bonds, repairs)
    bonds = repair_hypervalent_carbons(atoms, bonds, max_carbon_valence, repairs)

    meta["repairs"] = repairs
    if is_mol_obj:
        target.atoms, target.bonds = atoms, bonds
        target.position_variations, target.attachment_points = pv, ap
        target.repeat_units, target.brackets, target.metadata = ru, brackets, meta
        if repairs and (target.cxsmiles or target.smiles):
            new_cx = recompute_pruned_cxsmiles(atoms, bonds, ru, pv, ap, target.cxsmiles or target.smiles)
            if new_cx:
                target.cxsmiles = new_cx
                target.smiles = new_cx.split("|")[0].strip() if "|" in new_cx else new_cx
        return target

    target["atoms"], target["bonds"] = atoms, bonds
    target["position_variations"], target["attachment_points"] = pv, ap
    target["repeat_units"], target["brackets"], target["metadata"] = ru, brackets, meta
    if repairs and ("cxsmiles" in target or "smiles" in target):
        new_cx = recompute_pruned_cxsmiles(atoms, bonds, ru, pv, ap, target.get("cxsmiles", target.get("smiles", "")))
        if new_cx:
            target["cxsmiles"] = new_cx
            target["smiles"] = new_cx.split("|")[0].strip() if "|" in new_cx else new_cx
    return target


__all__ = ["sanitize_and_repair_molecule"]
