#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Canonicalization utilities for Markush CXSMILES structures.

Provides standalone CXSMILES canonicalization with position-variation (m:)
index remapping, as well as deterministic graph canonical signatures.
"""

from __future__ import annotations

import re
from typing import Any

from rdkit import Chem, RDLogger

from markushreco.eval.markush_graph import (
    canonical_markush_equal,
    canonical_markush_signature,
    rdkit_canonical_markush_equal,
    rdkit_canonical_markush_signature,
)

RDLogger.DisableLog("rdApp.*")

_RE_M_SECTION = re.compile(r"(?:^|,)m:(\d+):([0-9.]+)")


def canonicalize_markush(cxsmiles: str | None, verbose: bool = False) -> str | None:
    """Canonicalize a Markush CXSMILES string and remap position variation atom indices.

    This function normalizes the core SMILES representation using RDKit's canonicalizer
    while tracking atom order permutations and remapping the CXSMILES `m:` section indices
    (connector atom and ring atoms) so that equivalent structures produce identical
    canonical CXSMILES.

    Parameters
    ----------
    cxsmiles : str or None
        Input Markush CXSMILES string.
    verbose : bool, default=False
        If True, log debug information during remapping.

    Returns
    -------
    str or None
        Canonicalized CXSMILES string, or None if parsing / index remapping failed.
    """
    if not cxsmiles or not isinstance(cxsmiles, str):
        return None

    cxsmiles = cxsmiles.strip()
    if not cxsmiles:
        return None

    parser_params = Chem.SmilesParserParams()
    parser_params.strictCXSMILES = False
    parser_params.sanitize = False
    parser_params.removeHs = False
    molecule = Chem.MolFromSmiles(cxsmiles, parser_params)
    if molecule is None:
        return None

    # Get canonical CXSMILES from RDKit
    try:
        canonical_cxsmiles = Chem.MolToCXSmiles(molecule)
    except Exception:
        return None

    # RDKit may emit broken m-section placeholders ("m:eu:::") when it cannot remap indices.
    canonical_cxsmiles = canonical_cxsmiles.replace(",m:eu:::", "").replace("m:eu:::,", "")

    # MolToSmiles sets the "_smilesAtomOutputOrder" property on the molecule
    try:
        Chem.MolToSmiles(molecule)
        order_prop = molecule.GetProp("_smilesAtomOutputOrder")
        order_ints = [int(x) for x in order_prop.strip("[]").split(",") if x.strip()]
        smi_to_smicanon_i_mapping = {
            orig_i: canon_i for canon_i, orig_i in enumerate(order_ints)
        }
    except Exception:
        # Fallback if order cannot be retrieved
        smi_to_smicanon_i_mapping = {i: i for i in range(molecule.GetNumAtoms())}

    if verbose:
        print(f"[canonicalize_markush] Canonical core: {canonical_cxsmiles}")
        print(f"[canonicalize_markush] Atom mapping: {smi_to_smicanon_i_mapping}")

    if "|" not in cxsmiles:
        return canonical_cxsmiles

    # Extract original extension
    ext = cxsmiles.split("|")[1]
    m_matches = list(_RE_M_SECTION.finditer(ext))
    if not m_matches:
        return canonical_cxsmiles

    new_sections: list[str] = []
    for m in m_matches:
        try:
            atom_connector_idx = int(m.group(1))
            ring_atoms_indices = [int(x) for x in m.group(2).split(".") if x]
        except ValueError:
            return None

        if atom_connector_idx not in smi_to_smicanon_i_mapping:
            if verbose:
                print(f"Connector index {atom_connector_idx} not in mapping")
            return None

        if any(i not in smi_to_smicanon_i_mapping for i in ring_atoms_indices):
            if verbose:
                print(f"Ring atom indices {ring_atoms_indices} not all in mapping")
            return None

        canon_connector = smi_to_smicanon_i_mapping[atom_connector_idx]
        canon_rings = sorted(smi_to_smicanon_i_mapping[i] for i in ring_atoms_indices)
        ring_str = ".".join(str(i) for i in canon_rings)
        new_sections.append(f"m:{canon_connector}:{ring_str}")

    # Sort remapped m-sections for deterministic ordering
    new_sections.sort()

    if new_sections:
        if "|" in canonical_cxsmiles:
            # Insert before trailing pipe
            prefix = canonical_cxsmiles[:-1]
            if prefix.endswith("|"):
                canonical_cxsmiles = prefix + ",".join(new_sections) + "|"
            else:
                canonical_cxsmiles = prefix + "," + ",".join(new_sections) + "|"
        else:
            canonical_cxsmiles = canonical_cxsmiles + " |" + ",".join(new_sections) + "|"

    return canonical_cxsmiles


__all__ = [
    "canonicalize_markush",
    "canonical_markush_signature",
    "canonical_markush_equal",
    "rdkit_canonical_markush_signature",
    "rdkit_canonical_markush_equal",
]
