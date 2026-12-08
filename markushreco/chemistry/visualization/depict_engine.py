# -*- coding: utf-8 -*-
"""Unified 2D Markush Vector Renderer (Core Renderer #1).

Accepts any molecular input (or ``VisualMolIR``), normalizes it through
``normalize_to_visual_ir``, renders a B&W RDKit vector SVG with unified 3-color
semantic highlights (Green substituents, Blue position variations, Purple repeating
units), injects vector Markush overlays, and delegates output encoding to
``export_svg_as`` (``svg``, ``pil``, ``png``, ``bgr``).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from PIL import Image
from rdkit import Chem
from rdkit.Chem import rdDepictor
from rdkit.Chem.Draw import rdMolDraw2D

rdDepictor.SetPreferCoordGen(True)

from markushreco.chemistry.depict import _parse_cx_or_smiles
from .format_exporter import export_svg_as, svg_to_png_bytes as _safe_svg2png
from .markush_svg_overlay import (
    POS_VAR_HIGHLIGHT_RGB,
    REPEAT_UNIT_PALETTE,
    render_svg_markush_overlays,
)
from .standard_2d_depict import compute_coords_safe
from .visual_ir import VisualMolIR, normalize_to_visual_ir

log = logging.getLogger(__name__)

# Substituent variation & derivative substituent highlight (Soft Green/Teal)
DEFAULT_HIGHLIGHT_RGB = (0.40, 0.86, 0.75)
_VAR_RGROUP_RE = re.compile(r"^(?:R\d*|[XYZ]\d*|Ar|Het|Hal)$", re.IGNORECASE)


def _create_svg_drawer(width: int, height: int, n_heavy: int) -> rdMolDraw2D.MolDraw2DSVG:
    """Create a B&W-palette RDKit SVG drawer with adaptive padding."""
    drawer = rdMolDraw2D.MolDraw2DSVG(width, height)
    opts = drawer.drawOptions()
    opts.useBWAtomPalette()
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
    return drawer


def _build_semantic_highlights(
    mol: Chem.Mol,
    pos_vars: List[Dict[str, Any]],
    repeat_units: List[Dict[str, Any]],
    highlight_atoms: Optional[List[int]],
    highlight_bonds: Optional[List[int]],
    highlight_rgb: Tuple[float, float, float],
) -> Tuple[List[int], List[int], Dict[int, Tuple[float, float, float]], Dict[int, Tuple[float, float, float]]]:
    """Assemble semantic highlight atom/bond maps (Green: Subst, Blue: PosVar, Purple: Repeat)."""
    n_heavy = mol.GetNumAtoms()
    n_bonds = mol.GetNumBonds()
    hl_atoms = list(dict.fromkeys(a for a in (highlight_atoms or []) if 0 <= a < n_heavy))
    hl_bonds = list(dict.fromkeys(b for b in (highlight_bonds or []) if 0 <= b < n_bonds))
    atom_colors: Dict[int, Tuple[float, float, float]] = {a: highlight_rgb for a in hl_atoms}
    bond_colors: Dict[int, Tuple[float, float, float]] = {b: highlight_rgb for b in hl_bonds}

    def _mark_atom(idx: int, col: Tuple[float, float, float]) -> None:
        if 0 <= idx < n_heavy:
            if idx not in atom_colors:
                hl_atoms.append(idx)
            atom_colors[idx] = col

    pv_anchor_set = set()
    for pv in pos_vars:
        anc = pv.get("anchor_idx")
        if anc is not None:
            pv_anchor_set.add(int(anc))
            _mark_atom(int(anc), POS_VAR_HIGHLIGHT_RGB)
        for ri in (pv.get("ring_atoms") or pv.get("candidate_atoms") or []):
            _mark_atom(int(ri), POS_VAR_HIGHLIGHT_RGB)

    ru_atom_set = set()
    default_ru_rgb = REPEAT_UNIT_PALETTE[0][0]
    for ru in repeat_units:
        ru_rgb = tuple(ru.get("rgb") or default_ru_rgb)
        ru_set = {int(i) for i in (ru.get("atom_indices") or []) if 0 <= int(i) < n_heavy}
        ru_atom_set |= ru_set
        for ai in ru_set:
            _mark_atom(ai, ru_rgb)
        for bond in mol.GetBonds():
            if bond.GetBeginAtomIdx() in ru_set and bond.GetEndAtomIdx() in ru_set:
                bi = bond.GetIdx()
                if bi not in bond_colors:
                    hl_bonds.append(bi)
                bond_colors[bi] = ru_rgb

    for ai in range(n_heavy):
        if ai in pv_anchor_set or ai in ru_atom_set or ai in atom_colors:
            continue
        atom = mol.GetAtomWithIdx(ai)
        lbl = atom.GetProp("atomLabel").strip("[] ") if atom.HasProp("atomLabel") else ""
        if lbl and _VAR_RGROUP_RE.match(lbl):
            _mark_atom(ai, DEFAULT_HIGHLIGHT_RGB)

    return hl_atoms, hl_bonds, atom_colors, bond_colors


def _draw_svg_core(
    ir: VisualMolIR,
    width: int,
    height: int,
    highlight_atoms: Optional[List[int]] = None,
    highlight_bonds: Optional[List[int]] = None,
    highlight_rgb: Tuple[float, float, float] = DEFAULT_HIGHLIGHT_RGB,
    show_atom_indices: bool = False,
    bracket_detections: Optional[Sequence[Any]] = None,
    attach_detections: Optional[Sequence[Any]] = None,
    show_atom_highlights: bool = True,
    subscript_font_size: int = 12,
) -> str:
    """Render a normalized ``VisualMolIR`` into an SVG string."""
    if ir.mol is None:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
            f'<rect width="{width}" height="{height}" fill="white"/>'
            f'<text x="{width / 2}" y="{height / 2}" text-anchor="middle" fill="#94a3b8" font-size="14px">Empty / Unparsable</text>'
            f"</svg>"
        )

    mol_copy = Chem.Mol(ir.mol)
    n_heavy = mol_copy.GetNumAtoms()
    mapped_hl_atoms = (
        list(dict.fromkeys(ir.atom_index_map[a] for a in highlight_atoms if a in ir.atom_index_map))
        if (highlight_atoms and ir.atom_index_map is not None)
        else highlight_atoms
    )
    mapped_hl_bonds = (
        list(dict.fromkeys(ir.bond_index_map[b] for b in highlight_bonds if b in ir.bond_index_map))
        if (highlight_bonds and ir.bond_index_map is not None)
        else highlight_bonds
    )
    if show_atom_highlights:
        hl_atoms, hl_bonds, atom_colors, bond_colors = _build_semantic_highlights(
            mol_copy, ir.pos_vars, ir.repeat_units, mapped_hl_atoms, mapped_hl_bonds, highlight_rgb
        )
    else:
        hl_atoms, hl_bonds, atom_colors, bond_colors = [], [], {}, {}

    drawer = _create_svg_drawer(width, height, n_heavy)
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
        log.warning("Primary DrawMolecule encountered %s: %s, recomputing aesthetic coords", type(e).__name__, e)
        try:
            compute_coords_safe(mol_copy, clear_confs=True)
            drawer = _create_svg_drawer(width, height, n_heavy)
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
        raw_svg = (
            f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg">'
            f'<rect width="100%" height="100%" fill="#fff"/></svg>'
        )

    return render_svg_markush_overlays(
        raw_svg,
        drawer=drawer,
        mol=mol_copy,
        pos_vars=ir.pos_vars,
        repeat_units=ir.repeat_units,
        show_atom_indices=show_atom_indices,
        bracket_detections=bracket_detections,
        attach_detections=attach_detections,
        show_atom_highlights=show_atom_highlights,
        subscript_font_size=subscript_font_size,
    )


def render_2d_structure(
    data: Union[VisualMolIR, str, Dict[str, Any], Chem.Mol, Any],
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
    pos_vars: Optional[List[Dict[str, Any]]] = None,
    repeat_units: Optional[List[Dict[str, Any]]] = None,
) -> Any:
    """Unified 2D Markush structure renderer backed by ``VisualMolIR`` and ``export_svg_as``."""
    width, height = int(size[0]), int(size[1])
    ir = normalize_to_visual_ir(
        data,
        mode=mode,
        is_gt=is_gt,
        pos_vars=pos_vars,
        repeat_units=repeat_units,
    )
    svg = _draw_svg_core(
        ir,
        width=width,
        height=height,
        highlight_atoms=highlight_atoms,
        highlight_bonds=highlight_bonds,
        highlight_rgb=highlight_rgb,
        show_atom_indices=show_atom_indices,
        bracket_detections=bracket_detections,
        attach_detections=attach_detections,
    )
    return export_svg_as(svg, output_format=output_format, size=(width, height), save_path=save_path)


# Backward-compatible alias preserved for existing callers
render_markush_structure = render_2d_structure


def get_substituent_highlights(core_smi: str, assembled_smi: str) -> Tuple[List[int], List[int]]:
    """Identify substituent atom and bond indices in an assembled derivative molecule."""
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


__all__ = [
    "DEFAULT_HIGHLIGHT_RGB",
    "render_2d_structure",
    "render_markush_structure",
    "get_substituent_highlights",
]
