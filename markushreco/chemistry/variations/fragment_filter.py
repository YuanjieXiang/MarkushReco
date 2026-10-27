"""Noisy Molecular Fragment Filtering.

MolScribe is sensitive to image noise, hallucinating isolated fragments outside the core scaffold. Assuming
a single target molecule: connected components other than core scaffold and variable substituents are noise.
To guard against split scaffolds, only strictly linear pure carbon fragments (isolated C or 1-4
carbon linear chains without branches or rings) are filtered.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

_MAX_CHAIN_ATOMS = 4
_CHARGE_CHARS = set("+-")


def _is_carbon_symbol(symbol: Any) -> bool:
    """Check if atom symbol resolves to carbon after stripping brackets and formal charge."""
    s = str(symbol).strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    if s in ("C", "c"):
        return True
    if not s.startswith("C"):
        return False
    return all(ch.isdigit() or ch in _CHARGE_CHARS or ch in "Hh" for ch in s[1:])


def _component_degrees(comp: List[int], bonds: List[Dict[str, Any]]):
    """Returns (dict of atom degrees in component, bond count in component)."""
    idx_set = set(comp)
    deg = {i: 0 for i in comp}
    edge_count = 0
    for b in bonds:
        ep = b.get("endpoint_atoms")
        if ep is None:
            continue
        u, v = int(ep[0]), int(ep[1])
        if u in idx_set and v in idx_set:
            deg[u] += 1
            deg[v] += 1
            edge_count += 1
    # Self-loops increment degree by 2 and bonds by 1, preserving the atom conservatively.
    return deg, edge_count


def _is_small_pure_carbon_chain(comp: List[int], atoms: List[Dict[str, Any]],
                                bonds: List[Dict[str, Any]]) -> bool:
    """Strict linear pure carbon chain test: 1<=V<=4, all carbon, max degree <= 2, acyclic (E==V-1).

    Isolated C (V=1, E=0) satisfies; branched carbons or rings (E==V) do not.
    """
    v = len(comp)
    if not (1 <= v <= _MAX_CHAIN_ATOMS):
        return False
    if not all(_is_carbon_symbol(a.get("atom_symbol"))
               for a in (atoms[i] for i in comp)):
        return False
    deg, edge_count = _component_degrees(comp, bonds)
    if any(d > 2 for d in deg.values()):
        return False
    return edge_count == v - 1


def _connected_components(atoms: List[Dict[str, Any]],
                          bonds: List[Dict[str, Any]]) -> List[List[int]]:
    """Find connected components via BFS; returns list of atom index lists."""
    n = len(atoms)
    adj = [[] for _ in range(n)]
    for b in bonds:
        ep = b.get("endpoint_atoms")
        if ep is None:
            continue
        u, v = int(ep[0]), int(ep[1])
        if 0 <= u < n and 0 <= v < n:
            adj[u].append(v)
            adj[v].append(u)

    comps: List[List[int]] = []
    visited = [False] * n
    for i in range(n):
        if visited[i]:
            continue
        stack = [i]
        visited[i] = True
        nodes: List[int] = []
        while stack:
            cur = stack.pop()
            nodes.append(cur)
            for nb in adj[cur]:
                if not visited[nb]:
                    visited[nb] = True
                    stack.append(nb)
        comps.append(nodes)
    return comps


def filter_noise_fragments(mol_pred: Dict[str, Any],
                           position_variations: List[Dict[str, Any]]):
    """Filter noisy fragments and remap position_variations atom indices.

    Rules:
      - Core scaffold = largest connected component containing no variable attachment atoms.
      - Variable substituent component = component containing anchor/branch nodes.
      - Pruned = remaining components satisfying strict linear pure carbon criteria; all others kept.

    Returns (mol_pred, position_variations, debug).
    debug = {"removed_atom_count", "removed_component_count", "removed_symbols"}。
    Returns original inputs when no candidates exist (zero overhead).
    """
    if not isinstance(mol_pred, dict):
        return mol_pred, position_variations, {}
    atoms: List[Dict[str, Any]] = mol_pred.get("atoms") or []
    bonds: List[Dict[str, Any]] = mol_pred.get("bonds") or []
    if not atoms:
        return mol_pred, position_variations, {}

    comps = _connected_components(atoms, bonds)

    variable_atoms = set()
    for pv in position_variations:
        anchor = pv.get("anchor_idx")
        if anchor is not None:
            variable_atoms.add(int(anchor))
        for b in pv.get("branch_nodes", []):
            variable_atoms.add(int(b))

    # Core scaffold = largest non-variable component
    main_cid: Optional[int] = None
    main_size = -1
    for cid, comp in enumerate(comps):
        if any(i in variable_atoms for i in comp):
            continue
        if len(comp) > main_size:
            main_size = len(comp)
            main_cid = cid
    if main_cid is None:
        # All components are variable (pathological) -> skip filtering
        return mol_pred, position_variations, {}

    keep = set(comps[main_cid])
    for cid, comp in enumerate(comps):
        if any(i in variable_atoms for i in comp):
            keep.update(comp)

    # Deletion candidates: non-scaffold, non-variable, strictly linear carbon chains
    dead = set()
    removed_symbols: List[str] = []
    for comp in comps:
        if all(i in keep for i in comp):
            continue
        if not _is_small_pure_carbon_chain(comp, atoms, bonds):
            continue
        dead.update(comp)
        removed_symbols.extend(str(atoms[i].get("atom_symbol", "?")) for i in comp)

    if not dead:
        return mol_pred, position_variations, {}

    # Compact atoms: drop pruned atoms and build old_to_new mapping
    old_to_new: Dict[int, int] = {}
    new_atoms: List[Dict[str, Any]] = []
    for i, a in enumerate(atoms):
        if i in dead:
            continue
        old_to_new[i] = len(new_atoms)
        new_atoms.append(a)
    mol_pred["atoms"] = new_atoms

    # Rewrite bonds: drop bonds with pruned atoms, remap endpoints to new indices
    new_bonds: List[Dict[str, Any]] = []
    for b in bonds:
        ep = b.get("endpoint_atoms")
        if ep is None:
            continue
        u, v = int(ep[0]), int(ep[1])
        if u in dead or v in dead:
            continue
        nu, nv = old_to_new.get(u), old_to_new.get(v)
        if nu is None or nv is None:
            continue
        b["endpoint_atoms"] = (nu, nv) if isinstance(ep, tuple) else [nu, nv]
        new_bonds.append(b)
    mol_pred["bonds"] = new_bonds

    # Remap position_variations (anchor/branch/ring point strictly to retained atoms)
    def _remap_idx_list(indices, mapping):
        out = []
        for i in indices or []:
            try:
                out.append(mapping[int(i)])
            except (KeyError, TypeError, ValueError):
                continue
        return out

    new_pv: List[Dict[str, Any]] = []
    for pv in position_variations:
        anchor = pv.get("anchor_idx")
        anchor_new = None
        if anchor is not None:
            try:
                anchor_new = old_to_new.get(int(anchor))
            except (TypeError, ValueError):
                anchor_new = None
        branch_new = _remap_idx_list(pv.get("branch_nodes", []), old_to_new)
        ring_new = _remap_idx_list(pv.get("ring_atoms", []), old_to_new)
        if anchor_new is None or not branch_new:
            continue  # Defensive guard: pruned atom referenced -> drop variation entry
        pv["anchor_idx"] = anchor_new
        pv["branch_nodes"] = branch_new
        pv["ring_atoms"] = ring_new
        if "candidate_atoms" in pv:
            pv["candidate_atoms"] = _remap_idx_list(pv.get("candidate_atoms", []), old_to_new)
        new_pv.append(pv)

    debug = {
        "removed_atom_count": len(dead),
        "removed_component_count": len({cid for cid, comp in enumerate(comps)
                                        if any(i in dead for i in comp)}),
        "removed_symbols": "".join(removed_symbols),
    }
    return mol_pred, new_pv, debug
