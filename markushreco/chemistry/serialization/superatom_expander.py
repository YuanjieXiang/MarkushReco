# -*- coding: utf-8 -*-
"""
MarkushReco - Superatom Expander Facade.
Thin bridge connecting convert2cxsmiles to markushreco.chemistry.substituents.geometry.
All chemical parsing and geometry-aware valence allocations are native to substituent_text.
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from rdkit import Chem

from markushreco.chemistry.substituents.geometry import (
    analyze_condensed_formula_topology,
    formula_to_multilink_smiles,
    compute_relative_direction,
    assign_external_bonds_by_geometry as _assign_bonds_geom,
    expand_condensed_superatom_in_mol,
)


@dataclass
class SuperatomSpec:
    symbol: str
    sub_atoms: List[str]
    valences: List[int]
    internal_bonds: List[Tuple[int, int, Chem.BondType]]
    external_capacities: List[int]
    ideal_vectors: List[Tuple[float, float]]
    primary_idx: int = 0


def get_superatom_spec(symbol: str) -> Optional[SuperatomSpec]:
    """Dynamically derive SuperatomSpec from substituent_text topology analysis."""
    if not symbol:
        return None
    s = str(symbol).strip()
    if s.startswith('[') and s.endswith(']'):
        s = s[1:-1].strip()

    topo = analyze_condensed_formula_topology(s)
    if not topo:
        return None
    heavy_atoms, capacities, ideal_vectors = topo
    if len(heavy_atoms) <= 1:
        return None

    # Derive linear backbone internal bonds
    internal_bonds = [
        (i, i + 1, Chem.BondType.SINGLE) for i in range(len(heavy_atoms) - 1)
    ]
    # Rough standard valences
    valences = [
        capacities[i] + (1 if i in (0, len(heavy_atoms) - 1) else 2)
        for i in range(len(heavy_atoms))
    ]

    return SuperatomSpec(
        symbol=s,
        sub_atoms=heavy_atoms,
        valences=valences,
        internal_bonds=internal_bonds,
        external_capacities=capacities,
        ideal_vectors=ideal_vectors,
        primary_idx=0,
    )


def is_multi_attachment_superatom(symbol: str) -> bool:
    """Check if the atom symbol is a multi-attachment superatom via substituent_text."""
    spec = get_superatom_spec(symbol)
    return spec is not None and sum(spec.external_capacities) > 1


def generate_superatom_attachment_smiles(symbol: str, num_bonds: int) -> str:
    """Delegate to substituent_text.geometry.formula_to_multilink_smiles."""
    smi = formula_to_multilink_smiles(symbol, num_bonds)
    return smi if smi else str(symbol)


def assign_external_bonds_by_geometry(
    superatom_pos: Tuple[float, float],
    neighbor_items: List[Tuple[Any, Tuple[float, float]]],
    spec_or_formula: Any,
) -> Dict[Any, int]:
    """Delegate to substituent_text.geometry.assign_external_bonds_by_geometry."""
    return _assign_bonds_geom(superatom_pos, neighbor_items, spec_or_formula)


def expand_superatom_in_mol(
    mol: Chem.RWMol,
    orig_idx: int,
    spec: Any,
    orig_to_main_idx: Dict[int, int],
    orig_to_all_idx: Dict[int, List[int]],
) -> List[int]:
    """Delegate to substituent_text.geometry.expand_condensed_superatom_in_mol."""
    sym = spec.symbol if hasattr(spec, 'symbol') else str(spec)
    sub_indices = expand_condensed_superatom_in_mol(
        mol, orig_idx, sym, orig_to_main_idx, orig_to_all_idx
    )
    return sub_indices or []


def extract_bond_endpoints(b: Any) -> Optional[Tuple[int, int]]:
    """Robustly extract (u, v) atom index endpoints from diverse bond representations."""
    if isinstance(b, dict):
        ep = b.get('endpoint_atoms')
        if ep is not None and len(ep) >= 2:
            return int(ep[0]), int(ep[1])
        u = b.get('source', b.get('atom1', b.get('u')))
        v = b.get('target', b.get('atom2', b.get('v')))
        if u is not None and v is not None:
            return int(u), int(v)
    elif isinstance(b, (list, tuple)) and len(b) >= 2:
        return int(b[0]), int(b[1])
    else:
        ep = getattr(b, 'endpoint_atoms', None)
        if ep is not None and len(ep) >= 2:
            return int(ep[0]), int(ep[1])
        u = getattr(b, 'source', getattr(b, 'atom1', getattr(b, 'u', None)))
        v = getattr(b, 'target', getattr(b, 'atom2', getattr(b, 'v', None)))
        if u is not None and v is not None:
            return int(u), int(v)
    return None


def extract_atom_pos(a: Any) -> Tuple[float, float]:
    """Extract 2D coordinates (x, y) from an atom representation."""
    if isinstance(a, dict):
        coords = a.get('coords')
        if coords is not None and isinstance(coords, (list, tuple)) and len(coords) >= 2:
            return float(coords[0]), float(coords[1])
        x = a.get('x', a.get('center_x', 0.0))
        y = a.get('y', a.get('center_y', 0.0))
        return float(x), float(y)
    coords = getattr(a, 'coords', None)
    if coords is not None and isinstance(coords, (list, tuple)) and len(coords) >= 2:
        return float(coords[0]), float(coords[1])
    x = getattr(a, 'x', getattr(a, 'center_x', 0.0))
    y = getattr(a, 'y', getattr(a, 'center_y', 0.0))
    return float(x), float(y)
