from collections import deque
import logging
import math
import re
import cv2
import numpy as np
from rdkit import Chem
from PIL import Image
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

_RE_ATOM_START = re.compile(r"^([A-Za-z][a-z]?)")

from .position_variation_prune import prune_position_variation_placeholders
from .position_variation_validator import (
    get_rings_for_graph,
    get_fused_ring_systems,
    validate_all_position_variations,
    validate_position_variation_atom,
)
from markushreco.chemistry.graph_utils import (
    extract_bond_endpoints,
    normalize_bond_order as _normalize_bond_order,
    get_connected_components as _get_connected_components,
    get_rings_for_graph as _get_rings,
)

# Standard maximum valences for common elements (to assess vacant hydrogen substitution sites)
_VALENCE_LIMITS = {
    "C": 4, "N": 3, "O": 2, "S": 2, "P": 3, "B": 3,
    "SI": 4, "SE": 2, "TE": 2, "F": 1, "CL": 1, "BR": 1, "I": 1, "H": 1,
}


def _get_atom_symbol_and_charge(atom):
    """Extract uppercase element symbol and formal charge from atom dictionary or object."""
    if isinstance(atom, dict):
        raw_sym = atom.get("atom_symbol", atom.get("symbol", "C"))
        charge = int(atom.get("charge", 0))
    else:
        raw_sym = getattr(atom, "atom_symbol", getattr(atom, "symbol", "C"))
        charge = int(getattr(atom, "charge", 0))
    s = str(raw_sym).strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1].strip()
    # Extract base element symbol (stripping H count or charge, e.g. CH, NH, N+, O-)
    m = _RE_ATOM_START.match(s)
    elem = m.group(1).upper() if m else "C"
    # Extract formal charge adjustment if symbol contains + or -
    if "+" in s and charge == 0:
        charge = s.count("+")
    elif "-" in s and charge == 0:
        charge = -s.count("-")
    return elem, charge


def calculate_ring_vacancies(atoms, bonds, ring_atoms, branch_nodes=None):
    """
    Calculate valence vacancies for each atom on parent scaffold ring.
    Only atoms with vacancy > 0 (possessing replaceable hydrogens) serve as candidate attachment sites.
    - Quaternary carbon (saturated with substituents) -> vacancy == 0, cannot attach
    - Ring heteroatoms (e.g. pyridine =N- or furan -O-) -> no remaining valence for H, cannot attach
    - Remaining valence (e.g. CH on aromatic rings, or CH/CH2 on aliphatic rings) -> vacancy > 0, eligible

    :param atoms: List of atom objects or dicts
    :param bonds: List of bond edges
    :param ring_atoms: Parent scaffold ring atom indices
    :param branch_nodes: Variable substituent branch atom set (bonds to ring not counted as scaffold occupancy)
    :return: candidate_atoms (ascending sorted list of candidate ring atom indices with vacancies)
    """
    if not ring_atoms:
        return []

    branch_set = set(branch_nodes) if branch_nodes else set()
    ring_set = set(ring_atoms)

    used_orders = {r: 0.0 for r in ring_atoms}

    for b in bonds:
        if isinstance(b, dict):
            ep = b.get("endpoint_atoms", (b.get("source"), b.get("target")))
            bt = b.get("bond_type", b.get("order", b.get("type", 1)))
        elif isinstance(b, (list, tuple)) and len(b) >= 2:
            ep = (b[0], b[1])
            bt = b[2] if len(b) > 2 else 1
        else:
            continue

        if ep[0] is None or ep[1] is None:
            continue
        try:
            u, v = int(ep[0]), int(ep[1])
        except (ValueError, TypeError):
            continue

        # If bond connects to branch_nodes, it represents substituent's own bond; exclude from scaffold valence
        if u in ring_set and v not in branch_set:
            used_orders[u] += _normalize_bond_order(bt)
        if v in ring_set and u not in branch_set:
            used_orders[v] += _normalize_bond_order(bt)

    candidate_atoms = []
    for r in ring_atoms:
        if r < 0 or r >= len(atoms):
            continue
        elem, charge = _get_atom_symbol_and_charge(atoms[r])
        base_limit = _VALENCE_LIMITS.get(elem)
        if base_limit is None:
            base_limit = 4 if elem in ("*", "R") else 0

        # Formal charge valence adjustment: N+ is 4, O- is 1, C+ is 3
        if elem in ("N", "P"):
            limit = base_limit + charge
        elif elem in ("O", "S", "SE"):
            limit = base_limit + charge
        elif elem == "C":
            limit = base_limit - abs(charge)
        else:
            limit = base_limit

        used = used_orders.get(r, 0.0)
        vacancy = limit - used

        # Floating-point tolerance check: vacancy >= 0.5 (e.g. aromatic carbon 4 - 3.0 = 1.0 >= 0.5; quaternary 4 - 4.0 = 0.0 < 0.5)
        if vacancy >= 0.5:
            candidate_atoms.append(r)

    # Critical fallback: if candidate_atoms is empty due to non-standard bond orders or aromaticity,
    # fallback to unsaturated scaffold ring atoms or full ring atoms to prevent missing frontend visual cues.
    if not candidate_atoms:
        fallback = [r for r in ring_atoms if 0 <= r < len(atoms) and used_orders.get(r, 0.0) < 4.0]
        candidate_atoms = fallback if fallback else list(ring_atoms)

    return sorted(list(set(candidate_atoms)))



def _get_bond_endpoints(b: Any) -> Tuple[Optional[int], Optional[int]]:
    ep = extract_bond_endpoints(b)
    return ep if ep is not None else (None, None)


_extract_connected_components = _get_connected_components


def _segments_intersect(p1, p2, q1, q2):
    """Test if 2D line segments p1-p2 and q1-q2 intersect (strict straddle check)."""
    def ccw(A, B, C):
        return (C[1] - A[1]) * (B[0] - A[0]) > (B[1] - A[1]) * (C[0] - A[0])
    return ccw(p1, q1, q2) != ccw(p2, q1, q2) and ccw(p1, p2, q1) != ccw(p1, p2, q2)


def _expand_traversed_fused_rings(
    ring_idx: int,
    idx: int,
    branch_nodes: list,
    atom_coords: list,
    rings: list,
    ring_bond_sets: list,
    bonds: list,
    adj: dict,
    poly: np.ndarray,
) -> list:
    """Analyze traversed ring bonds for position variation bond. Merge fused ring systems if multi-bond traversal occurs."""
    # Find exocyclic atoms connected to endocyclic anchor
    ext_candidates = [n for n in adj.get(idx, []) if cv2.pointPolygonTest(poly, atom_coords[n], False) < 0]
    if not ext_candidates:
        ext_candidates = [n for n in branch_nodes if cv2.pointPolygonTest(poly, atom_coords[n], False) < 0]
    if not ext_candidates:
        return list(rings[ring_idx])

    ext_idx = ext_candidates[0]
    p_ext, p_anchor = atom_coords[ext_idx], atom_coords[idx]

    # Count traversed ring bonds
    crossed_ring_bonds = []
    for b in bonds:
        ep = b.get('endpoint_atoms', (b.get('source'), b.get('target')))
        if not ep or ep[0] is None or ep[1] is None:
            continue
        try:
            u, v = int(ep[0]), int(ep[1])
        except (ValueError, TypeError):
            continue
        pair = (min(u, v), max(u, v))
        if any(pair in rbs for rbs in ring_bond_sets):
            if _segments_intersect(p_ext, p_anchor, atom_coords[u], atom_coords[v]):
                crossed_ring_bonds.append(pair)

    # If traversing multiple bonds (>= 2) across fused systems sharing >= 2 atoms, merge ring closure
    if len(crossed_ring_bonds) >= 2:
        candidate_rings = set()
        for cb in crossed_ring_bonds:
            for r_i, rbs in enumerate(ring_bond_sets):
                if cb in rbs:
                    candidate_rings.add(r_i)

        fused_cluster = {ring_idx}
        added = True
        while added:
            added = False
            for r_i in list(candidate_rings):
                if r_i not in fused_cluster:
                    if any(len(set(rings[r_i]) & set(rings[ex])) >= 2 for ex in fused_cluster):
                        fused_cluster.add(r_i)
                        added = True

        if len(fused_cluster) > 1:
            merged = set()
            for r_i in fused_cluster:
                merged.update(rings[r_i])
            return sorted(list(merged))

    return list(rings[ring_idx])


def extract_position_variations(image, prediction, x_offset=0, y_offset=0, prune_placeholders=False):
    """
    Extract position variation fragments.
    Adapts to image width/height and normalized [0, 1] vs pixel coordinate systems.
    Guarantees non-empty candidate_atoms for stable frontend visualization.
    :param prune_placeholders: If True, prunes dummy ring carbons in-place and remaps prediction['atoms']/['bonds']
    """
    if isinstance(image, Image.Image):
        img_np = np.array(image)
        h, w = img_np.shape[:2]
    elif image is not None and hasattr(image, "shape"):
        h, w = image.shape[:2]
    else:
        h, w = 1000, 1000

    atoms = prediction.get('atoms', [])
    bonds = prediction.get('bonds', [])
    if not atoms:
        return []

    # 1. Precalculate pixel and normalized coordinates, adapting to [0, 1] and absolute coordinate spaces
    atom_coords = []
    norm_coords = []
    for a in atoms:
        ax = float(a.get('x', 0.0))
        ay = float(a.get('y', 0.0))
        if 0.0 <= ax <= 1.0 and 0.0 <= ay <= 1.0 and w > 1 and h > 1:
            px = int(round(ax * w + x_offset))
            py = int(round(ay * h + y_offset))
            nx, ny = ax, ay
        else:
            px = int(round(ax + x_offset))
            py = int(round(ay + y_offset))
            nx = ax / max(1.0, float(w))
            ny = ay / max(1.0, float(h))
        atom_coords.append((px, py))
        norm_coords.append((nx, ny))

    # 2. Detect ring systems and connected components
    rings = _get_rings(atoms, bonds)
    components, comp_map, adj = _get_connected_components(atoms, bonds)

    ring_bond_sets = []
    for r in rings:
        r_set = set(r)
        b_set = set()
        for b in bonds:
            ep = _get_bond_endpoints(b)
            if ep and ep[0] is not None and ep[1] is not None:
                try:
                    u, v = int(ep[0]), int(ep[1])
                    if u in r_set and v in r_set:
                        b_set.add((min(u, v), max(u, v)))
                except (ValueError, TypeError) as e:
                    log.debug("Invalid ring bond endpoint in %r: %s", ep, e)
        ring_bond_sets.append(b_set)

    isolated_nodes = {i for i in range(len(atoms)) if len(adj[i]) == 0}
    processed_anchors = set()
    position_variations = []

    # 3. Locate anchor nodes
    for ring_idx, ring in enumerate(rings):
        if not ring:
            continue
        ring_comp_id = comp_map[ring[0]]

        # Construct ring polygon
        poly = np.array([atom_coords[r_idx] for r_idx in ring], dtype=np.int32)

        for idx, atom in enumerate(atoms):
            if idx in processed_anchors or comp_map[idx] == ring_comp_id:
                continue

            if cv2.pointPolygonTest(poly, atom_coords[idx], False) >= 0:
                branch_nodes = list(components[comp_map[idx]])
                # Geometric ring-crossing check: substituent must originate outside the ring polygon.
                # If all fragment atoms reside inside the ring interior, treat as artifact and reject.
                if not any(cv2.pointPolygonTest(poly, atom_coords[n], False) < 0 for n in branch_nodes):
                    continue

                processed_anchors.add(idx)
                branch_nodes_set = set(branch_nodes)

                leaves = [n for n in branch_nodes if len(adj[n]) <= 1] or [idx]
                for leaf in leaves:
                    curr_nx, curr_ny = norm_coords[leaf]
                    best_candidate = -1
                    best_dist = 0.12

                    for iso_idx in isolated_nodes:
                        if iso_idx in branch_nodes_set:
                            continue
                        iso_nx, iso_ny = norm_coords[iso_idx]
                        dist = math.hypot(curr_nx - iso_nx, curr_ny - iso_ny)
                        if dist < best_dist:
                            best_dist = dist
                            best_candidate = iso_idx

                    if best_candidate != -1:
                        branch_nodes.append(best_candidate)
                        branch_nodes_set.add(best_candidate)

                ring_atoms = _expand_traversed_fused_rings(
                    ring_idx=ring_idx,
                    idx=idx,
                    branch_nodes=branch_nodes,
                    atom_coords=atom_coords,
                    rings=rings,
                    ring_bond_sets=ring_bond_sets,
                    bonds=bonds,
                    adj=adj,
                    poly=poly,
                )

                candidate_atoms = calculate_ring_vacancies(
                    atoms, bonds, ring_atoms, branch_nodes
                )

                position_variations.append({
                    'ring_id': ring_idx,  # Parent ring ID
                    'anchor_idx': idx,  # Endocyclic anchor atom index
                    'branch_nodes': branch_nodes,  # All atom indices in substituent branch
                    'ring_atoms': ring_atoms,  # Atoms comprising parent ring (or fused ring closure)
                    'candidate_atoms': candidate_atoms,  # Vacant candidate attachment atom indices (stable non-empty)
                })

    if prune_placeholders and position_variations:
        atoms_pruned, bonds_pruned, position_variations = prune_position_variation_placeholders(
            prediction.get('atoms', []),
            prediction.get('bonds', []),
            position_variations,
        )
        prediction['atoms'] = atoms_pruned
        prediction['bonds'] = bonds_pruned

    return position_variations
