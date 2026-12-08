# -*- coding: utf-8 -*-
"""Molecular Topology and Chemical Bond/Atom Geometric Renderer Module.

Renders high-fidelity anti-aliased single/double/triple/aromatic/stereochemical bonds and charges.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import cv2
import numpy as np
from PIL import Image

from markushreco.core.utils.mol_visual_primitives import (
    BOND_COLORS_BGR,
    ELEMENT_COLORS_BGR,
    _BOND_COLORS_BGR,
    _ELEMENT_COLORS_BGR,
    _draw_aromatic_bond,
    _draw_atom_node,
    _draw_carbon_node,
    _draw_double_triple_bond,
    _draw_hashed_wedge,
    _draw_single_bond,
    _draw_solid_wedge,
    _to_bgr,
    get_element_color,
)


def visualize_mol_graph(
    image: Union[Image.Image, np.ndarray],
    prediction: Dict[str, Any],
    bond_color: Optional[Tuple[int, int, int]] = None,
    double_bond_dist: float = 3.2,
    bond_thickness: int = 2,
    on_white_canvas: bool = False,
    **kwargs: Any,
) -> np.ndarray:
    """Render atoms and bonds in chemical molecular graph (Mode 1: overlay on image).

    Aligns semantic palette and rendering algorithms with tools/pipeline_annotator
    and mol_renderer.js:
    - Single bond (1): Emerald (#10b981)
    - Double bond (2): Sky Blue (#0284c7)
    - Triple bond (3): Amber Orange (#ea580c)
    - Aromatic bond (4): Purple dashed (#7c3aed)
    - Solid wedge (5): Indigo solid cone (#4f46e5)
    - Hashed wedge (6): Rose hashed ladder (#e11d48)
    Independent of RDKit Kekulization, ensuring absolute fidelity for bonds and coordinates.
    """
    canvas_base = _to_bgr(image)
    orig_h, orig_w = canvas_base.shape[:2]
    target_dim = kwargs.get("target_dim")
    if target_dim and target_dim > 0 and max(orig_h, orig_w) != target_dim:
        scale = float(target_dim) / max(orig_h, orig_w)
        vis_w = max(1, int(round(orig_w * scale)))
        vis_h = max(1, int(round(orig_h * scale)))
        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LANCZOS4
        canvas_base = cv2.resize(canvas_base, (vis_w, vis_h), interpolation=interp)

    h, w = canvas_base.shape[:2]
    alpha = float(kwargs.get("alpha", 0.72))
    canvas = np.full((h, w, 3), 255, dtype=np.uint8) if on_white_canvas else canvas_base.copy()
    overlay = canvas if on_white_canvas else canvas_base.copy()

    if not isinstance(prediction, dict):
        return canvas

    atoms = prediction.get("atoms") or []
    bonds = prediction.get("bonds") or []
    if not atoms:
        return canvas

    # 1. Coordinate normalization and absolute mapping (aspect-ratio preserved)
    pts: List[Tuple[float, float]] = []
    for a in atoms:
        x, y = float(a.get("x", 0.0)), float(a.get("y", 0.0))
        if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 and (w > 2 and h > 2):
            px, py = x * w, y * h
        else:
            scale_x = w / float(orig_w) if orig_w > 0 else 1.0
            scale_y = h / float(orig_h) if orig_h > 0 else 1.0
            px, py = x * scale_x, y * scale_y
        pts.append((px, py))

    # 2. Precalculate atom bounding box radii and labels to prevent bonds overlapping text
    atom_radii: List[float] = []
    atom_labels: List[str] = []
    for a in atoms:
        sym = str(a.get("label") or a.get("atom_symbol", "C")).strip()
        is_carbon = (sym == "C" and not a.get("charge"))
        atom_labels.append(sym)
        if is_carbon:
            atom_radii.append(4.0)
        else:
            text_len = len(sym)
            atom_radii.append(max(10.0, 7.0 + text_len * 4.5))

    # 3. Geometric rendering of bonds (single, double, triple, aromatic, stereochemical)
    for b in bonds:
        if isinstance(b, (list, tuple)) and len(b) >= 2:
            u, v = b[0], b[1]
            raw_type = b[2] if len(b) > 2 else 1
        elif isinstance(b, dict):
            ep = b.get("endpoint_atoms")
            if ep and len(ep) >= 2:
                u, v = ep[0], ep[1]
            else:
                u = b.get("u", b.get("source", 0))
                v = b.get("v", b.get("target", 1))
            raw_type = b.get("bond_type", b.get("type", b.get("order", 1)))
        else:
            continue

        try:
            u_i, v_i = int(u), int(v)
        except (TypeError, ValueError):
            continue

        if u_i < 0 or v_i < 0 or u_i >= len(pts) or v_i >= len(pts) or u_i == v_i:
            continue

        p1, p2 = pts[u_i], pts[v_i]
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        length = math.hypot(dx, dy)
        if length < 1e-3:
            continue

        ux, uy = dx / length, dy / length
        nx, ny = -uy, ux  # Perpendicular normal vector

        # Calculate bond endpoint cutoff points prior to text capsule entry
        r_u = atom_radii[u_i]
        r_v = atom_radii[v_i]
        if length <= r_u + r_v:
            start_p = (p1[0] + ux * (length * 0.25), p1[1] + uy * (length * 0.25))
            end_p = (p2[0] - ux * (length * 0.25), p2[1] - uy * (length * 0.25))
        else:
            start_p = (p1[0] + ux * r_u, p1[1] + uy * r_u)
            end_p = (p2[0] - ux * r_v, p2[1] - uy * r_v)

        b_str = str(raw_type).lower()
        order = int(raw_type) if str(raw_type).isdigit() else 1

        sym_u = atom_labels[u_i] if u_i < len(atom_labels) else ""
        sym_v = atom_labels[v_i] if v_i < len(atom_labels) else ""
        if any(g in sym_u or g in sym_v for g in ("α", "β", "γ", "δ", "ε", "ζ", "η", "θ", "ι", "κ", "λ", "μ")):
            b_cat = 4
        elif "double" in b_str or order == 2:
            b_cat = 2
        elif "triple" in b_str or order == 3:
            b_cat = 3
        elif "aromatic" in b_str or order == 4:
            b_cat = 4
        elif ("wedge" in b_str and "hash" not in b_str and "dash" not in b_str) or order == 5:
            b_cat = 5
        elif "hash" in b_str or "dash" in b_str or order == 6:
            b_cat = 6
        else:
            b_cat = 1

        cur_bond_color = bond_color if bond_color is not None else BOND_COLORS_BGR.get(b_cat, BOND_COLORS_BGR[1])
        dist = double_bond_dist

        if b_cat == 1:
            _draw_single_bond(overlay, start_p, end_p, cur_bond_color, bond_thickness)
        elif b_cat in (2, 3):
            _draw_double_triple_bond(overlay, start_p, end_p, (nx, ny), dist, cur_bond_color, bond_thickness, order=b_cat)
        elif b_cat == 4:
            _draw_aromatic_bond(overlay, start_p, end_p, cur_bond_color, bond_thickness)
        elif b_cat == 5:
            apex_p = p1 if atom_labels[u_i] == "C" else start_p
            base_p = end_p if atom_labels[v_i] != "C" else p2
            _draw_solid_wedge(overlay, apex_p, base_p, (nx, ny), cur_bond_color)
        elif b_cat == 6:
            apex_p = p1 if atom_labels[u_i] == "C" else start_p
            base_p = end_p if atom_labels[v_i] != "C" else p2
            _draw_hashed_wedge(overlay, apex_p, base_p, (nx, ny), cur_bond_color, bond_thickness)

    # 3.5. Position variation candidate dashed lines
    pos_variations = prediction.get("position_variations") or []
    if pos_variations:
        pv_color = (235, 99, 37)  # Unified Blue (#2563eb in BGR)
        existing_bond_pairs = set()
        for b in bonds:
            if isinstance(b, (list, tuple)) and len(b) >= 2:
                existing_bond_pairs.add((min(int(b[0]), int(b[1])), max(int(b[0]), int(b[1]))))
            elif isinstance(b, dict):
                ep = b.get("endpoint_atoms") or (b.get("u", 0), b.get("v", 1))
                existing_bond_pairs.add((min(int(ep[0]), int(ep[1])), max(int(ep[0]), int(ep[1]))))
        for pv in pos_variations:
            anc_i = pv.get("anchor_idx")
            cands = pv.get("candidate_atoms") or pv.get("ring_atoms") or []
            if anc_i is None or anc_i < 0 or anc_i >= len(pts):
                continue
            p_anc = pts[anc_i]
            r_anc = atom_radii[anc_i] if anc_i < len(atom_radii) else 4.0
            for c_i in cands:
                if c_i < 0 or c_i >= len(pts) or c_i == anc_i:
                    continue
                pair_key = (min(anc_i, c_i), max(anc_i, c_i))
                if pair_key in existing_bond_pairs:
                    continue
                p_cand = pts[c_i]
                r_cand = atom_radii[c_i] if c_i < len(atom_radii) else 4.0
                dx = p_cand[0] - p_anc[0]
                dy = p_cand[1] - p_anc[1]
                tot_l = math.hypot(dx, dy)
                if tot_l <= r_anc + r_cand:
                    continue
                ux, uy = dx / tot_l, dy / tot_l
                sp = (p_anc[0] + ux * r_anc, p_anc[1] + uy * r_anc)
                ep = (p_cand[0] - ux * r_cand, p_cand[1] - uy * r_cand)
                _draw_aromatic_bond(overlay, sp, ep, pv_color, bond_thickness)

    # 4. Pre-render carbon vertex nodes onto overlay
    for i, a in enumerate(atoms):
        px, py = pts[i]
        sym = atom_labels[i]
        if sym == "C" and not a.get("charge"):
            c_node_color = BOND_COLORS_BGR[1] if bond_color is None else bond_color
            _draw_carbon_node(overlay, (px, py), c_node_color)

    # 5. Alpha blending between base image and molecular scaffold
    if not on_white_canvas and 0.0 < alpha < 1.0:
        canvas = cv2.addWeighted(overlay, alpha, canvas_base, 1.0 - alpha, 0)
    else:
        canvas = overlay

    # 6. Render heteroatoms, superatoms, and text labels
    for i, a in enumerate(atoms):
        px, py = pts[i]
        sym = atom_labels[i]
        is_carbon = (sym == "C" and not a.get("charge"))
        if is_carbon:
            continue
        _draw_atom_node(
            canvas,
            (px, py),
            sym,
            charge=a.get("charge", 0),
            on_white_canvas=on_white_canvas,
            alpha=alpha,
        )

    save_path = kwargs.get("save_path")
    if save_path:
        save_p = Path(save_path)
        save_p.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(save_p), canvas)

    return canvas


def render_image_overlay(
    image: Union[Image.Image, np.ndarray],
    data: Any,
    bond_color: Optional[Tuple[int, int, int]] = None,
    double_bond_dist: float = 3.2,
    bond_thickness: int = 2,
    on_white_canvas: bool = False,
    output_format: str = "bgr",
    save_path: Optional[Union[str, Path]] = None,
    **kwargs: Any,
) -> Union[np.ndarray, Image.Image, str]:
    """Unified pixel-coordinate overlay renderer (Core Renderer #2) with multi-format export."""
    if isinstance(data, dict):
        pred_dict = data
    elif hasattr(data, "raw_graph") and isinstance(data.raw_graph, dict):
        pred_dict = data.raw_graph
    elif hasattr(data, "to_pred"):
        pred_dict = data.to_pred()
    else:
        pred_dict = {}

    bgr = visualize_mol_graph(
        image=image,
        prediction=pred_dict,
        bond_color=bond_color,
        double_bond_dist=double_bond_dist,
        bond_thickness=bond_thickness,
        on_white_canvas=on_white_canvas,
        **kwargs,
    )
    from markushreco.chemistry.visualization.format_exporter import export_bgr_as
    return export_bgr_as(bgr, output_format=output_format, save_path=save_path)


__all__ = [
    "visualize_mol_graph",
    "render_image_overlay",
    "_to_bgr",
    "BOND_COLORS_BGR",
    "_BOND_COLORS_BGR",
    "ELEMENT_COLORS_BGR",
    "_ELEMENT_COLORS_BGR",
]
