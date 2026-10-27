# -*- coding: utf-8 -*-
"""Helper utilities and constants for chemical invariant validation and repair."""

from __future__ import annotations

from typing import Any, Dict, Set, Tuple

from markushreco.chemistry.graph_utils import extract_bond_endpoints, normalize_bond_order

COMMON_SALTS: Set[str] = {"Na", "K", "Li", "Ca", "Mg", "Cl", "Br", "I", "F", "Zn", "Al", "Fe"}


def parse_endpoints(b: Dict[str, Any]) -> Tuple[int, int]:
    """Extract integer endpoint indices (u, v) from a bond dictionary."""
    ep = extract_bond_endpoints(b)
    if ep is not None:
        return ep
    return (0, 1)


def parse_bond_order(b: Dict[str, Any]) -> float:
    """Parse numeric bond order equivalent (single=1, double=2, triple=3, aromatic=1.5)."""
    raw = b.get("order", b.get("type", b.get("bond_type", 1)))
    return normalize_bond_order(raw)


__all__ = ["COMMON_SALTS", "parse_endpoints", "parse_bond_order"]
