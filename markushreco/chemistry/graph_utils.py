# -*- coding: utf-8 -*-
"""Graph utility module for chemical structures.

Consolidates shared molecular graph primitives:
- Bond endpoint extraction
- Bond order normalization
- Adjacency list construction
- Connected components analysis
- Ring and fused ring system perception (via RDKit SSSR)
"""

from __future__ import annotations

import logging
from collections import deque
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from rdkit import Chem

log = logging.getLogger(__name__)


def extract_bond_endpoints(b: Any) -> Optional[Tuple[int, int]]:
    """Safely extract integer endpoint indices (u, v) from diverse bond representations.

    Supports dicts (endpoint_atoms, source/target, u/v, atom1/atom2, begin/end, b/e),
    sequences (list, tuple of length >= 2), or objects with corresponding attributes.
    """
    if b is None:
        return None
    u: Any = None
    v: Any = None
    if isinstance(b, dict):
        ep = b.get("endpoint_atoms")
        if ep is not None and isinstance(ep, (list, tuple)) and len(ep) >= 2:
            u, v = ep[0], ep[1]
        else:
            for u_key, v_key in (
                ("source", "target"),
                ("u", "v"),
                ("atom1", "atom2"),
                ("begin", "end"),
                ("b", "e"),
            ):
                if u_key in b and v_key in b:
                    u, v = b[u_key], b[v_key]
                    break
    elif isinstance(b, (list, tuple)) and len(b) >= 2:
        u, v = b[0], b[1]
    else:
        ep = getattr(b, "endpoint_atoms", None)
        if ep is not None and isinstance(ep, (list, tuple)) and len(ep) >= 2:
            u, v = ep[0], ep[1]
        else:
            for u_attr, v_attr in (
                ("source", "target"),
                ("u", "v"),
                ("atom1", "atom2"),
                ("begin", "end"),
                ("b", "e"),
            ):
                if hasattr(b, u_attr) and hasattr(b, v_attr):
                    u = getattr(b, u_attr)
                    v = getattr(b, v_attr)
                    break

    if u is None or v is None:
        return None
    try:
        return int(u), int(v)
    except (ValueError, TypeError):
        return None


def normalize_bond_order(raw_type: Any) -> float:
    """Standardize bond type/order representation into numerical bond order.

    - Single / wedge / dash -> 1.0
    - Double / 14 -> 2.0
    - Triple -> 3.0
    - Aromatic / 4 -> 1.5
    """
    if raw_type is None:
        return 1.0
    if isinstance(raw_type, (int, float)):
        val = float(raw_type)
        if val in (2.0, 14.0):
            return 2.0
        elif val == 3.0:
            return 3.0
        elif val in (4.0, 1.5):
            return 1.5
        elif val in (5.0, 6.0, 1.0):
            return 1.0
        return val
    s = str(raw_type).strip().lower()
    if "aromatic" in s or s == "4":
        return 1.5
    elif "triple" in s or s == "3":
        return 3.0
    elif "double" in s or s in ("2", "14"):
        return 2.0
    elif "single" in s or s in ("1", "5", "6", "wedge", "dash"):
        return 1.0
    try:
        fval = float(s)
        if fval in (2.0, 14.0):
            return 2.0
        elif fval == 3.0:
            return 3.0
        elif fval in (4.0, 1.5):
            return 1.5
        elif fval in (5.0, 6.0, 1.0):
            return 1.0
        return fval
    except (ValueError, TypeError):
        return 1.0


def build_adjacency(
    n_atoms: int,
    bonds: Sequence[Any],
    as_set: bool = False,
) -> Dict[int, Any]:
    """Build molecular graph adjacency list.

    Args:
        n_atoms: Total number of atoms (nodes 0..n_atoms-1).
        bonds: Sequence of bond representations.
        as_set: If True, returns Dict[int, Set[int]]; otherwise Dict[int, List[int]].

    Returns:
        Adjacency dictionary mapping node index to its neighbors.
    """
    if as_set:
        adj_set: Dict[int, Set[int]] = {i: set() for i in range(n_atoms)}
        for b in bonds:
            ep = extract_bond_endpoints(b)
            if ep is not None:
                u, v = ep
                if 0 <= u < n_atoms and 0 <= v < n_atoms and u != v:
                    adj_set[u].add(v)
                    adj_set[v].add(u)
        return adj_set
    else:
        adj_list: Dict[int, List[int]] = {i: [] for i in range(n_atoms)}
        for b in bonds:
            ep = extract_bond_endpoints(b)
            if ep is not None:
                u, v = ep
                if 0 <= u < n_atoms and 0 <= v < n_atoms and u != v:
                    adj_list[u].append(v)
                    adj_list[v].append(u)
        return adj_list


def get_connected_components(
    atoms: Sequence[Any],
    bonds: Sequence[Any],
) -> Tuple[List[List[int]], Dict[int, int], Dict[int, List[int]]]:
    """Build adjacency list and compute connected components of molecular graph.

    Returns:
        (components, comp_map, adj)
        - components: List of connected component node index lists.
        - comp_map: Dict mapping each node index to its component index.
        - adj: Dict mapping each node index to list of neighbor indices.
    """
    n_atoms = len(atoms)
    adj: Dict[int, List[int]] = {i: [] for i in range(n_atoms)}
    for b in bonds:
        ep = extract_bond_endpoints(b)
        if ep is not None:
            u, v = ep
            if 0 <= u < n_atoms and 0 <= v < n_atoms and u != v:
                adj[u].append(v)
                adj[v].append(u)

    visited: Set[int] = set()
    components: List[List[int]] = []
    comp_map: Dict[int, int] = {}
    for i in range(n_atoms):
        if i not in visited:
            c_id = len(components)
            comp: List[int] = []
            q = deque([i])
            visited.add(i)
            while q:
                curr = q.popleft()
                comp.append(curr)
                comp_map[curr] = c_id
                for n in adj[curr]:
                    if n not in visited:
                        visited.add(n)
                        q.append(n)
            components.append(comp)
    return components, comp_map, adj


def get_rings_for_graph(atoms: Sequence[Any], bonds: Sequence[Any]) -> List[List[int]]:
    """Perceive all ring atom index lists using RDKit virtual molecule SSSR."""
    mol = Chem.RWMol()
    idx_map = {i: mol.AddAtom(Chem.Atom(6)) for i in range(len(atoms))}
    for b in bonds:
        ep = extract_bond_endpoints(b)
        if ep is None:
            continue
        u, v = ep
        if u in idx_map and v in idx_map and u != v:
            try:
                mol.AddBond(idx_map[u], idx_map[v], Chem.BondType.SINGLE)
            except (ValueError, RuntimeError) as e:
                log.debug("Failed adding bond %s-%s in SSSR ring perception: %s", u, v, e)
            except Exception as e:
                log.debug("Unexpected error adding bond %s-%s: %s", u, v, e)
    try:
        Chem.GetSymmSSSR(mol)
        return [list(r) for r in mol.GetRingInfo().AtomRings()]
    except Exception as e:
        log.debug("SSSR ring perception failed: %s", e)
        return []


def get_fused_ring_systems(rings: List[List[int]]) -> List[Set[int]]:
    """Cluster simple rings into fused ring systems (sharing >= 2 atoms).

    Isolated rings form single-ring systems.
    """
    if not rings:
        return []
    n = len(rings)
    adj: List[List[int]] = [[] for _ in range(n)]
    ring_sets = [set(r) for r in rings]
    for i in range(n):
        for j in range(i + 1, n):
            if len(ring_sets[i] & ring_sets[j]) >= 2:
                adj[i].append(j)
                adj[j].append(i)

    visited = [False] * n
    systems: List[Set[int]] = []
    for i in range(n):
        if not visited[i]:
            visited[i] = True
            q = [i]
            cluster_atoms = set(ring_sets[i])
            while q:
                curr = q.pop(0)
                for neighbor in adj[curr]:
                    if not visited[neighbor]:
                        visited[neighbor] = True
                        cluster_atoms.update(ring_sets[neighbor])
                        q.append(neighbor)
            systems.append(cluster_atoms)
    return systems


__all__ = [
    "extract_bond_endpoints",
    "normalize_bond_order",
    "build_adjacency",
    "get_connected_components",
    "get_rings_for_graph",
    "get_fused_ring_systems",
]
