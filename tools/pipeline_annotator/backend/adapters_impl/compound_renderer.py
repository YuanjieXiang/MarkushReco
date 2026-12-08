# -*- coding: utf-8 -*-
"""High-contrast Chemical Structure SVG Depicter & Substituent Highlighter.

Adapter layer in tools.pipeline_annotator, delegating core chemistry depiction
to markushreco.chemistry.visualization and markushreco.chemistry.depict.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple, Union

from rdkit import Chem

from markushreco.chemistry.depict import calculate_mol_props as base_calculate_mol_props
from markushreco.chemistry.visualization import (
    build_mol_with_coordinates,
    detach_pos_var_bonds_safe,
    get_substituent_highlights,
    render_markush_structure,
    _parse_cx_or_smiles,
)

log = logging.getLogger(__name__)

# Default pastel highlight color (Soft Green/Teal for substituent variation & derivatives)
DEFAULT_HIGHLIGHT_RGB = (0.40, 0.86, 0.75)


def calculate_mol_props(smiles: str) -> Dict[str, Any]:
    """Calculate molecular formula, molecular weight, and canonical SMILES."""
    props = base_calculate_mol_props(smiles)
    return {
        "valid": props["valid"],
        "smiles": props["smiles"],
        "formula": props["formula"],
        "mw": round(float(props["mw"]), 2) if props["valid"] else None,
    }


def _detach_pos_var_bonds(rw: Chem.RWMol, pos_vars: List[Dict[str, Any]]) -> None:
    """Safely remove solid bonds connecting variable-position anchors with valence guards."""
    detach_pos_var_bonds_safe(rw, pos_vars)


def build_mol_with_predicted_coords(mol_dict: Dict[str, Any]) -> Optional[Chem.Mol]:
    """Build an RDKit Mol from predicted graph atoms/bonds with a 2D Conformer from predicted (x, y) coordinates."""
    res = build_mol_with_coordinates(mol_dict)
    if res is not None:
        return res
    raw_smi = str((mol_dict or {}).get("cxsmiles") or (mol_dict or {}).get("smiles") or "")
    return _parse_cx_or_smiles(raw_smi)


def render_clean_svg(
    smiles_or_mol: Union[str, Chem.Mol, Dict[str, Any]],
    width: int = 360,
    height: int = 240,
    highlight_atoms: Optional[List[int]] = None,
    highlight_bonds: Optional[List[int]] = None,
    highlight_rgb: Tuple[float, float, float] = DEFAULT_HIGHLIGHT_RGB,
    core_mol: Optional[Chem.Mol] = None,
    undetermined_pos_vars: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Render a 2D SVG with ring-center dashed variable bonds and multi-fragment repeating unit brackets."""
    mode = "real_coords" if (isinstance(smiles_or_mol, dict) and bool(smiles_or_mol.get("atoms"))) else "standard_2d"
    return render_markush_structure(
        data=smiles_or_mol,
        mode=mode,
        size=(width, height),
        highlight_atoms=highlight_atoms,
        highlight_bonds=highlight_bonds,
        highlight_rgb=highlight_rgb,
        output_format="svg",
        pos_vars=undetermined_pos_vars,
    )


def render_aligned_svg(
    cmpd_mol: Any,
    core_mol: Optional[Any] = None,
    size: Tuple[int, int] = (220, 160),
    highlight_color: Tuple[float, float, float] = DEFAULT_HIGHLIGHT_RGB,
) -> str:
    """Backward-compatible wrapper around render_clean_svg with core alignment."""
    return render_clean_svg(
        cmpd_mol,
        width=size[0],
        height=size[1],
        highlight_rgb=highlight_color,
        core_mol=core_mol,
    )


__all__ = [
    "calculate_mol_props",
    "build_mol_with_predicted_coords",
    "get_substituent_highlights",
    "render_clean_svg",
    "render_aligned_svg",
]
