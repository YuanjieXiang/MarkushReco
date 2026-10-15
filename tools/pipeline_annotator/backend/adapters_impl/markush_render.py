# -*- coding: utf-8 -*-
"""Markush Special Structure Depiction Helpers (Variable Position & Repeating Units).

Provides extraction and SVG overlay rendering for:
1. Ring position variations (`m:` in CXSMILES / `position_variations`) -> dashed bond from ring center.
2. Multiple repeating fragments (`Sg:n:` in CXSMILES / `brackets`) -> per-fragment color highlight + `[...]_n` brackets.
3. Undetermined attachment positions on Markush derivatives -> dashed bond from scaffold ring centroid to substituent.
"""

from __future__ import annotations

import json
import logging
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from rdkit import Chem

log = logging.getLogger(__name__)

# Distinct pastel palettes for multiple repeating fragments: (RGB tuple for RDKit, Hex for SVG brackets/labels)
REPEAT_UNIT_PALETTE: List[Tuple[Tuple[float, float, float], str]] = [
    ((0.99, 0.85, 0.45), "#d97706"),  # Fragment 1: Warm Amber
    ((0.45, 0.90, 0.70), "#059669"),  # Fragment 2: Soft Emerald
    ((0.96, 0.64, 0.82), "#db2777"),  # Fragment 3: Rose Pink
    ((0.60, 0.72, 0.98), "#4f46e5"),  # Fragment 4: Indigo Blue
]

_CX_POS_VAR_RE = re.compile(r"\bm:(\d+):([0-9.]+)")
_CX_SGROUP_RE = re.compile(r"\bSg:n:([0-9,]+):([^:]*):")
_LOCANT_PREFIX_RE = re.compile(r"^(?:\d+|ortho|meta|para|o|m|p)\s*[-–]", re.IGNORECASE)


def has_explicit_locant(r_val: str) -> bool:
    """Return True if an R-group table value specifies an explicit ring position locant (e.g. '4-Cl', '3-OMe')."""
    if not r_val:
        return False
    return bool(_LOCANT_PREFIX_RE.match(str(r_val).strip()))


def extract_position_variations(
    mol_dict: Optional[Dict[str, Any]],
    cxsmiles: str = "",
) -> List[Dict[str, Any]]:
    """Extract ring position variation definitions from mol_dict and/or CXSMILES `m:<anchor>:<ring_atoms>`."""
    results: List[Dict[str, Any]] = []
    seen_anchors = set()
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
                    if cand_list and anc_i not in seen_anchors:
                        seen_anchors.add(anc_i)
                        lbl = ""
                        if 0 <= anc_i < len(atoms):
                            lbl = str(atoms[anc_i].get("label") or atoms[anc_i].get("symbol") or "").strip("[] ")
                        results.append({"anchor_idx": anc_i, "ring_atoms": cand_list, "label": lbl})
                except (TypeError, ValueError):
                    continue

    raw_cx = cxsmiles or ((mol_dict or {}).get("cxsmiles") or (mol_dict or {}).get("smiles") or "")
    if raw_cx and "|" in raw_cx:
        ext = raw_cx.split("|")[1]
        for m in _CX_POS_VAR_RE.finditer(ext):
            try:
                anc_i = int(m.group(1))
                cand_list = [int(x) for x in m.group(2).split(".") if x.strip().isdigit() and int(x) != anc_i]
                if cand_list and anc_i not in seen_anchors:
                    seen_anchors.add(anc_i)
                    lbl = ""
                    if 0 <= anc_i < len(atoms):
                        lbl = str(atoms[anc_i].get("label") or atoms[anc_i].get("symbol") or "").strip("[] ")
                    results.append({"anchor_idx": anc_i, "ring_atoms": cand_list, "label": lbl})
            except (TypeError, ValueError):
                continue

    return results


def extract_repeating_units(
    mol_dict: Optional[Dict[str, Any]],
    cxsmiles: str = "",
) -> List[Dict[str, Any]]:
    """Extract repeating fragments (`Sg:n:` and `brackets`) with disambiguated subscripts and colors."""
    raw_cx = cxsmiles or ((mol_dict or {}).get("cxsmiles") or (mol_dict or {}).get("smiles") or "")
    atoms = (mol_dict or {}).get("atoms") or []
    brackets = (mol_dict or {}).get("brackets") or []

    sg_units: List[Dict[str, Any]] = []
    if raw_cx and "|" in raw_cx:
        ext = raw_cx.split("|")[1]
        for m in _CX_SGROUP_RE.finditer(ext):
            idxs = [int(x) for x in m.group(1).split(",") if x.strip().isdigit()]
            sub = m.group(2).strip() or "n"
            if idxs:
                sg_units.append({"atom_indices": idxs, "subscript": sub})

    # Parse bracket groups from mol_dict["brackets"] to get accurate OCR subscripts and enclosed atoms
    bracket_groups: List[Dict[str, Any]] = []
    if brackets:
        by_gid: Dict[Any, List[Dict[str, Any]]] = {}
        direct_groups: List[Dict[str, Any]] = []
        for b in brackets:
            if not isinstance(b, dict):
                continue
            if b.get("atom_indices"):
                direct_groups.append({
                    "atom_indices": [int(x) for x in b["atom_indices"]],
                    "subscript": str(b.get("subscript") or b.get("text") or "n").strip(),
                })
            elif "group_id" in b:
                by_gid.setdefault(b["group_id"], []).append(b)

        bracket_groups.extend(direct_groups)
        for gid, items in sorted(by_gid.items(), key=lambda kv: str(kv[0])):
            sub_txt = ""
            pts_all: List[List[float]] = []
            for it in items:
                if it.get("type") == "subscript" and (it.get("text") or it.get("subscript")):
                    sub_txt = str(it.get("text") or it.get("subscript")).strip()
                elif it.get("type") in ("left", "right") and it.get("polygon"):
                    for pt in it["polygon"]:
                        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                            pts_all.append([float(pt[0]), float(pt[1])])
            enclosed: List[int] = []
            if pts_all and atoms:
                xs = [p[0] for p in pts_all]
                ys = [p[1] for p in pts_all]
                bx1, bx2, by1, by2 = min(xs), max(xs), min(ys), max(ys)
                for a_idx, a in enumerate(atoms):
                    ax, ay = float(a.get("x", -999)), float(a.get("y", -999))
                    if bx1 - 4 <= ax <= bx2 + 4 and by1 - 4 <= ay <= by2 + 4:
                        enclosed.append(a_idx)
            if enclosed or sub_txt:
                bracket_groups.append({"atom_indices": enclosed, "subscript": sub_txt or "n"})

    # Reconcile sg_units and bracket_groups so each fragment gets its proper subscript
    merged_units: List[Dict[str, Any]] = []
    used_bg = set()
    for sg in sg_units:
        sg_set = set(sg["atom_indices"])
        best_j = None
        for j, bg in enumerate(bracket_groups):
            if j in used_bg:
                continue
            if bg["atom_indices"] and (sg_set & set(bg["atom_indices"])):
                best_j = j
                break
        if best_j is None and len(sg_units) == len(bracket_groups):
            cand_j = len(merged_units)
            if cand_j < len(bracket_groups) and cand_j not in used_bg:
                best_j = cand_j
        sub = sg["subscript"]
        if best_j is not None:
            used_bg.add(best_j)
            bg_sub = bracket_groups[best_j].get("subscript", "")
            if bg_sub:
                sub = bg_sub
        merged_units.append({"atom_indices": sg["atom_indices"], "subscript": sub or "n"})

    for j, bg in enumerate(bracket_groups):
        if j not in used_bg and bg.get("atom_indices"):
            merged_units.append({"atom_indices": bg["atom_indices"], "subscript": bg.get("subscript") or "n"})

    # Attach distinct colors and readable fragment descriptions
    total = len(merged_units)
    for idx, u in enumerate(merged_units):
        rgb, hex_col = REPEAT_UNIT_PALETTE[idx % len(REPEAT_UNIT_PALETTE)]
        u["unit_index"] = idx + 1
        u["rgb"] = list(rgb)
        u["hex_color"] = hex_col
        frag_syms = []
        for ai in u["atom_indices"]:
            if 0 <= ai < len(atoms):
                s = str(atoms[ai].get("label") or atoms[ai].get("symbol") or "C").strip("[] ")
                frag_syms.append(s)
        frag_str = "-".join(frag_syms) if frag_syms else f"Atom#{','.join(map(str, u['atom_indices']))}"
        u["fragment_str"] = frag_str
        prefix = f"Repeating Unit #{idx + 1}" if total > 1 else "Repeating Unit"
        u["summary"] = f"{prefix}: [{frag_str}]_{u['subscript']} (subscript {u['subscript']})"

    return merged_units


def render_svg_markush_overlays(
    svg: str,
    drawer: Any,
    mol_copy: Chem.Mol,
    pos_vars: List[Dict[str, Any]],
    repeat_units: List[Dict[str, Any]],
) -> str:
    """Inject SVG dashed ring-center variable bonds and repeating unit brackets/subscripts before </svg>."""
    if not svg or "</svg>" not in svg:
        return svg

    overlay_parts: List[str] = []
    n_atoms = mol_copy.GetNumAtoms()

    # 1. Variable Position Dashed Bonds from Ring Centroid
    for pv in pos_vars or []:
        anc = pv.get("anchor_idx")
        r_atoms = [int(r) for r in (pv.get("ring_atoms") or []) if 0 <= int(r) < n_atoms]
        if anc is None or not (0 <= int(anc) < n_atoms) or not r_atoms:
            continue
        try:
            anc_pt = drawer.GetDrawCoords(int(anc))
            r_pts = [drawer.GetDrawCoords(ri) for ri in r_atoms]
            cx = sum(p.x for p in r_pts) / len(r_pts)
            cy = sum(p.y for p in r_pts) / len(r_pts)
            ax, ay = float(anc_pt.x), float(anc_pt.y)
            dx, dy = ax - cx, ay - cy
            dist = math.hypot(dx, dy)
            if dist > 1e-2:
                # Shorten at anchor end only if it's a text/R-group label, less if it's a carbon vertex
                is_bond_end = bool(pv.get("is_bond_endpoint"))
                shorten = 3.0 if is_bond_end else min(11.0, dist * 0.28)
                ex = ax - (dx / dist) * shorten
                ey = ay - (dy / dist) * shorten
            else:
                ex, ey = ax, ay
            stroke_col = "#0284c7" if pv.get("is_bond_endpoint") else "#7c3aed"
            overlay_parts.append(
                f'<g class="markush-pos-var-overlay">'
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.2" fill="{stroke_col}" opacity="0.85"/>'
                f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
                f'stroke="{stroke_col}" stroke-width="2.1" stroke-dasharray="5,3.5" stroke-linecap="round"/>'
                f"</g>"
            )
        except Exception as e_pv:
            log.debug("SVG pos_var overlay warning: %s", e_pv)

    # 2. Repeating Unit Brackets [...]_n
    for ru in repeat_units or []:
        a_idxs = [int(i) for i in (ru.get("atom_indices") or []) if 0 <= int(i) < n_atoms]
        if not a_idxs:
            continue
        try:
            pts = [drawer.GetDrawCoords(ai) for ai in a_idxs]
            min_x = min(p.x for p in pts) - 11.0
            max_x = max(p.x for p in pts) + 11.0
            min_y = min(p.y for p in pts) - 12.0
            max_y = max(p.y for p in pts) + 12.0
            tick = 4.5
            col = ru.get("hex_color") or "#d97706"
            sub = str(ru.get("subscript") or "n")
            overlay_parts.append(
                f'<g class="markush-repeat-overlay">'
                f'<path d="M {min_x + tick:.1f} {min_y:.1f} L {min_x:.1f} {min_y:.1f} L {min_x:.1f} {max_y:.1f} L {min_x + tick:.1f} {max_y:.1f}" '
                f'fill="none" stroke="{col}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
                f'<path d="M {max_x - tick:.1f} {min_y:.1f} L {max_x:.1f} {min_y:.1f} L {max_x:.1f} {max_y:.1f} L {max_x - tick:.1f} {max_y:.1f}" '
                f'fill="none" stroke="{col}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
                f'<text x="{max_x + 3.0:.1f}" y="{max_y + 4.0:.1f}" fill="{col}" font-size="11.5px" font-weight="700" font-family="sans-serif">{sub}</text>'
                f"</g>"
            )
        except Exception as e_ru:
            log.debug("SVG repeat_unit overlay warning: %s", e_ru)

    if not overlay_parts:
        return svg
    return svg.replace("</svg>", "".join(overlay_parts) + "</svg>")


def __getattr__(name: str):
    if name in ("render_aligned_svg", "render_clean_svg", "calculate_mol_props", "get_substituent_highlights"):
        from . import compound_renderer
        return getattr(compound_renderer, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

