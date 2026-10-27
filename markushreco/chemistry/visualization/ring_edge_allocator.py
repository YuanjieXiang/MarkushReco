# -*- coding: utf-8 -*-
"""Ring Edge Allocation and Ordered Perimeter Placement for Variable Substituents.

Decoupled core module in markushreco.chemistry.visualization.
Assigns variable position substituents to distinct external ring edges (5-7 edges per ring),
avoiding centroid ray crowding and mutual crossings.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Set, Tuple

from rdkit import Chem
from rdkit.Geometry import Point3D

log = logging.getLogger(__name__)


def get_ordered_ring_edges(mol: Chem.Mol, ring_atom_set: Set[int]) -> List[Tuple[int, int]]:
    """Return ordered (u, v) atom pairs along the ring perimeter cycle."""
    ring_atoms = list(ring_atom_set)
    if len(ring_atoms) < 3:
        return []

    adj: Dict[int, List[int]] = {a: [] for a in ring_atoms}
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

    edges: List[Tuple[int, int]] = []
    for i in range(len(cycle)):
        u = cycle[i]
        v = cycle[(i + 1) % len(cycle)]
        edges.append((u, v))
    return edges


def is_fused_shared_edge(mol: Chem.Mol, u: int, v: int) -> bool:
    """Check if bond between u and v is shared between multiple rings in SSSR."""
    b = mol.GetBondBetweenAtoms(u, v)
    if b is None:
        return False
    ring_info = mol.GetRingInfo()
    count = 0
    for r in ring_info.AtomRings():
        if u in r and v in r:
            count += 1
            if count >= 2:
                return True
    return False


def _dist_point_to_segment(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    """Euclidean distance from point (px, py) to line segment (x1, y1)-(x2, y2)."""
    dx, dy = x2 - x1, y2 - y1
    seg_sq = dx * dx + dy * dy
    if seg_sq < 1e-6:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg_sq))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def get_external_ring_edges(
    mol: Chem.Mol,
    cands: List[int],
    all_pv_atoms: Optional[Set[int]] = None,
) -> List[Dict[str, Any]]:
    """Return ordered external open edges of the ring cycle sorted by clearance descending.

    Each item contains: 'edge' (u, v), 'mid' (mx, my), 'normal' (nx, ny), 'angle', 'clearance'.
    """
    conf = mol.GetConformer() if mol.GetNumConformers() > 0 else None
    if conf is None or not cands:
        return []

    cands_set = set(cands)
    Chem.FastFindRings(mol)
    edges = get_ordered_ring_edges(mol, cands_set)
    if not edges:
        return []

    rcx = sum(conf.GetAtomPosition(c).x for c in cands) / len(cands)
    rcy = sum(conf.GetAtomPosition(c).y for c in cands) / len(cands)
    n_atoms = mol.GetNumAtoms()
    pv_atoms = all_pv_atoms or set()

    # Median bond length for scaling
    b_lens = [
        math.hypot(
            conf.GetAtomPosition(b.GetBeginAtomIdx()).x - conf.GetAtomPosition(b.GetEndAtomIdx()).x,
            conf.GetAtomPosition(b.GetBeginAtomIdx()).y - conf.GetAtomPosition(b.GetEndAtomIdx()).y,
        )
        for b in mol.GetBonds()
    ]
    med_len = sorted(b_lens)[len(b_lens) // 2] if b_lens else 1.5

    edge_candidates: List[Dict[str, Any]] = []

    for u, v in edges:
        if is_fused_shared_edge(mol, u, v):
            continue  # Internal shared ring bond, not an external face

        pu, pv_coord = conf.GetAtomPosition(u), conf.GetAtomPosition(v)
        mx, my = (pu.x + pv_coord.x) / 2.0, (pu.y + pv_coord.y) / 2.0
        nx, ny = mx - rcx, my - rcy
        dist = math.hypot(nx, ny)
        if dist > 1e-4:
            nx, ny = nx / dist, ny / dist
        else:
            nx, ny = 1.0, 0.0

        # Measure ray clearance outward from edge midpoint
        p_start_x, p_start_y = mx + 0.6 * med_len * nx, my + 0.6 * med_len * ny
        p_end_x, p_end_y = mx + 2.5 * med_len * nx, my + 2.5 * med_len * ny
        min_clearance = 999.0
        for i in range(n_atoms):
            if i in cands_set or i in pv_atoms:
                continue
            pos_i = conf.GetAtomPosition(i)
            d = _dist_point_to_segment(pos_i.x, pos_i.y, p_start_x, p_start_y, p_end_x, p_end_y)
            min_clearance = min(min_clearance, d)

        edge_candidates.append({
            "edge": (u, v),
            "mid": (mx, my),
            "normal": (nx, ny),
            "angle": math.atan2(ny, nx),
            "clearance": min_clearance,
            "med_len": med_len,
        })

    edge_candidates.sort(key=lambda e: e["clearance"], reverse=True)
    return edge_candidates


def allocate_ring_edges(
    mol: Chem.Mol,
    cands: List[int],
    subst_pvs: List[Dict[str, Any]],
    all_pv_atoms: Set[int],
) -> List[Tuple[Dict[str, Any], Tuple[float, float], Tuple[float, float]]]:
    """Allocate distinct open ring edges to variable position substituents.

    :param mol: RDKit molecule with active 2D conformer.
    :param cands: List of candidate ring atom indices.
    :param subst_pvs: List of variable position dicts belonging to this ring.
    :param all_pv_atoms: Atom indices belonging to any variable substituent fragment.
    :return: List of (pv, edge_midpoint, edge_normal).
    """
    conf = mol.GetConformer() if mol.GetNumConformers() > 0 else None
    if conf is None or not cands:
        return []

    cands_set = set(cands)
    edge_candidates = get_external_ring_edges(mol, cands, all_pv_atoms)
    if not edge_candidates:
        return []

    rcx = sum(conf.GetAtomPosition(c).x for c in cands) / len(cands)
    rcy = sum(conf.GetAtomPosition(c).y for c in cands) / len(cands)
    n_atoms = mol.GetNumAtoms()
    med_len = edge_candidates[0].get("med_len", 1.5)

    assignments: List[Tuple[Dict[str, Any], Tuple[float, float], Tuple[float, float]]] = []
    used_edge_indices: Set[int] = set()

    for pv in subst_pvs:
        anc = pv.get("anchor_idx")
        pref_angle: Optional[float] = pv.get("pref_angle")

        # Do NOT derive pref_angle from unbonded floating anchor conformer coordinates.
        # Only use pref_angle if anchor has an actual covalent bond to one of the ring atoms.
        if pref_angle is None and anc is not None and 0 <= int(anc) < n_atoms:
            anc_atom = mol.GetAtomWithIdx(int(anc))
            if any(nb.GetIdx() in cands_set for nb in anc_atom.GetNeighbors()):
                pos_anc = conf.GetAtomPosition(int(anc))
                if math.hypot(pos_anc.x - rcx, pos_anc.y - rcy) > 0.5:
                    pref_angle = math.atan2(pos_anc.y - rcy, pos_anc.x - rcx)

        best_cand_idx: Optional[int] = None
        best_score = -999999.0

        for e_idx, e in enumerate(edge_candidates):
            if e_idx in used_edge_indices:
                continue
            # Clearance is the primary criterion
            score = e["clearance"]

            # Severe penalty for blocked edges (< 0.9 bond lengths)
            if e["clearance"] < 0.9 * med_len:
                score -= 100.0

            # Maximize angular separation between multiple substituents on the same ring
            for prev_idx in used_edge_indices:
                prev_e = edge_candidates[prev_idx]
                ang_diff = abs((e["angle"] - prev_e["angle"] + math.pi) % (2.0 * math.pi) - math.pi)
                score += ang_diff * 2.0

            # Natural anchor orientation acts only as gentle tie-breaker, never overpowering clearance
            if pref_angle is not None:
                ang_diff_pref = abs((e["angle"] - pref_angle + math.pi) % (2.0 * math.pi) - math.pi)
                score -= min(ang_diff_pref * 0.3, 0.6)

            if score > best_score:
                best_score = score
                best_cand_idx = e_idx

        if best_cand_idx is None:
            for e_idx in range(len(edge_candidates)):
                if e_idx not in used_edge_indices:
                    best_cand_idx = e_idx
                    break
            if best_cand_idx is None:
                best_cand_idx = 0

        used_edge_indices.add(best_cand_idx)
        chosen = edge_candidates[best_cand_idx]
        pv["edge_atoms"] = chosen["edge"]
        pv["edge_midpoint"] = chosen["mid"]
        pv["edge_normal"] = chosen["normal"]
        assignments.append((pv, chosen["mid"], chosen["normal"]))

    return assignments
