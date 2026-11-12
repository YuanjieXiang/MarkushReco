# -*- coding: utf-8 -*-
"""Markush Structure Integration Package (Category 2).

Integrates:
- MarkushIntegrator / integrate_markush_structures
- extract_brackets_and_repeat_units
- detect_crossing_bonds_for_contour
- integrate_position_variations
"""

from __future__ import annotations

from .brackets import extract_brackets_and_repeat_units
from .crossing_bonds import detect_crossing_bonds_for_contour
from .position_variations import integrate_position_variations
from .integrator import MarkushIntegrator, integrate_markush_structures

__all__ = [
    "extract_brackets_and_repeat_units",
    "detect_crossing_bonds_for_contour",
    "integrate_position_variations",
    "MarkushIntegrator",
    "integrate_markush_structures",
]
