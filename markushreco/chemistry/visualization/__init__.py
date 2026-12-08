# -*- coding: utf-8 -*-
"""Unified Molecular Structure Visualization Package (MarkushReco).

Single source of truth for:
- Mode 1 (mol_pred overlay): Debug / annotation overlay.
- Mode 2A (real_coords): Clean canvas with preserved pixel coordinates, RDKit atomLabel text, and overlays (stage slicing).
- Mode 2B (standard_2d): Textbook 2D layout with anti-collision variable position radial placement, purple centroid dashed lines, brackets, and GT cleaner (GT vs Final).
"""

from .visual_ir import VisualMolIR, normalize_to_visual_ir
from .format_exporter import svg_to_png_bytes, export_svg_as, export_bgr_as
from .depict_engine import (
    render_2d_structure,
    render_markush_structure,
    get_substituent_highlights,
    _parse_cx_or_smiles,
)
from .coordinate_conformer import build_mol_with_coordinates
from .standard_2d_depict import arrange_variable_positions_standard_2d
from .ring_edge_allocator import allocate_ring_edges, get_external_ring_edges
from .gt_cleaner import clean_gt_cxsmiles_molecule
from .atom_normalizer import normalize_atom_dict, parse_charged_element, clean_chiral_symbol
from .valence_guard import detach_pos_var_bonds_safe, sanitize_mol_safe
from .markush_svg_overlay import (
    POS_VAR_HALO_HEX,
    POS_VAR_HIGHLIGHT_RGB,
    POS_VAR_STROKE_HEX,
    REPEAT_UNIT_PALETTE,
    has_explicit_locant,
    extract_position_variations,
    extract_repeating_units,
    render_svg_markush_overlays,
)
from markushreco.core.utils.mol_visualizer import render_image_overlay, visualize_mol_graph

__all__ = [
    "VisualMolIR",
    "normalize_to_visual_ir",
    "svg_to_png_bytes",
    "export_svg_as",
    "export_bgr_as",
    "render_2d_structure",
    "render_image_overlay",
    "visualize_mol_graph",
    "render_markush_structure",
    "get_substituent_highlights",
    "_parse_cx_or_smiles",
    "build_mol_with_coordinates",
    "arrange_variable_positions_standard_2d",
    "allocate_ring_edges",
    "get_external_ring_edges",
    "clean_gt_cxsmiles_molecule",
    "normalize_atom_dict",
    "parse_charged_element",
    "clean_chiral_symbol",
    "detach_pos_var_bonds_safe",
    "sanitize_mol_safe",
    "POS_VAR_STROKE_HEX",
    "POS_VAR_HALO_HEX",
    "POS_VAR_HIGHLIGHT_RGB",
    "REPEAT_UNIT_PALETTE",
    "has_explicit_locant",
    "extract_position_variations",
    "extract_repeating_units",
    "render_svg_markush_overlays",
]

