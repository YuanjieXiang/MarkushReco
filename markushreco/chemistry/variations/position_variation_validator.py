# -*- coding: utf-8 -*-
"""
Position Variation Constraint Validator.
Validates structural integrity and chemical constraints for variable position substituents.
"""

from __future__ import annotations
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from rdkit import Chem

from markushreco.chemistry.graph_utils import (
    extract_bond_endpoints as _extract_bond_endpoints,
    get_rings_for_graph,
    get_fused_ring_systems,
)
from markushreco.core.constants import DEFAULT_VALENCE_LIMITS

log = logging.getLogger(__name__)

_RE_ELEMENT_START = re.compile(r"^([A-Z][a-z]?)")


class ValidationResult(tuple):
    """Compatibility helper for (bool, str) tuple and .get('valid') dict attribute."""
    def __new__(cls, valid: bool, message: str = ""):
        return super().__new__(cls, (valid, message))

    @property
    def valid(self) -> bool:
        return self[0]

    @property
    def message(self) -> str:
        return self[1]

    def get(self, key: str, default: Any = None) -> Any:
        if key == "valid":
            return self[0]
        elif key in ("message", "reason", "error_code"):
            return self[1]
        return default


def validate_position_variation_atom(
    atoms: List[Any],
    bonds: List[Any],
    pv: Any = None,
    target_atom_idx: Optional[int] = None,
    candidate_atoms: Optional[List[int]] = None,
    rings: Optional[List[List[int]]] = None,
) -> ValidationResult:
    """
    Validate validity and topological constraints of an individual position variation record:
    1. Constraint 1: Atom valence check (normal bond orders + 1.0 for floating bond <= max valence);
    2. Constraint 2: Must connect to multiple (>= 2) candidate floating bonds;
    3. Constraint 3: Candidate floating bond atoms must belong to the same parent ring structure.
    """
    if pv is None:
        anchor_idx = target_atom_idx
        cands = candidate_atoms if candidate_atoms is not None else []
    elif isinstance(pv, dict):
        anchor_idx = pv.get("anchor_idx", target_atom_idx)
        cands = pv.get("candidate_atoms", candidate_atoms or [])
    else:
        anchor_idx = getattr(pv, "anchor_idx", target_atom_idx)
        cands = getattr(pv, "candidate_atoms", candidate_atoms or [])

    if anchor_idx is None:
        return ValidationResult(False, "Position variation missing anchor_idx definition")
    try:
        anchor_idx = int(anchor_idx)
    except (ValueError, TypeError):
        return ValidationResult(False, f"Invalid anchor_idx type: {anchor_idx}")

    if not (0 <= anchor_idx < len(atoms)):
        return ValidationResult(False, f"Position variation anchor_idx {anchor_idx} out of bounds [0, {len(atoms) - 1}]")

    # --- Constraint 1: Floating bond shares 1.0 valence; total used valence must not exceed max valence ---
    normal_bond_order_sum = 0.0
    for b in bonds:
        ep = _extract_bond_endpoints(b)
        if ep is None:
            continue
        u, v = ep
        if u == anchor_idx or v == anchor_idx:
            order = 1.0
            if isinstance(b, dict):
                order = float(b.get("order", 1))
            elif hasattr(b, "order"):
                order = float(getattr(b, "order", 1))
            normal_bond_order_sum += order

    total_used_valence = normal_bond_order_sum + 1.0

    anchor_atom = atoms[anchor_idx]
    sym = ""
    if isinstance(anchor_atom, dict):
        sym = str(anchor_atom.get("atom_symbol", anchor_atom.get("symbol", "C"))).strip()
    elif hasattr(anchor_atom, "symbol"):
        sym = str(getattr(anchor_atom, "symbol", "C")).strip()
    elif hasattr(anchor_atom, "atom_symbol"):
        sym = str(getattr(anchor_atom, "atom_symbol", "C")).strip()

    if sym.startswith("[") and sym.endswith("]"):
        sym = sym[1:-1]
    m_sym = _RE_ELEMENT_START.match(sym)
    elem = m_sym.group(1) if m_sym else sym

    max_val = DEFAULT_VALENCE_LIMITS.get(elem, 4)
    if total_used_valence > max_val:
        return ValidationResult(
            False,
            f"Constraint 1 failed (valence exceeded / normal bonds): atom {elem} (idx {anchor_idx}) max valence is {max_val}, "
            f"normal bonds occupy {normal_bond_order_sum}, floating bonds occupy 1.0, total {total_used_valence} > {max_val}"
        )

    # --- Constraint 2: Must connect to multiple (>= 2) candidate floating bonds ---
    cand_set: Set[int] = set()
    for c in cands:
        try:
            cand_set.add(int(c))
        except (ValueError, TypeError):
            continue

    if len(cand_set) < 2:
        return ValidationResult(
            False,
            f"Constraint 2 failed: position variation atom must connect to multiple (>= 2) candidate sites, "
            f"currently only {len(cand_set)} candidate sites provided"
        )

    # --- Constraint 3: Candidate floating bond atoms must belong to the same parent ring or fused system ---
    if rings is None:
        rings = get_rings_for_graph(atoms, bonds)

    if rings:
        systems = get_fused_ring_systems(rings)
        same_system_found = False
        for sys_atoms in systems:
            if cand_set.issubset(sys_atoms):
                same_system_found = True
                break

        if not same_system_found:
            return ValidationResult(
                False,
                f"Constraint 3 validation failed: candidate floating bond atoms {sorted(list(cand_set))} must all belong to the same parent ring structure (or fused system)"
            )

    return ValidationResult(True, "")


def validate_all_position_variations(
    atoms: List[Any],
    bonds: List[Any],
    position_variations: List[Any],
) -> Tuple[bool, str]:
    """Batch validate all position variation groups in molecule"""
    if not position_variations:
        return True, ""

    rings = get_rings_for_graph(atoms, bonds)
    for idx, pv in enumerate(position_variations):
        ok, reason = validate_position_variation_atom(atoms, bonds, pv, rings=rings)
        if not ok:
            return False, f"Position variation group {idx + 1} validation failed: {reason}"

    return True, ""
