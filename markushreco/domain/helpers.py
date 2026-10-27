# -*- coding: utf-8 -*-
"""Auxiliary Parsing and Conversion Helpers for Domain Molecule Entities."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


def normalize_entity_list(items: Optional[List[Any]]) -> List[Dict[str, Any]]:
    """Convert a sequence of dictionaries or Schema models into plain dictionaries."""
    if not items:
        return []
    return [item.to_dict() if hasattr(item, "to_dict") else dict(item) for item in items]


def parse_topology_from_cxsmiles(
    cxsmi: str,
    smi: str = "",
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Extract atoms, bonds, and position variations from CXSMILES string."""
    atoms: List[Dict[str, Any]] = []
    bonds: List[Dict[str, Any]] = []
    pv: List[Dict[str, Any]] = []
    if not cxsmi:
        return atoms, bonds, pv

    try:
        from rdkit import Chem
        p = Chem.SmilesParserParams()
        p.strictCXSMILES, p.sanitize = False, False
        mol = Chem.MolFromSmiles(cxsmi, p)
        if mol is None and smi:
            mol = Chem.MolFromSmiles(smi, p)
        if mol is not None:
            cx_labels: List[str] = []
            if "|" in cxsmi:
                m_lbl = re.search(r"\$([^$]*)\$", cxsmi)
                if m_lbl:
                    cx_labels = [x.strip() for x in m_lbl.group(1).split(";")]
            for idx, atom in enumerate(mol.GetAtoms()):
                sym = atom.GetSymbol()
                lbl = cx_labels[idx].strip("[] ") if idx < len(cx_labels) and cx_labels[idx] else (
                    atom.GetProp("atomLabel") if atom.HasProp("atomLabel") else None
                )
                is_ap = (sym in ("*", "[*]") or (lbl is not None and lbl.upper() in ("*", "[*]", "_AP", "AP")))
                atoms.append({
                    "id": idx, "symbol": sym, "atom_symbol": sym, "charge": atom.GetFormalCharge(),
                    "label": lbl, "is_attachment_point": is_ap, "x": 0.0, "y": 0.0,
                })
            for bond in mol.GetBonds():
                u, v = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
                order = int(bond.GetBondTypeAsDouble())
                bonds.append({"id": bond.GetIdx(), "endpoint_atoms": (u, v), "u": u, "v": v, "order": order, "type": order})
    except Exception as e:
        logger.debug("parse_topology_from_cxsmiles: RDKit parse error: %s", e)

    if "|" in cxsmi:
        ext = cxsmi.split("|")[1]
        for m in re.finditer(r"\bm:(\d+):([0-9.]+)", ext):
            try:
                anc = int(m.group(1))
                cands = [int(x) for x in m.group(2).split(".") if x.isdigit()]
                if cands:
                    pv.append({"anchor_idx": anc, "candidate_atoms": cands, "ring_atoms": cands})
            except Exception:
                pass
    return atoms, bonds, pv


def recompute_pruned_cxsmiles(
    atoms: List[Any],
    bonds: List[Any],
    repeat_units: List[Any],
    position_variations: List[Any],
    attachment_points: List[Any],
    fallback_cxsmiles: str,
) -> str:
    """Safely recalculate CXSMILES after placeholder pruning."""
    try:
        from markushreco.chemistry.serialization.convert2cxsmiles import convert_to_cxsmiles
        cxsmi = convert_to_cxsmiles(
            {"atoms": atoms, "bonds": bonds},
            repeat_units,
            position_variations,
            attachment_points=attachment_points,
        )
        return cxsmi or fallback_cxsmiles
    except Exception:
        return fallback_cxsmiles


__all__ = [
    "normalize_entity_list",
    "parse_topology_from_cxsmiles",
    "recompute_pruned_cxsmiles",
]
