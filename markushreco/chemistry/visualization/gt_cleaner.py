# -*- coding: utf-8 -*-
"""Ground Truth (GT) CXSMILES Cleaner and Virtual Carbon Pruner.

Decoupled core module in markushreco.chemistry.visualization.
Benchmark GT CXSMILES strings (e.g. from ChemAxon / IP5 benchmark) often insert
virtual dummy carbons (such as `C[1*]` or `NC`) to represent variable position
lines to rings. This module cleanly detects and eliminates these virtual carbon
placeholders, remapping the variable position anchor directly to the real
substituent atom (e.g. `R` or `NH2`) before 2D depiction.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Set, Tuple

from rdkit import Chem

from markushreco.chemistry.depict import _parse_cx_or_smiles
from .markush_svg_overlay import extract_position_variations, extract_repeating_units

log = logging.getLogger(__name__)


def resolve_atom_label_direct(atom: Chem.Atom) -> str:
    """Resolve atom label directly without adding implicit hydrogens ("preserve literal representation as-is")."""
    if atom.HasProp("atomLabel"):
        return str(atom.GetProp("atomLabel"))
    sym = atom.GetSymbol()
    if sym not in ("C", "*"):
        return sym
    return ""


compute_substituent_formula_label = resolve_atom_label_direct


def clean_gt_cxsmiles_molecule(
    gt_cx: str,
) -> Tuple[Optional[Chem.Mol], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Parse GT CXSMILES and prune dummy virtual carbons from variable position groups.

    :param gt_cx: Raw GT CXSMILES string.
    :return: (clean_mol, clean_pos_vars, clean_repeat_units)
    """
    if not gt_cx or not isinstance(gt_cx, str):
        return None, [], []

    mol = _parse_cx_or_smiles(gt_cx)
    if mol is None:
        return None, [], []

    pos_vars = extract_position_variations(None, gt_cx)
    rep_units = extract_repeating_units(None, gt_cx)
    if not pos_vars:
        return mol, pos_vars, rep_units

    rw = Chem.RWMol(mol)
    dead_atoms: Set[int] = set()
    remapped_pvs: List[Dict[str, Any]] = []

    for pv in pos_vars:
        anc = pv.get("anchor_idx")
        cands = set(pv.get("ring_atoms") or [])
        if anc is None or anc >= rw.GetNumAtoms():
            remapped_pvs.append(dict(pv))
            continue

        anc_atom = rw.GetAtomWithIdx(anc)
        neighbors = [b.GetOtherAtomIdx(anc) for b in anc_atom.GetBonds()]

        # Check if anchor is a degree-1 virtual dummy anchor pointing outside the candidate ring
        if len(neighbors) == 1:
            subst_root = neighbors[0]
            if subst_root not in cands:
                anc_lbl = anc_atom.GetProp("atomLabel") if anc_atom.HasProp("atomLabel") else ""
                is_unlabeled_anc = (not anc_lbl) or (anc_lbl.upper() in ("*", "[*]", "_AP", "[_AP]", "AP"))
                # Virtual anchor: symbol is * (wildcard) or C (unlabeled virtual carbon)
                if is_unlabeled_anc and (anc_atom.GetAtomicNum() in (0, 6)):
                    dead_atoms.add(anc)
                    new_pv = dict(pv)
                    new_pv["anchor_idx"] = subst_root
                    subst_atom = rw.GetAtomWithIdx(subst_root)
                    if subst_atom.HasProp("atomLabel"):
                        new_pv["label"] = subst_atom.GetProp("atomLabel")
                    else:
                        subst_nbs = [b.GetOtherAtomIdx(subst_root) for b in subst_atom.GetBonds()]
                        if len(subst_nbs) == 1:
                            lbl = compute_substituent_formula_label(subst_atom)
                            subst_atom.SetProp("atomLabel", lbl)
                            new_pv["label"] = lbl
                    remapped_pvs.append(new_pv)
                    continue

        remapped_pvs.append(dict(pv))

    if not dead_atoms:
        return mol, pos_vars, rep_units

    # Remove bonds connecting dead atoms first
    for da in dead_atoms:
        for b in list(rw.GetAtomWithIdx(da).GetBonds()):
            rw.RemoveBond(b.GetBeginAtomIdx(), b.GetEndAtomIdx())

    # Build old-to-new index mapping
    old_to_new: Dict[int, int] = {}
    curr_new = 0
    for old_idx in range(mol.GetNumAtoms()):
        if old_idx not in dead_atoms:
            old_to_new[old_idx] = curr_new
            curr_new += 1

    # Remove atoms in descending index order
    for da in sorted(dead_atoms, reverse=True):
        rw.RemoveAtom(da)

    # Remap position variations
    final_pvs: List[Dict[str, Any]] = []
    for pv in remapped_pvs:
        anc = pv["anchor_idx"]
        if anc in old_to_new:
            new_pv = dict(pv)
            new_pv["anchor_idx"] = old_to_new[anc]
            new_pv["ring_atoms"] = [old_to_new[c] for c in pv["ring_atoms"] if c in old_to_new]
            final_pvs.append(new_pv)

    # Remap repeating units
    final_rus: List[Dict[str, Any]] = []
    for ru in rep_units:
        new_ru = dict(ru)
        new_ru["atom_indices"] = [old_to_new[c] for c in ru.get("atom_indices", []) if c in old_to_new]
        final_rus.append(new_ru)

    clean_mol = rw.GetMol()
    return clean_mol, final_pvs, final_rus
