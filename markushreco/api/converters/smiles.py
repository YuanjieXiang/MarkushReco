# -*- coding: utf-8 -*-
"""
Standard SMILES Format Converter for MolGraph.
"""

from __future__ import annotations
import logging
from rdkit import Chem
from markushreco.api.schema import MolGraph

log = logging.getLogger(__name__)


def molgraph_to_smiles(graph: MolGraph) -> str:
    """将标准 MolGraph 转换为标准 canonical SMILES"""
    if not graph.atoms:
        return ""


    try:
        mol = Chem.RWMol()
        idx_map = {}
        for a in graph.atoms:
            sym = a.symbol
            if sym in ("*", "[_AP]", "R", "R1", "R2", "R3", "R4"):
                atom = Chem.Atom(0)
            else:
                parsed_atom = None
                try:
                    m = Chem.MolFromSmiles(sym)
                    if m and m.GetNumAtoms() == 1:
                        parsed_atom = Chem.Atom(m.GetAtomWithIdx(0))
                except Exception:
                    pass
                if parsed_atom is not None:
                    atom = parsed_atom
                else:
                    clean_sym = sym.strip("[]")
                    try:
                        atom = Chem.Atom(clean_sym)
                    except Exception:
                        atom = Chem.Atom(6)
            if a.charge and atom.GetFormalCharge() == 0:
                atom.SetFormalCharge(a.charge)
            idx_map[a.id] = mol.AddAtom(atom)

        b_map = {
            1: Chem.BondType.SINGLE,
            2: Chem.BondType.DOUBLE,
            3: Chem.BondType.TRIPLE,
            4: Chem.BondType.AROMATIC,
        }
        for b in graph.bonds:
            if b.u in idx_map and b.v in idx_map and b.u != b.v:
                bt = b_map.get(b.order, Chem.BondType.SINGLE)
                try:
                    mol.AddBond(idx_map[b.u], idx_map[b.v], bt)
                except Exception:
                    pass

        Chem.SanitizeMol(
            mol,
            sanitizeOps=Chem.SANITIZE_ALL ^ Chem.SANITIZE_KEKULIZE ^ Chem.SANITIZE_SETAROMATICITY,
        )
        return Chem.MolToSmiles(mol)
    except Exception as e:
        log.warning(f"molgraph_to_smiles conversion failed: {e}")
        return ""
