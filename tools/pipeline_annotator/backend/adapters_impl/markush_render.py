# -*- coding: utf-8 -*-
"""Markush Special Structure Depiction Adapters (Delegating to markushreco).

Maintains backward-compatible API bindings for pipeline_annotator.
Core depiction algorithms are decoupled in markushreco.chemistry.visualization.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from markushreco.chemistry.visualization import (
    REPEAT_UNIT_PALETTE,
    has_explicit_locant,
    extract_position_variations,
    extract_repeating_units,
    render_svg_markush_overlays,
)

log = logging.getLogger(__name__)


def __getattr__(name: str):
    if name in ("render_aligned_svg", "render_clean_svg", "calculate_mol_props", "get_substituent_highlights"):
        from . import compound_renderer
        return getattr(compound_renderer, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "REPEAT_UNIT_PALETTE",
    "has_explicit_locant",
    "extract_position_variations",
    "extract_repeating_units",
    "render_svg_markush_overlays",
]
