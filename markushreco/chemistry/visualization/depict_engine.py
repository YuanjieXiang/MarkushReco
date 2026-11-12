# -*- coding: utf-8 -*-
"""Unified Markush Molecular Structure Depict Engine.

Decoupled core module in markushreco.chemistry.visualization.
Single source of truth for molecular structure depiction across MarkushReco:
- Mode "real_coords": Preserved pixel coordinates on clean white canvas (for stage slicing/inspection).
- Mode "standard_2d": Textbook 2D layout with anti-collision variable position radial placement (for GT vs Final comparison).
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from PIL import Image
from rdkit import Chem
from rdkit.Chem import rdDepictor
from rdkit.Chem.Draw import rdMolDraw2D

# Enable CoordGen globally for 2D depiction
rdDepictor.SetPreferCoordGen(True)

try:
    import cairosvg
except (ImportError, OSError):
    cairosvg = None


def _safe_svg2png(bytestring: bytes, output_width: int, output_height: int) -> bytes:
    if cairosvg is None:
        raise ImportError(
            "cairosvg is required for SVG to PNG conversion but is not installed or Cairo library is missing. "
            "Please install it via 'pip install cairosvg' and ensure libcairo is available."
        )
    return cairosvg.svg2png(bytestring=bytestring, output_width=output_width, output_height=output_height)

from markushreco.chemistry.depict import _parse_cx_or_smiles
from .coordinate_conformer import build_mol_with_coordinates
from .gt_cleaner import clean_gt_cxsmiles_molecule
from .markush_svg_overlay import (
    extract_position_variations,
    extract_repeating_units,
    render_svg_markush_overlays,
)
from .standard_2d_depict import arrange_variable_positions_standard_2d, compute_coords_safe
from .valence_guard import detach_pos_var_bonds_safe, sanitize_mol_safe

log = logging.getLogger(__name__)

DEFAULT_HIGHLIGHT_RGB = (0.28, 0.72, 0.90)


def render_markush_structure(
    data: Union[str, Dict[str, Any], Chem.Mol],
    mode: str = "standard_2d",
    size: Tuple[int, int] = (600, 600),
    highlight_atoms: Optional[List[int]] = None,
    highlight_bonds: Optional[List[int]] = None,
    highlight_rgb: Tuple[float, float, float] = DEFAULT_HIGHLIGHT_RGB,
    show_atom_indices: bool = False,
    is_gt: bool = False,
    bracket_detections: Optional[Sequence[Any]] = None,
    attach_detections: Optional[Sequence[Any]] = None,
    output_format: str = "pil",
    save_path: Optional[Union[str, Path]] = None,
) -> Union[str, Image.Image]:
    """Unified entry point for Markush molecular structure depiction.

    :param data: Input molecule (CXSMILES string, mol_pred dict with atoms/bonds, or Chem.Mol).
    :param mode: "standard_2d" (Textbook 2D layout without coordinates, GT vs Final)
                 or "real_coords" (Preserves predicted coordinates on clean white canvas).
    :param size: Output image dimensions (width, height).
    :param highlight_atoms: Optional list of atom indices to highlight.
    :param highlight_bonds: Optional list of bond indices to highlight.
    :param highlight_rgb: Highlight color (default pastel cyan-teal).
    :param show_atom_indices: Whether to annotate atom indices (#i, default False).
    :param is_gt: If True or if input is a GT CXSMILES, automatically prunes dummy virtual carbons.
    :param bracket_detections: Optional Bracket detections to overlay.
    :param attach_detections: Optional Attach detections to overlay.
    :param output_format: "pil" (returns PIL.Image) or "svg" (returns SVG string).
    :param save_path: Optional path to write output (.png or .svg).
    :return: PIL.Image or SVG string.
    """
    width, height = int(size[0]), int(size[1])

    mol: Optional[Chem.Mol] = None
    raw_cx = ""
    mol_dict: Optional[Dict[str, Any]] = None
    pos_vars: List[Dict[str, Any]] = []
    repeat_units: List[Dict[str, Any]] = []

    # 1. Resolve Molecule according to input type and mode
    if isinstance(data, dict):
        mol_dict = data
        raw_cx = str(data.get("cxsmiles") or data.get("smiles") or "")
        pos_vars = extract_position_variations(mol_dict, raw_cx)
        repeat_units = extract_repeating_units(mol_dict, raw_cx)

        if mode == "real_coords":
            mol = build_mol_with_coordinates(data, pos_vars=pos_vars, repeat_units=repeat_units)
        else:
            base_mol = _parse_cx_or_smiles(raw_cx) if raw_cx else build_mol_with_coordinates(data)
            mol = arrange_variable_positions_standard_2d(base_mol, pos_vars)

    elif isinstance(data, str):
        raw_cx = data.strip()
        # If this is GT or contains CXSMILES with variable position dummy carbons, clean it
        if is_gt or (",m:" in raw_cx or "|m:" in raw_cx):
            clean_mol, clean_pvs, clean_rus = clean_gt_cxsmiles_molecule(raw_cx)
            if clean_mol is not None:
                mol = clean_mol
                pos_vars = clean_pvs
                repeat_units = clean_rus
            else:
                mol = _parse_cx_or_smiles(raw_cx)
                pos_vars = extract_position_variations(None, raw_cx)
                repeat_units = extract_repeating_units(None, raw_cx)
        else:
            mol = _parse_cx_or_smiles(raw_cx)
            pos_vars = extract_position_variations(None, raw_cx)
            repeat_units = extract_repeating_units(None, raw_cx)

        if mode == "standard_2d":
            mol = arrange_variable_positions_standard_2d(mol, pos_vars)

    elif isinstance(data, Chem.Mol):
        mol = Chem.Mol(data)
        if mol.HasProp("_raw_cxsmiles"):
            raw_cx = mol.GetProp("_raw_cxsmiles")
        pos_vars = extract_position_variations(None, raw_cx)
        repeat_units = extract_repeating_units(None, raw_cx)
        if mode == "standard_2d" or mol.GetNumConformers() == 0:
            mol = arrange_variable_positions_standard_2d(mol, pos_vars)

    if mol is None:
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">'
            f'<rect width="{width}" height="{height}" fill="white"/>'
            f'<text x="{width/2}" y="{height/2}" text-anchor="middle" fill="#94a3b8" font-size="14px">Empty / Unparsable</text>'
            f'</svg>'
        )
        if output_format.lower() == "svg":
            return svg
        png_bytes = _safe_svg2png(bytestring=svg.encode("utf-8"), output_width=width, output_height=height)
        return Image.open(io.BytesIO(png_bytes)).convert("RGB")

    mol_copy = Chem.Mol(mol)

    # 2. Setup RDKit SVG Drawer
    drawer = rdMolDraw2D.MolDraw2DSVG(width, height)
    opts = drawer.drawOptions()
    opts.clearBackground = True
    opts.setBackgroundColour((1.0, 1.0, 1.0, 1.0))
    opts.bondLineWidth = 2.0
    opts.highlightRadius = 0.36

    # Adaptive padding based on atom count: small molecules get more padding so they aren't blown up huge
    n_heavy = mol_copy.GetNumAtoms()
    if n_heavy <= 8:
        opts.padding = 0.22
    elif n_heavy <= 16:
        opts.padding = 0.15
    elif n_heavy <= 28:
        opts.padding = 0.10
    else:
        opts.padding = 0.05

    opts.minFontSize = 11
    opts.maxFontSize = 22

    # 3. Handle Highlights
    hl_atoms = list(highlight_atoms) if highlight_atoms else []
    hl_bonds = list(highlight_bonds) if highlight_bonds else []
    atom_colors: Dict[int, Tuple[float, float, float]] = {a: highlight_rgb for a in hl_atoms}
    bond_colors: Dict[int, Tuple[float, float, float]] = {b: highlight_rgb for b in hl_bonds}

    # Per-fragment highlights for repeating units
    for ru in repeat_units:
        ru_rgb = tuple(ru.get("rgb") or (0.99, 0.85, 0.45))
        ru_set = {int(i) for i in (ru.get("atom_indices") or []) if 0 <= int(i) < mol_copy.GetNumAtoms()}
        for ai in ru_set:
            if ai not in atom_colors:
                hl_atoms.append(ai)
            atom_colors[ai] = ru_rgb
        for bond in mol_copy.GetBonds():
            if bond.GetBeginAtomIdx() in ru_set and bond.GetEndAtomIdx() in ru_set:
                bi = bond.GetIdx()
                if bi not in bond_colors:
                    hl_bonds.append(bi)
                bond_colors[bi] = ru_rgb

    try:
        if hl_atoms or hl_bonds:
            drawer.DrawMolecule(
                mol_copy,
                highlightAtoms=hl_atoms,
                highlightAtomColors=atom_colors,
                highlightBonds=hl_bonds,
                highlightBondColors=bond_colors,
            )
        else:
            drawer.DrawMolecule(mol_copy)
    except Exception as e:
        log.warning("Primary DrawMolecule encountered %s: %s, recomputing aesthetic coords with safe fallback", type(e).__name__, e)
        try:
            compute_coords_safe(mol_copy, clear_confs=True)
            drawer = rdMolDraw2D.MolDraw2DSVG(width, height)
            opts = drawer.drawOptions()
            opts.clearBackground = True
            opts.setBackgroundColour((1.0, 1.0, 1.0, 1.0))
            opts.bondLineWidth = 2.0
            opts.highlightRadius = 0.36
            if n_heavy <= 8:
                opts.padding = 0.22
            elif n_heavy <= 16:
                opts.padding = 0.15
            elif n_heavy <= 28:
                opts.padding = 0.10
            else:
                opts.padding = 0.05
            opts.minFontSize = 11
            opts.maxFontSize = 22
            if hl_atoms or hl_bonds:
                drawer.DrawMolecule(
                    mol_copy,
                    highlightAtoms=hl_atoms,
                    highlightAtomColors=atom_colors,
                    highlightBonds=hl_bonds,
                    highlightBondColors=bond_colors,
                )
            else:
                drawer.DrawMolecule(mol_copy)
        except Exception as e2:
            log.error("DrawMolecule safe fallback also encountered %s: %s", type(e2).__name__, e2)

    try:
        drawer.FinishDrawing()
        raw_svg = re.sub(r"<\?xml.*?\?>", "", drawer.GetDrawingText()).strip()
    except Exception as e_fin:
        log.error("drawer.FinishDrawing failed: %s", e_fin)
        raw_svg = f'<svg width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg"><rect width="100%" height="100%" fill="#fff"/></svg>'

    # 4. Inject SVG Markush Overlays (Purple Dashed Lines & Brackets, NO atom indices by default)
    final_svg = render_svg_markush_overlays(
        raw_svg,
        drawer=drawer,
        mol=mol_copy,
        pos_vars=pos_vars,
        repeat_units=repeat_units,
        show_atom_indices=show_atom_indices,
        bracket_detections=bracket_detections,
        attach_detections=attach_detections,
    )

    # 5. Save or Return Output
    if save_path:
        p = Path(save_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.suffix.lower() == ".svg":
            with open(p, "w", encoding="utf-8") as f:
                f.write(final_svg)
        else:
            png_bytes = _safe_svg2png(
                bytestring=final_svg.encode("utf-8"),
                output_width=width,
                output_height=height,
            )
            with open(p, "wb") as f:
                f.write(png_bytes)

    if output_format.lower() == "svg":
        return final_svg

    png_bytes = _safe_svg2png(
        bytestring=final_svg.encode("utf-8"),
        output_width=width,
        output_height=height,
    )
    return Image.open(io.BytesIO(png_bytes)).convert("RGB")


def get_substituent_highlights(core_smi: str, assembled_smi: str) -> Tuple[List[int], List[int]]:
    """Identify substituent atom and bond indices in an assembled derivative molecule.

    Compares the core scaffold with the assembled derivative, returning atom and bond
    indices of the added substituents for visual highlighting.
    """
    if not core_smi or not assembled_smi:
        return [], []
    try:
        deriv_mol = _parse_cx_or_smiles(assembled_smi) or Chem.MolFromSmiles(assembled_smi)
        if deriv_mol is None:
            return [], []
        core_mol = _parse_cx_or_smiles(core_smi)
        sub_atoms: List[int] = []
        if core_mol is not None:
            dummy_q = Chem.MolFromSmarts("[#0]")
            core_no_dummy = Chem.DeleteSubstructs(core_mol, dummy_q) if dummy_q else core_mol
            core_no_h = Chem.RemoveHs(core_no_dummy)
            match = deriv_mol.GetSubstructMatch(core_no_h)
            if match:
                matched_set = set(match)
                sub_atoms = [i for i in range(deriv_mol.GetNumAtoms()) if i not in matched_set]
        sub_bonds: List[int] = []
        if sub_atoms:
            sub_set = set(sub_atoms)
            for bond in deriv_mol.GetBonds():
                if bond.GetBeginAtomIdx() in sub_set or bond.GetEndAtomIdx() in sub_set:
                    sub_bonds.append(bond.GetIdx())
        return sub_atoms, sub_bonds
    except Exception as e:
        log.debug("get_substituent_highlights error: %s", e)
        return [], []

