# -*- coding: utf-8 -*-
"""API Data Types and Structural Contracts.

Defines low-level TypedDict structures, field validators, and value extractors
used across MarkushReco API and pipelines.
"""

from __future__ import annotations

from markushreco.pipeline.schemas import (
    AtomDict,
    BondDict,
    CrossingBondDict,
    RepeatUnitDict,
    PositionVariationDict,
    AttachmentPointDict,
    MolPredDict,
    MolRecBenchCarbonDict,
    MolRecBenchSmilesRecord,
    SubstituentDebugDict,
    validate_mol_pred,
    validate_repeat_unit,
    validate_position_variation,
    get_atom_symbol,
    get_atom_coords,
    get_bond_endpoints,
    clone_mol_pred,
)

__all__ = [
    "AtomDict",
    "BondDict",
    "CrossingBondDict",
    "RepeatUnitDict",
    "PositionVariationDict",
    "AttachmentPointDict",
    "MolPredDict",
    "MolRecBenchCarbonDict",
    "MolRecBenchSmilesRecord",
    "SubstituentDebugDict",
    "validate_mol_pred",
    "validate_repeat_unit",
    "validate_position_variation",
    "get_atom_symbol",
    "get_atom_coords",
    "get_bond_endpoints",
    "clone_mol_pred",
]
