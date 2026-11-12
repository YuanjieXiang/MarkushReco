# -*- coding: utf-8 -*-
"""Fast pre-flight sanity checks to reject degenerate hallucinated structures.

Autoregressive models (e.g. MolNexTR, Transformer OCSR) can hallucinate extreme token
repetitions resulting in invalid chemical multigraphs (e.g. 400+ rings, degree 27 atoms,
or ring closure indices up to %74678). Passing these into RDKit path enumerators
(RDKFingerprint, MCS) causes combinatorial path explosion (O(d^L)) and memory exhaustion.
"""

from __future__ import annotations

import logging
from rdkit import Chem

logger = logging.getLogger(__name__)


def is_degenerate_mol(mol: Chem.Mol | None) -> bool:
    """Check if an RDKit molecule topology is degenerate and unsafe for path/MCS algorithms.

    Returns True if:
    - Atom count > 250 or Bond count > 250 (benchmark GT maximums are 161 and 172).
    - Any atom degree > 8 (real organic chemistry maximum valence is 6-8).
    - Ring count > 40 (benchmark GT maximum is 31).
    - Dense multigraph ratio: bonds > 2.5 * atoms (when atoms > 20).
    """
    if mol is None:
        return True
    num_atoms = mol.GetNumAtoms()
    if num_atoms > 250:
        return True
    num_bonds = mol.GetNumBonds()
    if num_bonds > 250:
        return True
    if num_atoms > 20 and num_bonds > 2.5 * num_atoms:
        return True
    for a in mol.GetAtoms():
        if a.GetDegree() > 8:
            return True
    try:
        rings = mol.GetRingInfo().AtomRings()
        if len(rings) > 40:
            return True
    except Exception:
        return True
    return False


def is_degenerate_cxsmiles(cx: str) -> bool:
    """Check if CXSMILES string indicates a degenerate autoregressive hallucination.

    Returns True if:
    - String length exceeds 2000 characters (benchmark GT maximum is ~1150).
    - Or RDKit parsing yields a degenerate topology (atoms/bonds > 250, rings > 40, degree > 8).
    """
    if not cx:
        return False
    if len(cx) > 2000:
        return True
    smi = cx.split("|")[0]
    try:
        params = Chem.SmilesParserParams()
        params.sanitize = False
        mol = Chem.MolFromSmiles(smi, params)
        if mol is not None and is_degenerate_mol(mol):
            return True
    except Exception:
        pass
    return False
