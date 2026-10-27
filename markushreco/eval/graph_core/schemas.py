#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Data schemas and exceptions for Markush graph parsing and isomorphism."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class MSection:
    """Parsed CXSMILES positional variation block: ``m:connector:ring.ring``."""

    connector: int
    atoms: frozenset[int]


@dataclass(frozen=True)
class SGroupSection:
    """Parsed CXSMILES substance group: ``Sg:kind:atoms:fields...``."""

    kind: str
    atoms: frozenset[int]
    fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class BondStereoSection:
    """Parsed CXSMILES bond stereochemistry constraint."""

    kind: str
    begin: int
    end: int


@dataclass(frozen=True)
class ComponentGroup:
    """Parsed CXSMILES component-grouping constraint (``f:0.1,2.3``)."""

    components: tuple[frozenset[int], ...]


@dataclass(frozen=True)
class LinkNodeSection:
    """Parsed CXSMILES link-node section (``LN:center:min.max.outer1.outer2``)."""

    center: int
    bounds: tuple[int, int]
    outer_atoms: tuple[int, ...] = ()


@dataclass
class ParsedMarkushGraph:
    """Intermediate representation of a Markush CXSMILES structure."""

    raw: str
    core: str = ""
    extension: str = ""
    mol: Any = None
    atom_labels: dict[int, str] = field(default_factory=dict)
    connection_points: tuple[int, ...] = ()
    m_sections: tuple[MSection, ...] = ()
    sg_sections: tuple[SGroupSection, ...] = ()
    bond_stereo_sections: tuple[BondStereoSection, ...] = ()
    core_bond_stereo_sections: tuple[BondStereoSection, ...] = ()
    component_groups: tuple[ComponentGroup, ...] = ()
    link_nodes: tuple[LinkNodeSection, ...] = ()
    valid: bool = False
    error: str = ""


@dataclass(frozen=True)
class MarkushEqualityResult:
    """Detailed verdict for Markush graph isomorphism equality."""

    equal: bool
    valid_gt: bool
    valid_pred: bool
    gt_error: str = ""
    pred_error: str = ""
    error: str = ""
    states_visited: int = 0


@dataclass(frozen=True)
class MarkushCanonicalResult:
    """Deterministic canonical signature for a Markush graph."""

    valid: bool
    signature: str = ""
    error: str = ""
    states_visited: int = 0


class _SearchLimitExceededError(RuntimeError):
    """Raised when the backtracking search state budget is exceeded."""


__all__ = [
    "MSection",
    "SGroupSection",
    "BondStereoSection",
    "ComponentGroup",
    "LinkNodeSection",
    "ParsedMarkushGraph",
    "MarkushEqualityResult",
    "MarkushCanonicalResult",
    "_SearchLimitExceededError",
]
