# -*- coding: utf-8 -*-
"""
Geometry-aware Spatial Alignment and Multi-attachment Expansion Module.
Part of the markushreco.chemistry.substituents pipeline.
Couples chemical formula parsing, valence conservation, and 2D spatial layout.
"""

from __future__ import annotations
import math
from typing import Any, Dict, List, Optional, Tuple
from rdkit import Chem

from .chemistry import _expand_carbon, _parse_formula
from .constant import VALENCES, ELEMENTS


def analyze_condensed_formula_topology(
    formula_str: str,
) -> Optional[Tuple[List[str], List[int], List[Tuple[float, float]]]]:
    """Analyze a condensed formula to extract heavy atoms, capacities, and ideal vectors."""
    clean_f = str(formula_str).strip()
    if clean_f.startswith('[') and clean_f.endswith(']'):
        clean_f = clean_f[1:-1].strip()

    parsed = _parse_formula(clean_f)
    if not parsed:
        return None
    expanded = _expand_carbon(parsed)
    if not expanded:
        return None

    # Group atoms into heavy atoms and associated hydrogens
    heavy_atoms: List[str] = []
    h_counts: List[int] = []

    for item in expanded:
        sym = str(item).strip()
        if sym not in ELEMENTS:
            return None
        if sym == 'H':
            if heavy_atoms:
                h_counts[-1] += 1
        else:
            heavy_atoms.append(sym)
            h_counts.append(0)

    M = len(heavy_atoms)
    if M == 0:
        return None

    # Determine standard valence for each heavy atom
    capacities: List[int] = []
    for i, sym in enumerate(heavy_atoms):
        std_val = VALENCES.get(sym, [1])[0]
        # Internal bonds formed along the linear heavy atom backbone
        internal_bonds = 0
        if i > 0:
            internal_bonds += 1
        if i < M - 1:
            internal_bonds += 1
        h_used = h_counts[i]
        rem_cap = max(0, std_val - internal_bonds - h_used)
        capacities.append(rem_cap)

    if sum(capacities) == 0:
        return None

    # Determine ideal directional affinity vectors from Top-Left to Bottom-Right
    ideal_vectors: List[Tuple[float, float]] = []
    if M == 1:
        ideal_vectors.append((-0.707, -0.707))
    else:
        for i in range(M):
            # Interpolate from (-0.72, -0.69) to (+0.707, +0.707)
            t = float(i) / float(M - 1)
            vx = -0.72 + t * (0.707 - (-0.72))
            vy = -0.69 + t * (0.707 - (-0.69))
            r = math.hypot(vx, vy)
            ideal_vectors.append((vx / r, vy / r) if r > 1e-5 else (0.0, 0.0))

    return heavy_atoms, capacities, ideal_vectors


def formula_to_multilink_smiles(formula_str: str, link_bond_num: int) -> Optional[str]:
    """Generate SMILES fragment with dummy atoms (*) based on valence conservation."""
    topo = analyze_condensed_formula_topology(formula_str)
    if not topo:
        return None

    heavy_atoms, capacities, _ = topo
    M = len(heavy_atoms)
    if M == 0:
        return None

    total_cap = sum(capacities)
    target_bonds = min(link_bond_num, total_cap) if link_bond_num > 0 else 0

    # Allocate attachment points to heavy atoms: front atoms first, up to capacity
    allocations = [0] * M
    rem = target_bonds

    # For link_bond_num=2, allocate 1 to front and 1 to back for symmetric bridging
    if target_bonds == 2 and M >= 2 and capacities[0] >= 1 and capacities[-1] >= 1:
        allocations[0] = 1
        allocations[-1] = 1
        rem = 0
    else:
        for i in range(M):
            take = min(rem, capacities[i])
            allocations[i] = take
            rem -= take

    # Format atom symbol for SMILES: Si, Al, etc. need brackets if not standard organic
    def _format_sym(sym: str) -> str:
        return f"[{sym}]" if sym in ("Si", "Al", "Sn", "Ge", "B") else sym

    if M == 2:
        a0, a1 = heavy_atoms[0], heavy_atoms[1]
        n0, n1 = allocations[0], allocations[1]
        left_str = ("*" * n0) + _format_sym(a0)
        right_dummies = "".join(f"(*)" for _ in range(max(0, n1 - 1)))
        end_star = "*" if n1 >= 1 else ""
        if right_dummies:
            right_str = _format_sym(a1) + right_dummies + end_star
        else:
            right_str = _format_sym(a1) + end_star
        return f"{left_str}{right_str}"

    # General chain formatting
    parts = []
    for i, sym in enumerate(heavy_atoms):
        n = allocations[i]
        d_str = "".join("(*)" for _ in range(n))
        parts.append(f"{_format_sym(sym)}{d_str}")
    return "".join(parts)


def compute_relative_direction(
    superatom_pos: Tuple[float, float],
    neighbor_pos: Tuple[float, float],
) -> Tuple[float, float, float, bool, bool]:
    """Compute relative vector, normalized projection score, and orientation flags.

    Returns:
        dx, dy, score, is_front, is_back
    """
    dx = float(neighbor_pos[0]) - float(superatom_pos[0])
    dy = float(neighbor_pos[1]) - float(superatom_pos[1])
    r = math.hypot(dx, dy)
    nx, ny = (dx / r, dy / r) if r > 1e-5 else (0.0, 0.0)

    score = 1.001 * nx + 1.0 * ny
    is_front = (dx < -1e-4) or (dy < -1e-4)
    is_back = (dx > 1e-4) or (dy > 1e-4)
    return dx, dy, score, is_front, is_back


def assign_external_bonds_by_geometry(
    superatom_pos: Tuple[float, float],
    neighbor_items: List[Tuple[Any, Tuple[float, float]]],
    spec_or_formula: Any,
) -> Dict[Any, int]:
    """Allocate each external neighbor to an internal atom index using minimum cost matching."""
    num_neighbors = len(neighbor_items)
    if num_neighbors == 0:
        return {}

    if isinstance(spec_or_formula, str):
        topo = analyze_condensed_formula_topology(spec_or_formula)
        if not topo:
            return {nid: 0 for nid, _ in neighbor_items}
        sub_atoms, capacities, ideal_vectors = topo
        primary_idx = 0
    else:
        sub_atoms = getattr(spec_or_formula, 'sub_atoms', ['C'])
        capacities = list(getattr(spec_or_formula, 'external_capacities', [1]))
        ideal_vectors = getattr(spec_or_formula, 'ideal_vectors', [(-0.707, -0.707)])
        primary_idx = getattr(spec_or_formula, 'primary_idx', 0)

    M = len(sub_atoms)
    K = num_neighbors

    # Backward compatibility for single connection
    if K == 1:
        nid, npos = neighbor_items[0]
        dx, dy, _, is_front, is_back = compute_relative_direction(superatom_pos, npos)
        if not is_front and not is_back:
            return {nid: primary_idx}
        if is_front and capacities[0] >= 1:
            return {nid: 0}
        if is_back and M > 1 and capacities[1] >= 1:
            return {nid: 1}
        return {nid: primary_idx}

    # Build cost matrix: cost[atom_i][bond_j]
    cost_matrix: List[List[float]] = [[0.0] * K for _ in range(M)]

    for j, (nid, npos) in enumerate(neighbor_items):
        dx = float(npos[0]) - float(superatom_pos[0])
        dy = float(npos[1]) - float(superatom_pos[1])
        r = math.hypot(dx, dy)
        vx, vy = (dx / r, dy / r) if r > 1e-5 else (0.0, 0.0)

        is_front = (dx < -1e-4) or (dy < -1e-4)
        is_back = (dx > 1e-4) or (dy > 1e-4)

        for i in range(M):
            ux, uy = ideal_vectors[i]
            dot = vx * ux + vy * uy
            c = 1.0 - dot

            # Domain prior bonuses for front/back alignment
            if i == 0 and is_front:
                c -= 0.5
            if i == (M - 1) and is_back:
                c -= 0.5
            cost_matrix[i][j] = c

    best_cost = [float('inf')]
    best_assignment: List[int] = [-1] * K
    rem_caps = list(capacities)

    def search(bond_idx: int, cur_cost: float, current_alloc: List[int]):
        if cur_cost >= best_cost[0]:
            return
        if bond_idx == K:
            best_cost[0] = cur_cost
            best_assignment[:] = current_alloc[:]
            return

        for atom_i in range(M):
            if rem_caps[atom_i] > 0:
                rem_caps[atom_i] -= 1
                current_alloc.append(atom_i)
                search(bond_idx + 1, cur_cost + cost_matrix[atom_i][bond_idx], current_alloc)
                current_alloc.pop()
                rem_caps[atom_i] += 1

    search(0, 0.0, [])

    if best_assignment[0] == -1:
        assignments = {}
        for nid, npos in neighbor_items:
            _, _, _, is_front, _ = compute_relative_direction(superatom_pos, npos)
            assignments[nid] = 0 if (is_front and capacities[0] > 0) else min(1, M - 1)
        return assignments

    return {neighbor_items[j][0]: best_assignment[j] for j in range(K)}


def expand_condensed_superatom_in_mol(
    mol: Chem.RWMol,
    orig_idx: int,
    formula_str: str,
    orig_to_main_idx: Dict[int, int],
    orig_to_all_idx: Dict[int, List[int]],
) -> Optional[List[int]]:
    """Instantiate internal sub-atoms and single bonds of a condensed formula in RWMol.

    Returns:
        List of newly created RDKit atom indices, or None if formula unparseable.
    """
    topo = analyze_condensed_formula_topology(formula_str)
    if not topo:
        return None
    heavy_atoms, _, _ = topo

    sub_atom_indices: List[int] = []
    for sub_sym in heavy_atoms:
        atom = Chem.Atom(sub_sym)
        atom.SetIntProp("orig_idx", orig_idx)
        idx = mol.AddAtom(atom)
        sub_atom_indices.append(idx)

    # Linear backbone bonds between consecutive heavy atoms
    for i in range(len(sub_atom_indices) - 1):
        mol.AddBond(sub_atom_indices[i], sub_atom_indices[i + 1], Chem.BondType.SINGLE)

    orig_to_main_idx[orig_idx] = sub_atom_indices[0]
    orig_to_all_idx[orig_idx] = sub_atom_indices
    return sub_atom_indices
