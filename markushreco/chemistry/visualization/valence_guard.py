# -*- coding: utf-8 -*-
"""Valence Guard & Aromaticity Preserver for Markush Visualization.

Handles non-destructive bond severance, dummy atom handling, and aromaticity
guarding when preparing Markush structures (especially variable position `m:`
and repeating unit `Sg:` groups) for RDKit depiction.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Set, Tuple

from rdkit import Chem
from .gt_cleaner import compute_substituent_formula_label

log = logging.getLogger(__name__)


def detach_pos_var_bonds_safe(
    rw: Chem.RWMol,
    pos_vars: List[Dict[str, Any]],
) -> None:
    """Safely detach solid bonds between variable-position anchors and candidate ring atoms.
    
    Guards aromatic ring electron balance and explicit valences so RDKit Kekulization
    and Sanitization do not fail.
    """
    if not pos_vars or rw.GetNumAtoms() == 0:
        return

    n_atoms = rw.GetNumAtoms()

    for pv in pos_vars:
        anc = pv.get("anchor_idx")
        cands = pv.get("ring_atoms") or pv.get("candidate_atoms") or []
        if anc is None:
            continue
        try:
            r_anc = int(anc)
        except (TypeError, ValueError):
            continue

        if not (0 <= r_anc < n_atoms):
            continue

        anc_atom = rw.GetAtomWithIdx(r_anc)

        # If anchor atom would be left with 0 bonds after severing variable bonds,
        # preserve its chemical substituent identity dynamically (e.g. O -> OH, S -> SH, N -> NH2)
        if not anc_atom.HasProp("atomLabel"):
            anc_bonds = list(anc_atom.GetBonds())
            cands_set = set(int(c) for c in cands if 0 <= int(c) < n_atoms)
            anc_ring_bonds = [b for b in anc_bonds if b.GetOtherAtomIdx(r_anc) in cands_set]
            if len(anc_bonds) == len(anc_ring_bonds) and len(anc_bonds) > 0:
                lbl = compute_substituent_formula_label(anc_atom)
                anc_atom.SetProp("atomLabel", lbl)

        for rc in cands:
            try:
                rc_i = int(rc)
            except (TypeError, ValueError):
                continue

            if not (0 <= rc_i < n_atoms) or rc_i == r_anc:
                continue

            # Check if there is an explicit bond to sever
            bond = rw.GetBondBetweenAtoms(r_anc, rc_i)
            if bond is None:
                continue

            # Remember aromaticity and charge of candidate ring atom
            cand_atom = rw.GetAtomWithIdx(rc_i)
            cand_is_aromatic = cand_atom.GetIsAromatic()
            cand_sym = cand_atom.GetSymbol()

            # Sever the dummy solid bond
            rw.RemoveBond(r_anc, rc_i)

            # Guard candidate ring atom valence & aromaticity
            if cand_is_aromatic:
                cand_atom.SetIsAromatic(True)
                cand_atom.SetNoImplicit(False)
                # For standard aromatic carbon, removing an exocyclic bond restores standard CH
                if cand_sym == "C":
                    cand_atom.SetNumExplicitHs(0)
            else:
                cand_atom.SetNoImplicit(False)

        # Guard anchor atom valence
        anc_atom.SetNoImplicit(False)


def sanitize_mol_safe(mol: Chem.Mol) -> Chem.Mol:
    """Sanitize RDKit molecule with layered fallback guards to avoid kekulization crashes."""
    try:
        mol.UpdatePropertyCache(strict=False)
        Chem.SanitizeMol(mol)
        return mol
    except Exception as e_strict:
        log.debug("Standard SanitizeMol failed (%s), attempting aromaticity-preserving fallback", e_strict)

    try:
        mol.UpdatePropertyCache(strict=False)
        Chem.SanitizeMol(
            mol,
            sanitizeOps=Chem.SANITIZE_ALL ^ Chem.SANITIZE_KEKULIZE ^ Chem.SANITIZE_SETAROMATICITY,
        )
        return mol
    except Exception as e_fallback:
        log.debug("Fallback SanitizeMol failed (%s), proceeding without full sanitization", e_fallback)

    return mol
