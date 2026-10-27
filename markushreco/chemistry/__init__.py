# -*- coding: utf-8 -*-
"""MarkushReco Chemistry & Substituents Domain.

Encompasses:
- substituents: Substituent text parsing, IUPAC resolution, OPSIN integration, formula geometry.
- variations: Markush topological variations (positional, frequency, bracket matching).
- normalizers: Molecule graph normalization (explicit hydrogens, chirality, isolated fragments).
- serialization: Chemical graph serialization (CXSMILES, MolRecBench).
"""

from __future__ import annotations

from .guards import (
    ChemicalInvariantGuard,
    InvariantIssue,
    InvariantSeverity,
    ValidationReport,
)

__all__ = [
    "ChemicalInvariantGuard",
    "InvariantIssue",
    "InvariantSeverity",
    "ValidationReport",
]

