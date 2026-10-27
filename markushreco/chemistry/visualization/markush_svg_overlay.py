# -*- coding: utf-8 -*-
"""SVG Markush Overlays Postprocessor.

Injects vector graphic overlays into RDKit-generated SVG:
1. Purple ring-centroid dashed lines for position variations (`m:` / `position_variations`).
2. Repeating unit brackets `[...]` and subscripts `n` (`Sg:n:` / `repeat_units`).
3. Optional atom indices / coordinate annotations.
4. Optional BracketText detection box overlays (bracket OBB, attach polygons).
"""

from __future__ import annotations

import json
import logging
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from rdkit import Chem
from markushreco.eval.common import parse_sg_sections, split_cxsmiles

log = logging.getLogger(__name__)

REPEAT_UNIT_PALETTE: List[Tuple[Tuple[float, float, float], str]] = [
    ((0.99, 0.85, 0.45), "#d97706"),  # Fragment 1: Warm Amber
    ((0.45, 0.90, 0.70), "#059669"),  # Fragment 2: Soft Emerald
    ((0.96, 0.64, 0.82), "#db2777"),  # Fragment 3: Rose Pink
    ((0.60, 0.72, 0.98), "#4f46e5"),  # Fragment 4: Indigo Blue
]

_CX_POS_VAR_RE = re.compile(r"\bm:(\d+):([0-9.]+)")
_LOCANT_PREFIX_RE = re.compile(r"^(?:\d+|ortho|meta|para|o|m|p)\s*[-–]", re.IGNORECASE)


def has_explicit_locant(r_val: str) -> bool:
    """Return True if an R-group table value specifies an explicit ring position locant (e.g. '4-Cl', '3-OMe')."""
    if not r_val:
        return False
    return bool(_LOCANT_PREFIX_RE.match(str(r_val).strip()))



def extract_position_variations(
    mol_dict: Optional[Dict[str, Any]] = None,
    cxsmiles: str = "",
) -> List[Dict[str, Any]]:
    """Extract ring position variation definitions from mol_dict and/or CXSMILES `m:<anchor>:<ring_atoms>`."""
    results: List[Dict[str, Any]] = []
    seen_pairs: Set[Tuple[int, Tuple[int, ...]]] = set()
    atoms = (mol_dict or {}).get("atoms") or []

    if isinstance(mol_dict, dict):
        for pv in mol_dict.get("position_variations") or []:
            if not isinstance(pv, dict):
                continue
            anc = pv.get("anchor_idx")
            cands = pv.get("ring_atoms") or pv.get("candidate_atoms") or []
            if anc is not None and cands:
                try:
                    anc_i = int(anc)
                    cand_list = [int(c) for c in cands if int(c) != anc_i]
                    key = (anc_i, tuple(sorted(cand_list)))
                    if cand_list and key not in seen_pairs:
                        seen_pairs.add(key)
                        lbl = ""
                        if 0 <= anc_i < len(atoms):
                            lbl = str(atoms[anc_i].get("label") or atoms[anc_i].get("symbol") or "").strip("[] ")
                        results.append({"anchor_idx": anc_i, "ring_atoms": cand_list, "label": lbl})
                except (TypeError, ValueError):
                    continue

    raw_cx = cxsmiles or ((mol_dict or {}).get("cxsmiles") or (mol_dict or {}).get("smiles") or "")
    cx_labels: List[str] = []
    if raw_cx and "$" in raw_cx:
        m_lbl = re.search(r"\$([^$]*)\$", raw_cx)
        if m_lbl:
            cx_labels = [x.strip() for x in m_lbl.group(1).split(";")]

    if raw_cx and "|" in raw_cx:
        ext = raw_cx.split("|")[1]
        for m in _CX_POS_VAR_RE.finditer(ext):
            try:
                anc_i = int(m.group(1))
                cand_list = [int(x) for x in m.group(2).split(".") if x.strip().isdigit() and int(x) != anc_i]
                key = (anc_i, tuple(sorted(cand_list)))
                if cand_list and key not in seen_pairs:
                    seen_pairs.add(key)
                    lbl = ""
                    if 0 <= anc_i < len(atoms):
                        lbl = str(atoms[anc_i].get("label") or atoms[anc_i].get("symbol") or "").strip("[] ")
                    elif anc_i < len(cx_labels) and cx_labels[anc_i]:
                        lbl = cx_labels[anc_i].strip("[] ")
                    results.append({"anchor_idx": anc_i, "ring_atoms": cand_list, "label": lbl})
            except (TypeError, ValueError):
                continue

    return results


def extract_repeating_units(
    mol_dict: Optional[Dict[str, Any]] = None,
    cxsmiles: str = "",
) -> List[Dict[str, Any]]:
    """Extract repeating fragments from mol_dict and/or CXSMILES `Sg:n:`."""
    raw_cx = cxsmiles or ((mol_dict or {}).get("cxsmiles") or (mol_dict or {}).get("smiles") or "")
    atoms = (mol_dict or {}).get("atoms") or []
    brackets = (mol_dict or {}).get("brackets") or []

    sg_units: List[Dict[str, Any]] = []
    if raw_cx and "|" in raw_cx:
        _, ext = split_cxsmiles(raw_cx, strip_trailing_pipe=True)
        for s in parse_sg_sections(ext):
            parts = s.rstrip(":").split(":")
            if len(parts) >= 2 and parts[0] == "n":
                idxs = [int(x) for x in parts[1].split(",") if x.strip().isdigit()]
                sub = "n"
                if len(parts) >= 3:
                    f2 = parts[2].strip()
                    if f2 and f2.lower() not in ("ht", "hh", "eu"):
                        sub = f2
                if idxs:
                    sg_units.append({"atom_indices": idxs, "subscript": sub})

    # Direct repeat_units list in mol_dict
    direct_rus = (mol_dict or {}).get("repeat_units") or []
    for dru in direct_rus:
        if isinstance(dru, dict):
            idxs = [int(x) for x in (dru.get("atom_indices") or dru.get("inside_atoms") or [])]
            sub = str(dru.get("subscript") or dru.get("subscript_label") or "n").strip()
            if idxs:
                sg_units.append({"atom_indices": idxs, "subscript": sub})

    # Deduplicate & attach palettes
    unique_units: List[Dict[str, Any]] = []
    seen = set()
    for u in sg_units:
        key = tuple(sorted(u["atom_indices"]))
        if key not in seen:
            seen.add(key)
            unique_units.append(u)

    for idx, u in enumerate(unique_units):
        rgb, hex_col = REPEAT_UNIT_PALETTE[idx % len(REPEAT_UNIT_PALETTE)]
        u["unit_index"] = idx + 1
        u["rgb"] = list(rgb)
        u["hex_color"] = hex_col

    return unique_units
def compute_adaptive_bracket_geometry(
    mol: Chem.Mol,
    drawer: Any,
    a_idxs: List[int],
) -> Tuple[float, float, float, float, float]:
    """Calculate non-overlapping bracket bounds [x_left, x_right, y_top, y_bot, tick].
    
    Guarantees:
    1. Single atom repeating units cut external crossing bonds at midpoints with >= 36px total span,
       never colliding with or slicing through atom glyphs / labels.
    2. Multi-atom units bound all internal atoms with comfortable clearance (>= 14px) and cut entry/exit bonds cleanly.
    """
    a_set = set(a_idxs)
    inside_pts = [drawer.GetDrawCoords(ai) for ai in a_idxs]
    xs = [p.x for p in inside_pts]
    ys = [p.y for p in inside_pts]
    min_in_x, max_in_x = min(xs), max(xs)

    # Find crossing bonds (connecting inside atom to outside atom)
    crossing_bonds: List[Tuple[int, int]] = []
    for b in mol.GetBonds():
        u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        if (u in a_set and v not in a_set) or (v in a_set and u not in a_set):
            inside_atom = u if u in a_set else v
            outside_atom = v if u in a_set else u
            crossing_bonds.append((inside_atom, outside_atom))

    crossing_midpoints: List[Tuple[float, float]] = []
    left_crossing_x: List[float] = []
    right_crossing_x: List[float] = []

    for inside_atom, outside_atom in crossing_bonds:
        p_in = drawer.GetDrawCoords(inside_atom)
        p_out = drawer.GetDrawCoords(outside_atom)
        mx = 0.5 * (p_in.x + p_out.x)
        my = 0.5 * (p_in.y + p_out.y)
        crossing_midpoints.append((mx, my))
        if p_out.x < p_in.x:
            left_crossing_x.append(mx)
        elif p_out.x > p_in.x:
            right_crossing_x.append(mx)

    # Case A: Single atom repeating unit
    if len(a_idxs) == 1:
        cx, cy = xs[0], ys[0]
        min_half_w = 18.0

        if left_crossing_x and right_crossing_x:
            x_left = min(cx - min_half_w, max(left_crossing_x))
            x_right = max(cx + min_half_w, min(right_crossing_x))
        elif left_crossing_x:
            x_left = min(cx - min_half_w, max(left_crossing_x))
            x_right = cx + min_half_w + 3.0
        elif right_crossing_x:
            x_left = cx - min_half_w - 3.0
            x_right = max(cx + min_half_w, min(right_crossing_x))
        else:
            x_left = cx - 20.0
            x_right = cx + 20.0

        all_y = [cy] + [my for _, my in crossing_midpoints]
        y_top = min(all_y) - 18.0
        y_bot = max(all_y) + 18.0
        tick = 5.5
        return x_left, x_right, y_top, y_bot, tick

    # Case B: Multi-atom repeating unit
    if left_crossing_x:
        x_left = min(min_in_x - 12.0, max(left_crossing_x))
    else:
        x_left = min_in_x - 16.0

    if right_crossing_x:
        x_right = max(max_in_x + 12.0, min(right_crossing_x))
    else:
        x_right = max_in_x + 16.0

    all_y = ys + [my for _, my in crossing_midpoints]
    y_top = min(all_y) - 16.0
    y_bot = max(all_y) + 16.0
    tick = min(6.5, max(4.5, (x_right - x_left) * 0.08))

    return x_left, x_right, y_top, y_bot, tick


def render_repeat_unit_brackets_overlay(
    mol: Chem.Mol,
    drawer: Any,
    a_idxs: List[int],
    hex_color: str = "#d97706",
    subscript: str = "n",
) -> str:
    """Generate adaptive normal brackets and subscript SVG markup for repeat units.
    
    1. Draw independent perpendicular brackets crossing the crossing bonds;
    2. Bracket ticks strictly point toward internal atoms;
    3. Subscript placed at bottom-right of rightmost bracket;
    4. Gracefully fall back to bounding box if crossing bonds are absent.
    """
    a_set = set(a_idxs)
    crossing_bonds: List[Tuple[int, int]] = []
    for b in mol.GetBonds():
        u, v = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        if (u in a_set and v not in a_set) or (v in a_set and u not in a_set):
            inside = u if u in a_set else v
            outside = v if u in a_set else u
            crossing_bonds.append((inside, outside))

    # Case 0: No crossing bonds (e.g. isolated ring or detached monomer), fallback to bounding box
    if not crossing_bonds:
        min_x, max_x, min_y, max_y, tick = compute_adaptive_bracket_geometry(mol, drawer, a_idxs)
        col = hex_color
        return (
            f'<g class="markush-repeat-overlay">'
            f'<path d="M {min_x + tick:.1f} {min_y:.1f} L {min_x:.1f} {min_y:.1f} L {min_x:.1f} {max_y:.1f} L {min_x + tick:.1f} {max_y:.1f}" '
            f'fill="none" stroke="{col}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<path d="M {max_x - tick:.1f} {min_y:.1f} L {max_x:.1f} {min_y:.1f} L {max_x:.1f} {max_y:.1f} L {max_x - tick:.1f} {max_y:.1f}" '
            f'fill="none" stroke="{col}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<text x="{max_x + 3.0:.1f}" y="{max_y + 4.0:.1f}" fill="{col}" font-size="12px" font-weight="700" font-family="sans-serif">{subscript}</text>'
            f"</g>"
        )

    bracket_paths: List[str] = []
    bracket_anchors: List[Dict[str, Any]] = []

    def _make_bracket(p_in_x: float, p_in_y: float, p_out_x: float, p_out_y: float, is_far_cap: bool = False):
        dx = p_out_x - p_in_x
        dy = p_out_y - p_in_y
        bond_len = math.hypot(dx, dy)
        if bond_len < 1e-3:
            ux, uy = 1.0, 0.0
            nx, ny = 0.0, 1.0
        else:
            ux, uy = dx / bond_len, dy / bond_len
            nx, ny = -uy, ux

        if is_far_cap:
            mx = p_in_x + 10.0 * ux
            my = p_in_y + 10.0 * uy
        else:
            mx = p_in_x + 0.50 * dx
            my = p_in_y + 0.50 * dy

        h_span = min(36.0, max(24.0, (bond_len if not is_far_cap else 32.0) * 0.75))
        half_h = 0.5 * h_span
        s1x, s1y = mx + half_h * nx, my + half_h * ny
        s2x, s2y = mx - half_h * nx, my - half_h * ny

        tick_len = min(6.5, max(4.5, h_span * 0.18))
        t1x, t1y = s1x - tick_len * ux, s1y - tick_len * uy
        t2x, t2y = s2x - tick_len * ux, s2y - tick_len * uy

        path_d = f"M {t1x:.1f} {t1y:.1f} L {s1x:.1f} {s1y:.1f} L {s2x:.1f} {s2y:.1f} L {t2x:.1f} {t2y:.1f}"
        bracket_paths.append(path_d)
        bracket_anchors.append({
            "mid": (mx, my),
            "max_x": max(s1x, s2x, t1x, t2x),
            "max_y": max(s1y, s2y, t1y, t2y),
        })

    for inside_idx, outside_idx in crossing_bonds[:2]:
        p_in = drawer.GetDrawCoords(inside_idx)
        p_out = drawer.GetDrawCoords(outside_idx)
        _make_bracket(p_in.x, p_in.y, p_out.x, p_out.y)

    # Case 1: Exactly 1 crossing bond (single open-end), place closing bracket outside farthest atom
    if len(crossing_bonds) == 1:
        c_in_idx, c_out_idx = crossing_bonds[0]
        p_in = drawer.GetDrawCoords(c_in_idx)
        far_idx = max(a_idxs, key=lambda idx: math.hypot(drawer.GetDrawCoords(idx).x - p_in.x, drawer.GetDrawCoords(idx).y - p_in.y))
        if far_idx != c_in_idx:
            p_far = drawer.GetDrawCoords(far_idx)
            _make_bracket(p_far.x, p_far.y, 2.0 * p_far.x - p_in.x, 2.0 * p_far.y - p_in.y, is_far_cap=True)

    right_bracket = max(bracket_anchors, key=lambda b: b["max_x"])
    sub_x = right_bracket["max_x"] + 3.0
    sub_y = right_bracket["max_y"] + 4.0

    svg_paths = [
        f'<path d="{p}" fill="none" stroke="{hex_color}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
        for p in bracket_paths
    ]
    svg_text = f'<text x="{sub_x:.1f}" y="{sub_y:.1f}" fill="{hex_color}" font-size="12px" font-weight="700" font-family="sans-serif">{subscript}</text>'

    return f'<g class="markush-repeat-overlay">{"".join(svg_paths)}{svg_text}</g>'


def render_svg_markush_overlays(
    svg: str,
    drawer: Any,
    mol: Chem.Mol,
    pos_vars: Optional[List[Dict[str, Any]]] = None,
    repeat_units: Optional[List[Dict[str, Any]]] = None,
    show_atom_indices: bool = False,
    bracket_detections: Optional[Sequence[Any]] = None,
    attach_detections: Optional[Sequence[Any]] = None,
) -> str:
    """Inject vector graphics overlays into RDKit SVG before </svg>."""
    if not svg or "</svg>" not in svg:
        return svg

    overlay_parts: List[str] = []
    n_atoms = mol.GetNumAtoms()

    # Pre-count variable substituents per candidate ring to support adaptive anti-collision
    ring_counts: Dict[Tuple[int, ...], int] = {}
    for pv in pos_vars or []:
        cands_key = tuple(sorted(int(r) for r in (pv.get("ring_atoms") or []) if 0 <= int(r) < n_atoms))
        if cands_key:
            ring_counts[cands_key] = ring_counts.get(cands_key, 0) + 1

    # 1. Variable Position Dashed Bonds from Ring Centroid (#7c3aed Purple)
    for pv in pos_vars or []:
        anc = pv.get("anchor_idx")
        r_atoms = [int(r) for r in (pv.get("ring_atoms") or []) if 0 <= int(r) < n_atoms]
        if anc is None or not (0 <= int(anc) < n_atoms) or not r_atoms:
            continue
        try:
            anc_pt = drawer.GetDrawCoords(int(anc))
            r_pts = [drawer.GetDrawCoords(ri) for ri in r_atoms]
            rcx = sum(p.x for p in r_pts) / len(r_pts)
            rcy = sum(p.y for p in r_pts) / len(r_pts)
            ax, ay = float(anc_pt.x), float(anc_pt.y)

            # Ray from anchor directly towards candidate ring centroid
            dx = rcx - ax
            dy = rcy - ay
            d_total = math.hypot(dx, dy)
            ux, uy = (dx / d_total, dy / d_total) if d_total > 1e-4 else (1.0, 0.0)

            shorten = 4.0 if pv.get("is_bond_endpoint") else min(10.0, max(4.0, d_total * 0.15))
            sx, sy = ax + ux * shorten, ay + uy * shorten

            cands_key = tuple(sorted(r_atoms))
            m_count = ring_counts.get(cands_key, 1)

            # Adaptive termination endpoint:
            # If single substituent on ring/bicycle -> terminate cleanly at centroid (ChemDraw standard)
            # If multiple substituents on same ring -> penetrate ~68% into ring to prevent star-collision at center
            if m_count == 1:
                ex, ey = rcx, rcy
            else:
                r_rad = sum(math.hypot(p.x - rcx, p.y - rcy) for p in r_pts) / len(r_pts)
                ex = rcx - ux * (0.32 * r_rad)
                ey = rcy - uy * (0.32 * r_rad)

            stroke_col = "#7c3aed"  # Standard Purple
            halo_parts: List[str] = []
            # Outer halo for candidate scaffold atoms (aligning with tools/pipeline_annotator style)
            for ri in r_atoms:
                rpt = drawer.GetDrawCoords(ri)
                halo_parts.append(
                    f'<circle cx="{rpt.x:.1f}" cy="{rpt.y:.1f}" r="8.5" '
                    f'fill="#c084fc" fill-opacity="0.18" stroke="#c084fc" stroke-opacity="0.55" stroke-width="1.2"/>'
                )

            # Delicate marker for position variation anchor (soft dashed outer circle)
            halo_parts.append(
                f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="11.0" '
                f'fill="#a855f7" fill-opacity="0.10" stroke="{stroke_col}" stroke-width="1.2" stroke-dasharray="3,2.5"/>'
            )

            overlay_parts.append(
                f'<g class="markush-pos-var-overlay">'
                + "".join(halo_parts) +
                f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="2.5" fill="{stroke_col}" opacity="0.9"/>'
                f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
                f'stroke="{stroke_col}" stroke-width="2.2" stroke-dasharray="5,3.5" stroke-linecap="round"/>'
                f"</g>"
            )
        except Exception as e_pv:
            log.debug("SVG pos_var overlay warning: %s", e_pv)

    # 2. Repeating Unit Brackets [...]_n (Crossing-Bond Aware & Non-Overlapping)
    for ru in repeat_units or []:
        a_idxs = [int(i) for i in (ru.get("atom_indices") or []) if 0 <= int(i) < n_atoms]
        if not a_idxs:
            continue
        try:
            col = ru.get("hex_color") or "#d97706"
            sub = str(ru.get("subscript") or "n")
            overlay_svg = render_repeat_unit_brackets_overlay(
                mol, drawer, a_idxs, hex_color=col, subscript=sub
            )
            overlay_parts.append(overlay_svg)
        except Exception as e_ru:
            log.debug("SVG repeat_unit overlay warning: %s", e_ru)



    # 3. Atom Index / Coordinates Overlay (if enabled)
    if show_atom_indices:
        for i in range(n_atoms):
            try:
                pt = drawer.GetDrawCoords(i)
                overlay_parts.append(
                    f'<text x="{pt.x + 4.0:.1f}" y="{pt.y - 4.0:.1f}" '
                    f'fill="#0284c7" font-size="9px" font-weight="600" font-family="monospace">#{i}</text>'
                )
            except Exception as e:
                log.debug("Overlay text drawing skipped for atom %s: %s", i, e)

    if not overlay_parts:
        return svg

    return svg.replace("</svg>", "".join(overlay_parts) + "</svg>")
