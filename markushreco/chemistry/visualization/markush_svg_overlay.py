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

# Unified Purple palette for Frequency Variation / Repeating Units (Sg:n:)
REPEAT_UNIT_PALETTE: List[Tuple[Tuple[float, float, float], str]] = [
    ((0.78, 0.68, 0.94), "#7d5ba6"),  # Fragment 1: Paper Unified Purple
    ((0.74, 0.62, 0.90), "#6b4a94"),  # Fragment 2: Deep Purple
    ((0.82, 0.72, 0.96), "#8b5cf6"),  # Fragment 3: Soft Violet
    ((0.70, 0.58, 0.88), "#5b3e82"),  # Fragment 4: Muted Plum
]

# Unified Blue palette for Position Variation (m:)
POS_VAR_STROKE_HEX = "#2563eb"
POS_VAR_HALO_HEX = "#3b82f6"
POS_VAR_HIGHLIGHT_RGB: Tuple[float, float, float] = (0.56, 0.76, 0.98)


def resolve_full_target_ring_atoms(mol: Chem.Mol, cand_atoms: Sequence[int]) -> List[int]:
    """Resolve the minimal SSSR ring(s) covering candidate ring atoms so centroid is at true ring center.

    Avoids pulling in adjacent fused rings that merely share a 2-atom fusion bond when all
    candidates belong to a single ring (or a strict subset of rings in a fused polycycle).
    """
    n_atoms = mol.GetNumAtoms()
    valid_cands = [int(r) for r in (cand_atoms or []) if 0 <= int(r) < n_atoms]
    if not valid_cands:
        return []
    cand_set = set(valid_cands)
    try:
        Chem.FastFindRings(mol)
        sssr_rings = [list(ring) for ring in mol.GetRingInfo().AtomRings()]
        if not sssr_rings:
            return valid_cands

        # 1. If a single SSSR ring fully contains all candidate atoms, use the smallest such ring.
        containing = [r for r in sssr_rings if cand_set.issubset(r)]
        if containing:
            containing.sort(key=len)
            return containing[0]

        # 2. True multi-ring (fused) position variation: greedy minimal SSSR set cover over cand_set.
        uncovered = set(cand_set)
        matched_rings: List[int] = []
        used_ring_idxs: Set[int] = set()
        while uncovered:
            best_idx = -1
            best_key = (0, 0, 0)
            for idx, ring in enumerate(sssr_rings):
                if idx in used_ring_idxs:
                    continue
                r_set = set(ring)
                new_cov = len(uncovered & r_set)
                if new_cov == 0:
                    continue
                total_cov = len(cand_set & r_set)
                # Prefer maximum newly covered candidates, then max total overlap, then smallest ring
                key = (new_cov, total_cov, -len(ring))
                if key > best_key:
                    best_key = key
                    best_idx = idx
            if best_idx < 0:
                break
            used_ring_idxs.add(best_idx)
            ring = sssr_rings[best_idx]
            uncovered -= set(ring)
            for ai in ring:
                if ai not in matched_rings:
                    matched_rings.append(ai)

        if matched_rings:
            return matched_rings
    except Exception:
        pass
    return valid_cands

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

    # Case A: Single atom repeating unit — tightly hug the atom symbol / label text
    if len(a_idxs) == 1:
        cx, cy = xs[0], ys[0]
        atom = mol.GetAtomWithIdx(a_idxs[0])
        lbl = atom.GetProp("atomLabel").strip("[] ") if atom.HasProp("atomLabel") else atom.GetSymbol()
        if not lbl or lbl == "*":
            lbl = "C"
        # Estimate rendered text width/height proportionally to character count
        n_chars = max(1, len(lbl))
        half_w = 7.0 + n_chars * 4.2
        # RDKit anchors multi-char labels near the first char and extends rightward
        x_shift = (n_chars - 1) * 3.2
        x_left = cx - half_w + x_shift * 0.4
        x_right = cx + half_w + x_shift * 1.1
        y_top = cy - 13.0
        y_bot = cy + 13.0
        tick = 4.5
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
    subscript_font_size: int = 12,
    placed_subscripts: Optional[List[Tuple[float, float]]] = None,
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

    # Case 0a: >2 crossing bonds (branched junction missing pendant groups) -> brackets are
    # geometrically ill-defined and would visually enclose non-member substituents.
    # Omit brackets and place only the purple subscript near the fragment's clearest quadrant.
    if len(crossing_bonds) > 2:
        pts_in = [drawer.GetDrawCoords(i) for i in a_idxs]
        cx = sum(p.x for p in pts_in) / len(pts_in)
        cy = sum(p.y for p in pts_in) / len(pts_in)
        r_off = max(12.0, subscript_font_size * 0.78)
        cands = [
            (cx + r_off, cy + r_off),
            (cx + r_off, cy - r_off),
            (cx - r_off, cy + r_off),
            (cx - r_off, cy - r_off),
        ]
        bond_segs = []
        for b in mol.GetBonds():
            pu, pv = drawer.GetDrawCoords(b.GetBeginAtomIdx()), drawer.GetDrawCoords(b.GetEndAtomIdx())
            bond_segs.append((float(pu.x), float(pu.y), float(pv.x), float(pv.y)))

        atom_obs = []
        for ai in range(mol.GetNumAtoms()):
            if ai in a_set:
                continue
            pa = drawer.GetDrawCoords(ai)
            at = mol.GetAtomWithIdx(ai)
            rad = (subscript_font_size * 1.25) if (at.HasProp("atomLabel") or at.GetSymbol() != "C") else (subscript_font_size * 0.5)
            atom_obs.append((float(pa.x), float(pa.y), rad))

        def _pt_seg_d(px, py, x1, y1, x2, y2):
            vx, vy = x2 - x1, y2 - y1
            l2 = vx * vx + vy * vy
            if l2 < 1e-6:
                return math.hypot(px - x1, py - y1)
            t = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / l2))
            return math.hypot(px - (x1 + t * vx), py - (y1 + t * vy))

        def _score_c(c):
            d_b = min((_pt_seg_d(c[0], c[1], *seg) for seg in bond_segs), default=99.0)
            pen_a = sum(-8.0 * (rad - math.hypot(c[0] - ax, c[1] - ay)) for ax, ay, rad in atom_obs if math.hypot(c[0] - ax, c[1] - ay) < rad)
            pen_s = -20.0 if (placed_subscripts and min(math.hypot(c[0] - px, c[1] - py) for px, py in placed_subscripts) < subscript_font_size) else 0.0
            return d_b + pen_a + pen_s

        best_c = max(cands, key=_score_c)
        sub_x, sub_y = best_c
        if placed_subscripts is not None:
            placed_subscripts.append((sub_x, sub_y))
        return (
            f'<g class="markush-repeat-overlay">'
            f'<text x="{sub_x:.1f}" y="{sub_y:.1f}" text-anchor="middle" dominant-baseline="central" fill="none" stroke="#ffffff" stroke-width="4.0" stroke-linejoin="round" font-size="{subscript_font_size}px" font-weight="700" font-family="sans-serif">{subscript}</text>'
            f'<text x="{sub_x:.1f}" y="{sub_y:.1f}" text-anchor="middle" dominant-baseline="central" fill="{hex_color}" font-size="{subscript_font_size}px" font-weight="700" font-family="sans-serif">{subscript}</text>'
            f"</g>"
        )

    # Case 0b: No crossing bonds OR single terminal atom (<=1 crossing bond) -> clean horizontal left/right [ X ]_sub brackets
    if (not crossing_bonds) or (len(a_idxs) == 1 and len(crossing_bonds) <= 1):
        min_x, max_x, min_y, max_y, tick = compute_adaptive_bracket_geometry(mol, drawer, a_idxs)
        col = hex_color
        sub_x, sub_y = max_x + 4.0, max_y + 4.0
        if placed_subscripts is not None:
            while any(math.hypot(sub_x - px, sub_y - py) < max(15.0, subscript_font_size * 1.05) for px, py in placed_subscripts):
                sub_y += max(14.0, subscript_font_size * 1.0)
            placed_subscripts.append((sub_x, sub_y))
        return (
            f'<g class="markush-repeat-overlay">'
            f'<path d="M {min_x + tick:.1f} {min_y:.1f} L {min_x:.1f} {min_y:.1f} L {min_x:.1f} {max_y:.1f} L {min_x + tick:.1f} {max_y:.1f}" '
            f'fill="none" stroke="{col}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<path d="M {max_x - tick:.1f} {min_y:.1f} L {max_x:.1f} {min_y:.1f} L {max_x:.1f} {max_y:.1f} L {max_x - tick:.1f} {max_y:.1f}" '
            f'fill="none" stroke="{col}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<text x="{sub_x:.1f}" y="{sub_y:.1f}" fill="none" stroke="#ffffff" stroke-width="4.0" stroke-linejoin="round" font-size="{subscript_font_size}px" font-weight="700" font-family="sans-serif">{subscript}</text>'
            f'<text x="{sub_x:.1f}" y="{sub_y:.1f}" fill="{col}" font-size="{subscript_font_size}px" font-weight="700" font-family="sans-serif">{subscript}</text>'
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
            mx = p_in_x + 11.0 * ux
            my = p_in_y + 11.0 * uy
        else:
            # Place bracket slightly inward (0.36) toward internal atom so adjacent brackets on a shared bond never overlap back-to-back
            mx = p_in_x + 0.36 * dx
            my = p_in_y + 0.36 * dy

        h_span = min(30.0, max(20.0, (bond_len if not is_far_cap else 28.0) * 0.65))
        half_h = 0.5 * h_span
        s1x, s1y = mx + half_h * nx, my + half_h * ny
        s2x, s2y = mx - half_h * nx, my - half_h * ny

        tick_len = min(6.5, max(4.5, h_span * 0.18))
        t1x, t1y = s1x - tick_len * ux, s1y - tick_len * uy
        t2x, t2y = s2x - tick_len * ux, s2y - tick_len * uy

        path_d = f"M {t1x:.1f} {t1y:.1f} L {s1x:.1f} {s1y:.1f} L {s2x:.1f} {s2y:.1f} L {t2x:.1f} {t2y:.1f}"
        bracket_paths.append(path_d)
        # Two tight outer-tip candidate positions anchored directly to this bracket's corners s1 and s2
        out_off = max(6.0, subscript_font_size * 0.42)
        tip_off = max(5.0, subscript_font_size * 0.34)
        c1 = (s1x + out_off * ux + tip_off * nx, s1y + out_off * uy + tip_off * ny)
        c2 = (s2x + out_off * ux - tip_off * nx, s2y + out_off * uy - tip_off * ny)
        bracket_anchors.append({
            "mid": (mx, my),
            "candidates": [c1, c2],
            "max_x": max(s1x, s2x, t1x, t2x),
            "max_y": max(s1y, s2y, t1y, t2y),
        })

    # Select the best opposing pair of crossing bonds when >2 exist (prefer backbone heavy atoms & collinear ~180 deg opposing pair)
    selected_crossings = crossing_bonds
    if len(crossing_bonds) > 2:
        best_pair = crossing_bonds[:2]
        best_pair_score = -1e9
        for i in range(len(crossing_bonds)):
            in1, out1 = crossing_bonds[i]
            p_in1, p_out1 = drawer.GetDrawCoords(in1), drawer.GetDrawCoords(out1)
            v1x, v1y = p_out1.x - p_in1.x, p_out1.y - p_in1.y
            l1 = max(1e-4, math.hypot(v1x, v1y))
            u1x, u1y = v1x / l1, v1y / l1
            a1 = mol.GetAtomWithIdx(out1)
            bb1 = 1.0 if (a1.GetAtomicNum() > 0 and a1.GetDegree() >= 2) else (0.4 if a1.GetAtomicNum() > 0 else 0.0)
            for j in range(i + 1, len(crossing_bonds)):
                in2, out2 = crossing_bonds[j]
                p_in2, p_out2 = drawer.GetDrawCoords(in2), drawer.GetDrawCoords(out2)
                v2x, v2y = p_out2.x - p_in2.x, p_out2.y - p_in2.y
                l2 = max(1e-4, math.hypot(v2x, v2y))
                u2x, u2y = v2x / l2, v2y / l2
                a2 = mol.GetAtomWithIdx(out2)
                bb2 = 1.0 if (a2.GetAtomicNum() > 0 and a2.GetDegree() >= 2) else (0.4 if a2.GetAtomicNum() > 0 else 0.0)
                # Opposing vectors have dot product near -1; prefer horizontal left/right alignment too
                opp_score = -(u1x * u2x + u1y * u2y) * 3.0
                horiz_score = (abs(u1x) + abs(u2x)) * 1.2
                bb_score = (bb1 + bb2) * 2.5
                sc = opp_score + horiz_score + bb_score
                if sc > best_pair_score:
                    best_pair_score = sc
                    best_pair = [crossing_bonds[i], crossing_bonds[j]]
        selected_crossings = best_pair

    for inside_idx, outside_idx in selected_crossings[:2]:
        p_in = drawer.GetDrawCoords(inside_idx)
        p_out = drawer.GetDrawCoords(outside_idx)
        _make_bracket(p_in.x, p_in.y, p_out.x, p_out.y)

    # Case 1: Exactly 1 crossing bond (single open-end), always place closing bracket on opposite/far side
    if len(crossing_bonds) == 1:
        c_in_idx, c_out_idx = crossing_bonds[0]
        p_in = drawer.GetDrawCoords(c_in_idx)
        p_out = drawer.GetDrawCoords(c_out_idx)
        far_idx = max(a_idxs, key=lambda idx: math.hypot(drawer.GetDrawCoords(idx).x - p_in.x, drawer.GetDrawCoords(idx).y - p_in.y))
        if far_idx != c_in_idx:
            p_far = drawer.GetDrawCoords(far_idx)
            _make_bracket(p_far.x, p_far.y, 2.0 * p_far.x - p_in.x, 2.0 * p_far.y - p_in.y, is_far_cap=True)
        else:
            # Single terminal atom: mirror across p_in away from p_out so both bracket halves are drawn
            _make_bracket(p_in.x, p_in.y, 2.0 * p_in.x - p_out.x, 2.0 * p_in.y - p_out.y, is_far_cap=True)

    # Clearance-aware subscript placement: evaluate all real bracket-tip candidates against bonds, atoms, and prior subscripts
    def _pt_seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
        vx, vy = x2 - x1, y2 - y1
        l2 = vx * vx + vy * vy
        if l2 < 1e-6:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / l2))
        return math.hypot(px - (x1 + t * vx), py - (y1 + t * vy))

    bond_segs: List[Tuple[float, float, float, float]] = []
    for b in mol.GetBonds():
        pu = drawer.GetDrawCoords(b.GetBeginAtomIdx())
        pv = drawer.GetDrawCoords(b.GetEndAtomIdx())
        bond_segs.append((float(pu.x), float(pu.y), float(pv.x), float(pv.y)))

    atom_obstacles: List[Tuple[float, float, float]] = []
    for ai in range(mol.GetNumAtoms()):
        pa = drawer.GetDrawCoords(ai)
        atom = mol.GetAtomWithIdx(ai)
        has_text = atom.HasProp("atomLabel") or atom.GetSymbol() != "C"
        rad = (subscript_font_size * 1.15) if has_text else (subscript_font_size * 0.55)
        atom_obstacles.append((float(pa.x), float(pa.y), rad))

    all_cands: List[Tuple[float, float]] = []
    for ba in bracket_anchors:
        all_cands.extend(ba["candidates"])

    min_cx = min(c[0] for c in all_cands)
    max_cx = max(c[0] for c in all_cands)
    min_cy = min(c[1] for c in all_cands)
    max_cy = max(c[1] for c in all_cands)
    span_x = max(1.0, max_cx - min_cx)
    span_y = max(1.0, max_cy - min_cy)

    best_pt = all_cands[0]
    best_score = -1e9
    bond_safe = max(11.0, subscript_font_size * 0.70)
    sub_safe = max(18.0, subscript_font_size * 1.15)

    for cx, cy in all_cands:
        d_bond = min((_pt_seg_dist(cx, cy, x1, y1, x2, y2) for x1, y1, x2, y2 in bond_segs), default=99.0)
        pen_bond = -8.0 * max(0.0, bond_safe - d_bond)

        pen_atom = 0.0
        for ax, ay, rad in atom_obstacles:
            da = math.hypot(cx - ax, cy - ay)
            if da < rad:
                pen_atom -= 7.0 * (rad - da)

        pen_sub = 0.0
        if placed_subscripts:
            d_sub = min(math.hypot(cx - px, cy - py) for px, py in placed_subscripts)
            if d_sub < sub_safe:
                pen_sub = -15.0 * (sub_safe - d_sub)

        # Gentle bottom-right reading-order preference when clearance is comparable
        pref = 3.5 * ((cx - min_cx) / span_x) + 2.5 * ((cy - min_cy) / span_y)
        score = min(d_bond, 18.0) + pen_bond + pen_atom + pen_sub + pref
        if score > best_score:
            best_score = score
            best_pt = (cx, cy)

    sub_x, sub_y = best_pt
    if placed_subscripts is not None:
        placed_subscripts.append((sub_x, sub_y))

    svg_paths = [
        f'<path d="{p}" fill="none" stroke="{hex_color}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
        for p in bracket_paths
    ]
    svg_text = (
        f'<text x="{sub_x:.1f}" y="{sub_y:.1f}" text-anchor="middle" dominant-baseline="central" fill="none" stroke="#ffffff" stroke-width="4.0" stroke-linejoin="round" font-size="{subscript_font_size}px" font-weight="700" font-family="sans-serif">{subscript}</text>'
        f'<text x="{sub_x:.1f}" y="{sub_y:.1f}" text-anchor="middle" dominant-baseline="central" fill="{hex_color}" font-size="{subscript_font_size}px" font-weight="700" font-family="sans-serif">{subscript}</text>'
    )

    return f'<g class="markush-repeat-overlay">{"".join(svg_paths)}{svg_text}</g>'


def inject_single_atom_repeat_labels(
    mol: Chem.Mol,
    repeat_units: Optional[List[Dict[str, Any]]],
) -> set[int]:
    """Inject ``[label]<sub>sub</sub>`` into RDKit atomLabel for explicit non-carbon / labeled
    single-atom repeat units. Implicit skeleton carbons stay as clean vertices.

    Returns the set of atom indices whose brackets were embedded into atomLabel.
    """
    embedded: set[int] = set()
    if mol is None or not repeat_units:
        return embedded
    n_atoms = mol.GetNumAtoms()
    for ru in repeat_units:
        a_idxs = [int(i) for i in (ru.get("atom_indices") or []) if 0 <= int(i) < n_atoms]
        if len(a_idxs) != 1:
            continue
        ai = a_idxs[0]
        atom = mol.GetAtomWithIdx(ai)
        has_lbl = atom.HasProp("atomLabel")
        sym = atom.GetSymbol()
        # Only embed explicit labels (e.g. R2, R6, R15) or non-carbon heteroatoms (e.g. O, N);
        # keep implicit skeleton carbon vertices as points wrapped by [ ]_n brackets.
        if not has_lbl and sym in ("C", "*"):
            continue
        lbl = atom.GetProp("atomLabel").strip("[] ") if has_lbl else sym
        if not lbl or lbl == "*":
            continue
        sub = str(ru.get("subscript") or "n").strip()
        atom.SetProp("atomLabel", f"[{lbl}]<sub>{sub}</sub>")
        embedded.add(ai)
    return embedded


def _is_light_highlight_path(tag: str) -> bool:
    """Detect RDKit background bond-highlight halo paths (pastel fill or 0px stroke) so they are not recolored."""
    if re.search(r"stroke-width\s*:\s*0(?:\.0+)?px", tag, re.IGNORECASE):
        return True
    m_fill = re.search(r"fill\s*:\s*#([0-9a-fA-F]{6})", tag, re.IGNORECASE)
    if m_fill:
        hx = m_fill.group(1)
        r, g, b = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
        lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
        if lum > 0.65:
            return True
    return False


def _recolor_svg_element_class(svg: str, cls_token: str, color_hex: str, exact_class: bool = False) -> str:
    """Recolor RDKit SVG <path class='... cls_token ...'> foreground stroke/fill to color_hex."""
    if exact_class:
        cls_pat = rf"\bclass=['\"]{re.escape(cls_token)}['\"]"
    else:
        cls_pat = rf"\bclass=['\"][^'\"]*\b{re.escape(cls_token)}\b[^'\"]*['\"]"
    pattern = re.compile(rf"(<path\b[^>]*{cls_pat}[^>]*>)", re.IGNORECASE)

    def _repl(m: re.Match) -> str:
        tag = m.group(1)
        if not exact_class and _is_light_highlight_path(tag):
            return tag
        tag = re.sub(r"stroke:#[0-9a-fA-F]{3,6}", f"stroke:{color_hex}", tag)
        tag = re.sub(r"fill:#[0-9a-fA-F]{3,6}", f"fill:{color_hex}", tag)
        tag = re.sub(r"stroke=(['\"])(?!none)#[0-9a-fA-F]{3,6}\1", rf"stroke=\g<1>{color_hex}\g<1>", tag, flags=re.IGNORECASE)
        tag = re.sub(r"fill=(['\"])(?!none)#[0-9a-fA-F]{3,6}\1", rf"fill=\g<1>{color_hex}\g<1>", tag, flags=re.IGNORECASE)
        return tag

    return pattern.sub(_repl, svg)


def render_svg_markush_overlays(
    svg: str,
    drawer: Any,
    mol: Chem.Mol,
    pos_vars: Optional[List[Dict[str, Any]]] = None,
    repeat_units: Optional[List[Dict[str, Any]]] = None,
    show_atom_indices: bool = False,
    bracket_detections: Optional[Sequence[Any]] = None,
    attach_detections: Optional[Sequence[Any]] = None,
    show_atom_highlights: bool = True,
    subscript_font_size: int = 12,
    embedded_single_atom_rus: Optional[set[int]] = None,
    recolor_repeat_foreground: bool = True,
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

    # 1. Variable Position Bonds from Target Ring Centroid (#2563eb Unified Blue)
    for pv in pos_vars or []:
        anc = pv.get("anchor_idx")
        r_atoms = [int(r) for r in (pv.get("ring_atoms") or pv.get("candidate_atoms") or []) if 0 <= int(r) < n_atoms]
        if anc is None or not (0 <= int(anc) < n_atoms) or not r_atoms:
            continue
        try:
            anc_pt = drawer.GetDrawCoords(int(anc))
            full_ring = resolve_full_target_ring_atoms(mol, r_atoms)
            ring_pts = [drawer.GetDrawCoords(ri) for ri in (full_ring or r_atoms)]
            rcx = sum(p.x for p in ring_pts) / len(ring_pts)
            rcy = sum(p.y for p in ring_pts) / len(ring_pts)
            ax, ay = float(anc_pt.x), float(anc_pt.y)

            dx, dy = rcx - ax, rcy - ay
            d_total = math.hypot(dx, dy)
            ux, uy = (dx / d_total, dy / d_total) if d_total > 1e-4 else (1.0, 0.0)

            shorten = 4.0 if pv.get("is_bond_endpoint") else min(10.0, max(4.0, d_total * 0.15))
            sx, sy = ax + ux * shorten, ay + uy * shorten

            cands_key = tuple(sorted(r_atoms))
            m_count = ring_counts.get(cands_key, 1)
            if m_count == 1:
                ex, ey = rcx, rcy
            else:
                r_rad = sum(math.hypot(p.x - rcx, p.y - rcy) for p in ring_pts) / len(ring_pts)
                ex = rcx - ux * (0.32 * r_rad)
                ey = rcy - uy * (0.32 * r_rad)

            stroke_col = POS_VAR_STROKE_HEX
            halo_col = POS_VAR_HALO_HEX
            halo_parts: List[str] = []
            if show_atom_highlights:
                for ri in r_atoms:
                    rpt = drawer.GetDrawCoords(ri)
                    halo_parts.append(
                        f'<circle cx="{rpt.x:.1f}" cy="{rpt.y:.1f}" r="8.5" '
                        f'fill="{halo_col}" fill-opacity="0.22" stroke="{stroke_col}" stroke-opacity="0.75" stroke-width="1.4"/>'
                    )
                halo_parts.append(
                    f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="11.0" '
                    f'fill="{halo_col}" fill-opacity="0.12" stroke="{stroke_col}" stroke-width="1.2" stroke-dasharray="3,2.5"/>'
                )
                halo_parts.append(
                    f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
                    f'stroke="{halo_col}" stroke-opacity="0.20" stroke-width="6.5" stroke-linecap="round"/>'
                )

            overlay_parts.append(
                f'<g class="markush-pos-var-overlay">'
                + "".join(halo_parts) +
                f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="2.8" fill="{stroke_col}" opacity="0.95"/>'
                f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
                f'stroke="{stroke_col}" stroke-width="2.0" stroke-dasharray="4.5,3.0" stroke-linecap="round"/>'
                f"</g>"
            )
        except Exception as e_pv:
            log.debug("SVG pos_var overlay warning: %s", e_pv)

    # 2. Repeating Unit Brackets [...]_n & Foreground Purple Recoloring
    placed_subscripts: List[Tuple[float, float]] = []
    embedded_set = embedded_single_atom_rus or set()
    for ru in repeat_units or []:
        a_idxs = [int(i) for i in (ru.get("atom_indices") or []) if 0 <= int(i) < n_atoms]
        if not a_idxs:
            continue
        col = ru.get("hex_color") or "#7d5ba6"
        if recolor_repeat_foreground:
            a_set = set(a_idxs)
            for ai in a_idxs:
                svg = _recolor_svg_element_class(svg, f"atom-{ai}", col, exact_class=True)
                # Implicit carbon vertices have no text glyph in RDKit SVG; add a crisp purple vertex dot
                # so single-carbon repeat units and junction carbons are clearly colored purple.
                atom_obj = mol.GetAtomWithIdx(ai)
                if atom_obj.GetSymbol() == "C" and not atom_obj.HasProp("atomLabel"):
                    pt_c = drawer.GetDrawCoords(ai)
                    overlay_parts.append(
                        f'<circle cx="{pt_c.x:.1f}" cy="{pt_c.y:.1f}" r="3.2" fill="{col}"/>'
                    )
            for bond in mol.GetBonds():
                if bond.GetBeginAtomIdx() in a_set and bond.GetEndAtomIdx() in a_set:
                    svg = _recolor_svg_element_class(svg, f"bond-{bond.GetIdx()}", col, exact_class=False)
        # Single-atom repeat units embedded into atomLabel skip extra SVG bracket paths
        if len(a_idxs) == 1 and a_idxs[0] in embedded_set:
            continue
        try:
            sub = str(ru.get("subscript") or "n")
            overlay_svg = render_repeat_unit_brackets_overlay(
                mol, drawer, a_idxs, hex_color=col, subscript=sub,
                subscript_font_size=subscript_font_size,
                placed_subscripts=placed_subscripts,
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
