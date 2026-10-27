# -*- coding: utf-8 -*-
"""MolRecBench-Wild position variation expansion engine.

Expands ring position variations into MolRecBench-Wild CARBON representation:
- Case A: Stoichiometric halogen variation groups (e.g. F8, F7 cross-ring saturated carbon allocation)
- Case B: Concrete functional groups (e.g. NO2, OH retained as single group connected to wildcard [?])
- Case C: Generic variation groups (e.g. R, Ar, * expanded to [Rα], [Rβ] radial outward pseudo-atoms)
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from markushreco.chemistry.serialization.carbon_helpers import (
    GREEK_LETTERS,
    SPECIFIC_FUNCTIONAL_GROUPS,
    _bond_endpoints,
    _format_symbol_for_carbon,
    _infer_ring_position_variations,
    _is_generic_variable_label,
    _normalize_bond_type,
    _radial_outward_coord,
    _vacant_valence,
)

logger = logging.getLogger(__name__)


def _atom_pixel_coord(
    raw_atoms: List[Dict[str, Any]],
    index: int,
    _W: float = 1.0,
    _H: float = 1.0,
) -> Tuple[float, float]:
    """Return atom pixel coordinates, falling back to normalized if _W=_H=1.0."""
    if index < 0 or index >= len(raw_atoms):
        return 0.0, 0.0
    a = raw_atoms[index]
    return float(a.get("x", 0.0)) * _W, float(a.get("y", 0.0)) * _H


def _count_exocyclic_bonds(
    raw_bonds: List[Dict[str, Any]],
    atom_idx: int,
    ring_set: Set[int],
    branch_set: Set[int],
) -> int:
    """Count exocyclic bonds connecting atom_idx to atoms outside ring and branch."""
    cnt = 0
    for b in raw_bonds:
        u, v = _bond_endpoints(b)
        if u is None or v is None:
            continue
        if (u == atom_idx and v not in ring_set and v not in branch_set) or \
           (v == atom_idx and u not in ring_set and u not in branch_set):
            cnt += 1
    return cnt


def _expand_halogen_substituents(
    elem: str,
    hal_count: int,
    ring: List[int],
    free_ring_atoms: List[int],
    raw_atoms: List[Dict[str, Any]],
    raw_bonds: List[Dict[str, Any]],
    branch_set: Set[int],
    anchor: int,
    clean_sym: str,
) -> List[Tuple[str, int, List[int]]]:
    """Allocate stoichiometric halogen atoms to saturated carbons of the ring (Case A)."""
    additions: List[Tuple[str, int, List[int]]] = []
    carbon_ring = [
        r for r in ring
        if r < len(raw_atoms) and raw_atoms[r].get("atom_symbol", "C").strip("[]").capitalize() in ("C", "C")
    ]
    if not carbon_ring:
        carbon_ring = ring

    # 1. Count occupied valence bonds on each ring carbon
    used_val: Dict[int, int] = {r: 0 for r in carbon_ring}
    for b in raw_bonds:
        u, v = _bond_endpoints(b)
        if u is None or v is None:
            continue
        if u in branch_set or v in branch_set or u == anchor or v == anchor:
            continue

        bt = _normalize_bond_type(
            b.get("bond_type") if b.get("bond_type") is not None else b.get("bond", 1)
        )
        bo = 2 if bt in (2, 14) else (3 if bt == 3 else (4 if bt == 4 else 1))
        if u in used_val:
            used_val[u] += bo
        if v in used_val:
            used_val[v] += bo

    # 2. Calculate remaining valence for each ring carbon (saturated carbon valence = 4)
    free_val_map: Dict[int, int] = {
        r: max(0, 4 - used_val[r]) for r in carbon_ring
    }
    total_free = sum(free_val_map.values())

    if hal_count == total_free and total_free > 0:
        for target_r in carbon_ring:
            for _ in range(free_val_map[target_r]):
                additions.append((elem, target_r, list(ring)))
    elif total_free > 0 and hal_count <= total_free:
        rem = hal_count
        for target_r in sorted(carbon_ring, key=lambda x: free_val_map[x], reverse=True):
            alloc = min(rem, free_val_map[target_r])
            for _ in range(alloc):
                additions.append((elem, target_r, list(ring)))
            rem -= alloc
            if rem <= 0:
                break
    elif total_free > 0 and hal_count > total_free:
        base_alloc = hal_count // len(carbon_ring)
        rem = hal_count % len(carbon_ring)
        for idx_c, target_r in enumerate(carbon_ring):
            cnt_alloc = base_alloc + (1 if idx_c < rem else 0)
            for _ in range(cnt_alloc):
                additions.append((elem, target_r, list(ring)))
    else:
        for k, target_r in enumerate(free_ring_atoms):
            g_char = GREEK_LETTERS[k] if k < len(GREEK_LETTERS) else str(k)
            additions.append((f"[{clean_sym}{g_char}]", target_r, list(ring)))

    return additions


def expand_position_variations_for_carbon(
    raw_atoms: List[Dict[str, Any]],
    raw_bonds: List[Dict[str, Any]],
    position_variations: Optional[List[Dict[str, Any]]],
    expand_position_variations: bool,
    removed_atom_indices: Set[int],
    _W: float,
    _H: float,
    image_size: Optional[Tuple[int, int]] = None,
) -> Tuple[List[Tuple[str, int, List[int]]], List[Dict[str, Any]], List[Tuple[int, int, int]]]:
    """Expand uncertain ring position variations for MolRecBench-Wild CARBON dictionary.

    :param raw_atoms: Molecular atom dictionaries
    :param raw_bonds: Molecular bond dictionaries
    :param position_variations: Position variation descriptors
    :param expand_position_variations: Flag indicating whether expansion is enabled
    :param removed_atom_indices: Set of atom indices to drop (mutated in-place)
    :param _W: Image width scale factor
    :param _H: Image height scale factor
    :param image_size: Optional (width, height) override
    :return: (expanded_additions, extra_atoms, extra_bonds)
    """
    expanded_additions: List[Tuple[str, int, List[int]]] = []
    extra_atoms: List[Dict[str, Any]] = []
    extra_bonds: List[Tuple[int, int, int]] = []

    if not expand_position_variations:
        return expanded_additions, extra_atoms, extra_bonds

    if image_size:
        _W = float(image_size[0])
        _H = float(image_size[1])

    def _atom_px(idx: int) -> Tuple[float, float]:
        return _atom_pixel_coord(raw_atoms, idx, _W, _H)

    # Fallback rule: when no position variation is detected on the ring,
    # treat the single generic/unknown substituent as the position variation for this ring.
    inferred_pvs = _infer_ring_position_variations(raw_atoms, raw_bonds, position_variations)
    if inferred_pvs:
        position_variations = list(position_variations or []) + inferred_pvs

    if not position_variations:
        return expanded_additions, extra_atoms, extra_bonds

    for pv in position_variations:
        anchor = pv.get("anchor_idx")
        ring = pv.get("ring_atoms", [])
        branch = [n for n in pv.get("branch_nodes", []) if n != anchor]

        if anchor is None or not ring:
            continue

        ring_set = set(ring)
        branch_set = set(pv.get("branch_nodes", []))

        # Vacancy criteria:
        # 1) No exocyclic bonds to non-branch atoms;
        # 2) Atom has vacant valence capacity excluding this branch.
        free_ring_atoms = [
            r for r in ring
            if _count_exocyclic_bonds(raw_bonds, r, ring_set, branch_set) == 0
            and _vacant_valence(r, raw_atoms, raw_bonds, branch_set) >= 1.0
        ]
        if not free_ring_atoms:
            continue

        # Extract original substituent symbol and normalized label
        subst_root = branch[0] if branch else anchor
        orig_sym = raw_atoms[subst_root].get("atom_symbol", "R") if subst_root < len(raw_atoms) else "R"
        clean_sym = _format_symbol_for_carbon(orig_sym).strip("[]")

        # Remove false in-ring placeholder carbon anchor in all cases
        removed_atom_indices.add(anchor)

        # -------------------------------------------------------------
        # Case A: Stoichiometric halogen substituents (e.g. F8, F7 cross-ring leads)
        # -------------------------------------------------------------
        m_hal = re.match(r"^\[?(F|Cl|Br|I)(\d+)\]?$", clean_sym, re.IGNORECASE)
        if m_hal and ring:
            elem = m_hal.group(1).capitalize()
            hal_count = int(m_hal.group(2))
            if branch:
                removed_atom_indices.add(subst_root)

            hal_adds = _expand_halogen_substituents(
                elem=elem,
                hal_count=hal_count,
                ring=ring,
                free_ring_atoms=free_ring_atoms,
                raw_atoms=raw_atoms,
                raw_bonds=raw_bonds,
                branch_set=branch_set,
                anchor=anchor,
                clean_sym=clean_sym,
            )
            expanded_additions.extend(hal_adds)

        # -------------------------------------------------------------
        # Case B: Concrete chemical functional groups (O2N, NO2, OH, CF3, etc.)
        # MolRecBench Case 4: Single unknown site, retain functional group and connect to wildcard [?]
        # -------------------------------------------------------------
        elif clean_sym.upper() in SPECIFIC_FUNCTIONAL_GROUPS:
            if subst_root in removed_atom_indices:
                removed_atom_indices.remove(subst_root)
            formatted_fg = _format_symbol_for_carbon(orig_sym)
            if subst_root < len(raw_atoms):
                raw_atoms[subst_root]["atom_symbol"] = formatted_fg

            fg_xy = _atom_px(subst_root) if subst_root < len(raw_atoms) else (0.0, 0.0)
            ring_xy = [_atom_px(r) for r in ring]
            q_coord = [
                round(v, 4)
                for v in _radial_outward_coord(fg_xy, ring_xy, step_ratio=1.15, min_step=18.0)
            ]
            extra_idx = len(extra_atoms)
            extra_atoms.append({"symbol": "[?]", "coord": q_coord})
            extra_bonds.append((subst_root, extra_idx, 1))

        # -------------------------------------------------------------
        # Case C: Generic variable R groups (R, Ar, *, etc.)
        # MolRecBench Case 9: Expand as [Rα], [Rβ]... connected to each vacant scaffold ring carbon
        # -------------------------------------------------------------
        else:
            if branch:
                removed_atom_indices.add(subst_root)

            if clean_sym in ("C", "*", "", "Ar", "R", "Het", "X", "Y"):
                clean_sym = "R"
            elif clean_sym.startswith("Ar") and clean_sym[2:].isdigit():
                clean_sym = "R" + clean_sym[2:]
            elif pv.get("inferred") and not _is_generic_variable_label(clean_sym):
                clean_sym = "R"

            for k, target_r in enumerate(free_ring_atoms):
                g_char = GREEK_LETTERS[k] if k < len(GREEK_LETTERS) else str(k)
                expanded_additions.append((f"[{clean_sym}{g_char}]", target_r, list(ring)))

    return expanded_additions, extra_atoms, extra_bonds
