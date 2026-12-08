# -*- coding: utf-8 -*-
"""Standard 2D Molecular Depiction and Variable-Position Collision-Free Layout.

Decoupled core module in markushreco.chemistry.visualization.
Computes aesthetic 2D coordinates for molecules without existing coordinates
(e.g., benchmark Ground Truth and Stage 4 Final comparison), radially arranging
variable-position substituents outward from their parent ring centroids in
collision-free open sectors, preserving proper chemical aromaticity.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Set, Tuple

from rdkit import Chem
from rdkit.Chem import rdDepictor
from rdkit.Geometry import Point3D

# Enable Schrödinger's CoordGen layout engine to prevent bridged macrocycle/biaryl ring collapses (e.g. Case #91)
rdDepictor.SetPreferCoordGen(True)

from .markush_svg_overlay import resolve_full_target_ring_atoms
from .ring_edge_allocator import allocate_ring_edges
from .valence_guard import detach_pos_var_bonds_safe, sanitize_mol_safe

log = logging.getLogger(__name__)


def _segments_intersect(
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    p3: Tuple[float, float],
    p4: Tuple[float, float],
) -> bool:
    """Check if line segment p1-p2 and p3-p4 strictly cross each other."""
    def cross(x1: float, y1: float, x2: float, y2: float, x3: float, y3: float) -> float:
        return (x2 - x1) * (y3 - y1) - (y2 - y1) * (x3 - x1)
    d1 = cross(p3[0], p3[1], p4[0], p4[1], p1[0], p1[1])
    d2 = cross(p3[0], p3[1], p4[0], p4[1], p2[0], p2[1])
    d3 = cross(p1[0], p1[1], p2[0], p2[1], p3[0], p3[1])
    d4 = cross(p1[0], p1[1], p2[0], p2[1], p4[0], p4[1])
    return (((d1 > 1e-4 and d2 < -1e-4) or (d1 < -1e-4 and d2 > 1e-4)) and
            ((d3 > 1e-4 and d4 < -1e-4) or (d3 < -1e-4 and d4 > 1e-4)))


def compute_coords_safe(mol: Chem.Mol, clear_confs: bool = True) -> None:
    """Compute 2D coordinates safely, prioritizing CoordGen but falling back to
    legacy depictor if degenerate zero-length bonds or layout errors occur."""
    if mol is None or mol.GetNumAtoms() == 0:
        return

    # Check for extreme degenerate ring network (e.g. malformed model output with > 12 fused rings)
    # CoordGen has exponential template-matching complexity and freezes indefinitely in C++ on > 12 rings.
    use_coordgen = True
    try:
        Chem.FastFindRings(mol)
        if mol.GetRingInfo().NumRings() > 12:
            use_coordgen = False
    except Exception:
        use_coordgen = False

    try:
        rdDepictor.SetPreferCoordGen(use_coordgen)
        rdDepictor.Compute2DCoords(mol, clearConfs=clear_confs)
        conf = mol.GetConformer() if mol.GetNumConformers() > 0 else None
        has_zero_bond = False
        if conf is not None:
            for b in mol.GetBonds():
                p1 = conf.GetAtomPosition(b.GetBeginAtomIdx())
                p2 = conf.GetAtomPosition(b.GetEndAtomIdx())
                if math.hypot(p1.x - p2.x, p1.y - p2.y) < 1e-4:
                    has_zero_bond = True
                    break
        if has_zero_bond and use_coordgen:
            rdDepictor.SetPreferCoordGen(False)
            rdDepictor.Compute2DCoords(mol, clearConfs=True)
    except Exception:
        rdDepictor.SetPreferCoordGen(False)
        try:
            rdDepictor.Compute2DCoords(mol, clearConfs=True)
        except Exception as e:
            log.debug("Fallback Compute2DCoords with CoordGen=False failed: %s", e)
    finally:
        rdDepictor.SetPreferCoordGen(True)

    # Jitter guard: ensure no bonded atoms share exact identical coordinates
    conf = mol.GetConformer() if mol.GetNumConformers() > 0 else None
    if conf is not None:
        for b in mol.GetBonds():
            p1 = conf.GetAtomPosition(b.GetBeginAtomIdx())
            p2 = conf.GetAtomPosition(b.GetEndAtomIdx())
            if math.hypot(p1.x - p2.x, p1.y - p2.y) < 1e-4:
                conf.SetAtomPosition(b.GetEndAtomIdx(), Point3D(p2.x + 0.5, p2.y + 0.5, p2.z))


def _extract_substituent_subgraph(
    mol: Chem.Mol,
    anchor_idx: int,
    ring_atoms: Set[int],
) -> Set[int]:
    """BFS traversal to extract all atoms in the substituent fragment rooted at anchor_idx,
    never crossing into candidate ring atoms."""
    subgraph: Set[int] = {anchor_idx}
    queue: List[int] = [anchor_idx]
    n_atoms = mol.GetNumAtoms()
    while queue:
        curr = queue.pop(0)
        atom = mol.GetAtomWithIdx(curr)
        for nb in atom.GetNeighbors():
            nb_idx = nb.GetIdx()
            if nb_idx not in ring_atoms and nb_idx not in subgraph and 0 <= nb_idx < n_atoms:
                subgraph.add(nb_idx)
                queue.append(nb_idx)
    return subgraph


def get_ordered_ring_cycle(mol: Chem.Mol, ring_atom_set: Set[int]) -> List[int]:
    """Return ordered atom indices along the ring perimeter cycle."""
    ring_atoms = list(ring_atom_set)
    if len(ring_atoms) < 3:
        return ring_atoms
    adj = {a: [] for a in ring_atoms}
    for b in mol.GetBonds():
        u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        if u in ring_atom_set and v in ring_atom_set:
            adj[u].append(v)
            adj[v].append(u)
    start = ring_atoms[0]
    cycle = [start]
    visited = {start}
    curr = start
    while len(cycle) < len(ring_atoms):
        next_cand = None
        for nb in adj.get(curr, []):
            if nb not in visited:
                next_cand = nb
                break
        if next_cand is None:
            break
        visited.add(next_cand)
        cycle.append(next_cand)
        curr = next_cand
    for a in ring_atoms:
        if a not in visited:
            cycle.append(a)
    return cycle


def find_best_ring_perimeter_atoms(mol: Chem.Mol, cycle: List[int], num_needed: int) -> List[int]:
    """Find evenly distributed open perimeter atoms along the ring cycle."""
    if not cycle or num_needed <= 0:
        return []

    n_cycle = len(cycle)
    cycle_set = set(cycle)

    # Identify external scaffold attachments (atoms with bonds to atoms outside this ring)
    ext_attached: Set[int] = set()
    for a_idx in cycle:
        atom = mol.GetAtomWithIdx(a_idx)
        for nb in atom.GetNeighbors():
            if nb.GetIdx() not in cycle_set:
                ext_attached.add(a_idx)
                break

    # Open atoms: degree <= 2 in scaffold (no external attachments)
    open_atoms = [a for a in cycle if a not in ext_attached]
    if not open_atoms:
        open_atoms = cycle

    k = len(open_atoms)
    if num_needed == 1:
        if not ext_attached:
            return [open_atoms[0]]
        best_atom = open_atoms[0]
        max_dist = -1
        for a in open_atoms:
            pos = cycle.index(a)
            d_min = min(min((pos - cycle.index(ea)) % n_cycle, (cycle.index(ea) - pos) % n_cycle) for ea in ext_attached)
            if d_min > max_dist:
                max_dist = d_min
                best_atom = a
        return [best_atom]

    start_offset = 0
    if ext_attached:
        max_dist = -1
        for i, a in enumerate(open_atoms):
            pos = cycle.index(a)
            d_min = min(min((pos - cycle.index(ea)) % n_cycle, (cycle.index(ea) - pos) % n_cycle) for ea in ext_attached)
            if d_min > max_dist:
                max_dist = d_min
                start_offset = i

    step = k / float(num_needed)
    assigned: List[int] = []
    seen: Set[int] = set()
    for i in range(num_needed):
        idx = int(round(start_offset + i * step)) % k
        chosen = open_atoms[idx]
        if chosen not in seen:
            seen.add(chosen)
            assigned.append(chosen)
        else:
            rem = [x for x in open_atoms if x not in seen]
            if rem:
                seen.add(rem[0])
                assigned.append(rem[0])
            else:
                assigned.append(chosen)
    return assigned


def arrange_variable_positions_standard_2d(
    mol: Chem.Mol,
    pos_vars: Optional[List[Dict[str, Any]]] = None,
) -> Chem.Mol:
    """Compute 2D coordinates for molecules with variable-position substituents.

    Uses RDKit-native temporary connected bonding:
    1. Distributes variable substituents evenly over open perimeter atoms of their target rings.
    2. Bridges substituents connecting multiple rings to a representative atom in each ring.
    3. Adds temporary bonds to form a single connected graph, letting CoordGen compute
       collision-free coordinates with optimal bond angles and spacing.
    4. Detaches the temporary bonds, retaining the generated conformer coordinates and
       recording the assigned ring atom for vector overlay rendering.
    """
    if mol is None:
        return mol

    n_atoms = mol.GetNumAtoms()
    if n_atoms == 0:
        return mol

    effective_pvs = pos_vars or []
    if not effective_pvs:
        compute_coords_safe(mol)
        return mol

    # Preserve literal atomLabel directly for anchors without adding implicit hydrogens ("as-is literal display")
    for pv in effective_pvs:
        anc = pv.get("anchor_idx")
        if anc is not None and 0 <= int(anc) < n_atoms:
            anc_atom = mol.GetAtomWithIdx(int(anc))
            lbl = pv.get("label") or ""
            if lbl:
                anc_atom.SetProp("atomLabel", lbl)
            elif not anc_atom.HasProp("atomLabel"):
                sym = anc_atom.GetSymbol()
                if sym not in ("C", "*"):
                    anc_atom.SetProp("atomLabel", sym)

    # Detach any existing solid bonds between variable-position anchors and ring atoms
    rw = Chem.RWMol(mol)
    detach_pos_var_bonds_safe(rw, effective_pvs)

    # Group position variations by target candidate ring
    by_ring: Dict[Tuple[int, ...], List[Dict[str, Any]]] = {}
    for pv in effective_pvs:
        anc = pv.get("anchor_idx")
        cands = [int(c) for c in (pv.get("ring_atoms") or []) if 0 <= int(c) < n_atoms]
        if anc is None or not (0 <= int(anc) < n_atoms) or not cands:
            continue
        cands_key = tuple(sorted(cands))
        by_ring.setdefault(cands_key, []).append(pv)

    # For each ring, assign distinct perimeter atoms and add temporary bonds
    temp_bonds: List[Tuple[int, int]] = []
    for cands_key, pvs_in_ring in by_ring.items():
        cands_set = set(cands_key)
        cycle = get_ordered_ring_cycle(rw, cands_set)
        assigned_atoms = find_best_ring_perimeter_atoms(rw, cycle, len(pvs_in_ring))
        for pv, r_atom in zip(pvs_in_ring, assigned_atoms):
            anc = int(pv["anchor_idx"])
            if rw.GetBondBetweenAtoms(anc, r_atom) is None:
                rw.AddBond(anc, r_atom, Chem.BondType.SINGLE)
                temp_bonds.append((anc, r_atom))
            pv["assigned_ring_atom"] = r_atom
            # Also populate edge_atoms for compatibility with existing tests and callers
            pv["edge_atoms"] = (r_atom, r_atom)

    # Compute 2D coordinates for the fully connected molecule using CoordGen
    temp_mol = rw.GetMol()
    compute_coords_safe(temp_mol)

    # Detach temporary bonds from the molecule, preserving conformer 2D coords
    rw_clean = Chem.RWMol(temp_mol)
    for u, v in temp_bonds:
        rw_clean.RemoveBond(u, v)

    final_mol = rw_clean.GetMol()

    # Align single-atom variable-position anchors perpendicular to open ring edge midpoints
    conf_edge = final_mol.GetConformer() if final_mol.GetNumConformers() > 0 else None
    if conf_edge is not None:
        all_pv_sub_atoms: Set[int] = set()
        for cands_key, pvs_in_ring in by_ring.items():
            full_ring = resolve_full_target_ring_atoms(final_mol, cands_key) or list(cands_key)
            for pv in pvs_in_ring:
                all_pv_sub_atoms |= _extract_substituent_subgraph(final_mol, int(pv["anchor_idx"]), set(full_ring))
        b_lens = [
            math.hypot(
                conf_edge.GetAtomPosition(b.GetBeginAtomIdx()).x - conf_edge.GetAtomPosition(b.GetEndAtomIdx()).x,
                conf_edge.GetAtomPosition(b.GetBeginAtomIdx()).y - conf_edge.GetAtomPosition(b.GetEndAtomIdx()).y,
            )
            for b in final_mol.GetBonds()
        ]
        med_len = sorted(b_lens)[len(b_lens) // 2] if b_lens else 1.5
        for cands_key, pvs_in_ring in by_ring.items():
            full_ring = resolve_full_target_ring_atoms(final_mol, cands_key) or list(cands_key)
            allocs = allocate_ring_edges(final_mol, full_ring, pvs_in_ring, all_pv_sub_atoms)
            for pv, (mx, my), (nx, ny) in allocs:
                anc = int(pv["anchor_idx"])
                sub_g = _extract_substituent_subgraph(final_mol, anc, set(full_ring))
                if len(sub_g) == 1:
                    conf_edge.SetAtomPosition(anc, Point3D(mx + 1.05 * med_len * nx, my + 1.05 * med_len * ny, 0.0))

    # Aromaticity & Kekulize Preservation Guard
    try:
        for b in final_mol.GetBonds():
            if b.GetBondType() == Chem.BondType.AROMATIC:
                b.GetBeginAtom().SetIsAromatic(True)
                b.GetEndAtom().SetIsAromatic(True)
        final_mol.UpdatePropertyCache(strict=False)
    except Exception as e_prop:
        log.debug("Aromaticity property update warning: %s", e_prop)

    final_mol = sanitize_mol_safe(final_mol)
    conf = final_mol.GetConformer() if final_mol.GetNumConformers() > 0 else None
    if conf is not None:
        for b in final_mol.GetBonds():
            p1 = conf.GetAtomPosition(b.GetBeginAtomIdx())
            p2 = conf.GetAtomPosition(b.GetEndAtomIdx())
            if math.hypot(p1.x - p2.x, p1.y - p2.y) < 1e-4:
                conf.SetAtomPosition(b.GetEndAtomIdx(), Point3D(p2.x + 0.5, p2.y + 0.5, p2.z))
    return final_mol
