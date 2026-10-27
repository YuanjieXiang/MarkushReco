# -*- coding: utf-8 -*-
"""Molecular Visual Primitives and Low-Level Drawing Routines.

Encapsulates OpenCV-based geometric rendering primitives for bonds, stereochemistry,
charges, and atomic nodes, as well as shared color palettes and image format helpers.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple, Union

import cv2
import numpy as np
from PIL import Image

# Unified format conversion helper
def _to_bgr(image: Union[Image.Image, np.ndarray]) -> np.ndarray:
    """Convert PIL Image or grayscale array to 3-channel BGR numpy array."""
    if isinstance(image, Image.Image):
        return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
    arr = image.copy()
    return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR) if arr.ndim == 2 else arr


# Exact chemistry bond visual styles mirrored from tools/pipeline_annotator/frontend/js/chem_constants.js
BOND_COLORS_BGR: Dict[int, Tuple[int, int, int]] = {
    1: (129, 185, 16),   # Single (1): #10b981 (Emerald Green)
    2: (199, 132, 2),    # Double (2): #0284c7 (Sky Blue)
    3: (12, 88, 234),    # Triple (3): #ea580c (Orange)
    4: (237, 58, 124),   # Aromatic (4): #7c3aed (Purple)
    5: (229, 70, 79),    # Solid Wedge (5): #4f46e5 (Indigo)
    6: (72, 29, 225),    # Hash Wedge (6): #e11d48 (Rose Red)
}

# Exact chemistry element color palette mirrored from tools/pipeline_annotator/frontend/js/chem_constants.js
ELEMENT_COLORS_BGR: Dict[str, Tuple[int, int, int]] = {
    "C": (59, 41, 30),      # Carbon: #1e293b
    "N": (235, 99, 37),     # Nitrogen: #2563eb (Royal Blue)
    "O": (38, 38, 220),     # Oxygen: #dc2626 (Red)
    "S": (6, 119, 217),     # Sulfur: #d97706 (Amber)
    "P": (12, 88, 234),     # Phosphorus: #ea580c (Orange)
    "F": (74, 163, 22),     # Fluorine: #16a34a (Green)
    "Cl": (105, 150, 5),    # Chlorine: #059669 (Emerald)
    "Br": (136, 148, 13),   # Bromine: #0d9488 (Teal)
    "I": (199, 132, 2),     # Iodine: #0284c7 (Sky Blue)
    "H": (139, 116, 100),   # Hydrogen: #64748b (Slate)
    "B": (234, 51, 147),    # Boron: #9333ea (Purple)
    "Si": (13, 163, 101),   # Silicon: #65a30d (Lime)
    "*": (12, 88, 234),     # Attachment point (*): #ea580c
    "_AP": (12, 88, 234),   # Attachment point (_AP): #ea580c
    "R": (119, 39, 219),    # Substituent (R): #db2777 (Pink/Magenta)
    "R1": (119, 39, 219),
    "R2": (211, 38, 192),
    "R3": (234, 51, 147),
    "X": (237, 58, 124),    # Variable Heteroatom/Halogen (X): #7c3aed
}
_ELEMENT_COLORS_BGR = ELEMENT_COLORS_BGR
_BOND_COLORS_BGR = BOND_COLORS_BGR


def get_element_color(sym: str) -> Tuple[int, int, int]:
    """Resolve element / substituent text color from symbol."""
    clean_sym = sym.strip("[]")
    if clean_sym in ELEMENT_COLORS_BGR:
        return ELEMENT_COLORS_BGR[clean_sym]
    if clean_sym.startswith("R") or clean_sym.startswith("r"):
        return ELEMENT_COLORS_BGR.get("R", (119, 39, 219))
    if clean_sym in ("*", "_AP"):
        return ELEMENT_COLORS_BGR.get("*", (12, 88, 234))
    if clean_sym and clean_sym[0] in ELEMENT_COLORS_BGR:
        return ELEMENT_COLORS_BGR[clean_sym[0]]
    return ELEMENT_COLORS_BGR.get(clean_sym, (234, 51, 147))


def _draw_single_bond(
    overlay: np.ndarray,
    start_p: Tuple[float, float],
    end_p: Tuple[float, float],
    color: Tuple[int, int, int],
    thickness: int = 2,
) -> None:
    """Draw anti-aliased single bond line."""
    cv2.line(
        overlay,
        (int(round(start_p[0])), int(round(start_p[1]))),
        (int(round(end_p[0])), int(round(end_p[1]))),
        color,
        thickness,
        cv2.LINE_AA,
    )


def _draw_double_triple_bond(
    overlay: np.ndarray,
    start_p: Tuple[float, float],
    end_p: Tuple[float, float],
    normal: Tuple[float, float],
    dist: float,
    color: Tuple[int, int, int],
    thickness: int = 2,
    order: int = 2,
) -> None:
    """Draw double or triple bond parallel symmetric offset lines."""
    nx, ny = normal
    if order == 3:
        cv2.line(
            overlay,
            (int(round(start_p[0])), int(round(start_p[1]))),
            (int(round(end_p[0])), int(round(end_p[1]))),
            color,
            thickness,
            cv2.LINE_AA,
        )
        d = dist * 1.35
    else:
        d = dist

    p1_a = (start_p[0] + nx * d, start_p[1] + ny * d)
    p2_a = (end_p[0] + nx * d, end_p[1] + ny * d)
    p1_b = (start_p[0] - nx * d, start_p[1] - ny * d)
    p2_b = (end_p[0] - nx * d, end_p[1] - ny * d)
    cv2.line(overlay, (int(round(p1_a[0])), int(round(p1_a[1]))), (int(round(p2_a[0])), int(round(p2_a[1]))), color, thickness, cv2.LINE_AA)
    cv2.line(overlay, (int(round(p1_b[0])), int(round(p1_b[1]))), (int(round(p2_b[0])), int(round(p2_b[1]))), color, thickness, cv2.LINE_AA)


def _draw_aromatic_bond(
    overlay: np.ndarray,
    start_p: Tuple[float, float],
    end_p: Tuple[float, float],
    color: Tuple[int, int, int],
    thickness: int = 2,
    dash_len: float = 4.0,
    gap_len: float = 3.0,
) -> None:
    """Draw dashed line segments for aromatic bonds or variable-position candidate bonds."""
    tot_l = math.hypot(end_p[0] - start_p[0], end_p[1] - start_p[1])
    cur_l = 0.0
    while cur_l < tot_l:
        s_t = cur_l / max(tot_l, 1e-4)
        e_t = min(1.0, (cur_l + dash_len) / max(tot_l, 1e-4))
        sp = (start_p[0] + (end_p[0] - start_p[0]) * s_t, start_p[1] + (end_p[1] - start_p[1]) * s_t)
        ep = (start_p[0] + (end_p[0] - start_p[0]) * e_t, start_p[1] + (end_p[1] - start_p[1]) * e_t)
        cv2.line(
            overlay,
            (int(round(sp[0])), int(round(sp[1]))),
            (int(round(ep[0])), int(round(ep[1]))),
            color,
            thickness,
            cv2.LINE_AA,
        )
        cur_l += dash_len + gap_len


_draw_dashed_line = _draw_aromatic_bond


def _draw_solid_wedge(
    overlay: np.ndarray,
    apex_p: Tuple[float, float],
    base_p: Tuple[float, float],
    normal: Tuple[float, float],
    color: Tuple[int, int, int],
    wedge_w: float = 5.5,
) -> None:
    """Draw solid tapered cone wedge bond for chiral centers."""
    nx, ny = normal
    w_pts = np.array([
        [int(round(apex_p[0])), int(round(apex_p[1]))],
        [int(round(base_p[0] + nx * wedge_w)), int(round(base_p[1] + ny * wedge_w))],
        [int(round(base_p[0] - nx * wedge_w)), int(round(base_p[1] - ny * wedge_w))],
    ], dtype=np.int32)
    cv2.fillPoly(overlay, [w_pts], color, cv2.LINE_AA)


def _draw_hashed_wedge(
    overlay: np.ndarray,
    apex_p: Tuple[float, float],
    base_p: Tuple[float, float],
    normal: Tuple[float, float],
    color: Tuple[int, int, int],
    thickness: int = 2,
    steps: int = 7,
    max_w: float = 6.0,
) -> None:
    """Draw hashed expanding ladder wedge bond."""
    nx, ny = normal
    for s in range(1, steps + 1):
        t = s / steps
        cx = apex_p[0] + (base_p[0] - apex_p[0]) * t
        cy = apex_p[1] + (base_p[1] - apex_p[1]) * t
        cw = max_w * t
        cv2.line(
            overlay,
            (int(round(cx - nx * cw)), int(round(cy - ny * cw))),
            (int(round(cx + nx * cw)), int(round(cy + ny * cw))),
            color,
            thickness,
            cv2.LINE_AA,
        )


def _draw_carbon_node(
    overlay: np.ndarray,
    pt: Tuple[float, float],
    color: Tuple[int, int, int],
) -> None:
    """Draw carbon vertex node circle with white halo outline."""
    px, py = pt
    cv2.circle(overlay, (int(round(px)), int(round(py))), 3, color, -1, cv2.LINE_AA)
    cv2.circle(overlay, (int(round(px)), int(round(py))), 4, (255, 255, 255), 1, cv2.LINE_AA)


def _draw_atom_node(
    canvas: np.ndarray,
    pt: Tuple[float, float],
    sym: str,
    charge: int = 0,
    on_white_canvas: bool = False,
    alpha: float = 0.72,
) -> None:
    """Draw heteroatom/superatom text capsule, semi-transparent backing, and charge superscript."""
    px, py = pt
    h, w = canvas.shape[:2]
    txt_color = get_element_color(sym)

    font = cv2.FONT_HERSHEY_DUPLEX
    font_scale = 0.50
    font_th = 1
    (tw, th), _ = cv2.getTextSize(sym, font, font_scale, font_th)

    box_x1 = int(round(px - tw / 2.0 - 4))
    box_y1 = int(round(py - th / 2.0 - 4))
    box_x2 = int(round(px + tw / 2.0 + 4))
    box_y2 = int(round(py + th / 2.0 + 4))

    bx1, by1 = max(0, box_x1), max(0, box_y1)
    bx2, by2 = min(w, box_x2), min(h, box_y2)
    if not on_white_canvas and 0.0 < alpha < 1.0:
        if bx2 > bx1 and by2 > by1:
            sub = canvas[by1:by2, bx1:bx2]
            white_fill = np.full_like(sub, 255)
            canvas[by1:by2, bx1:bx2] = cv2.addWeighted(white_fill, 0.85, sub, 0.15, 0)
            cv2.rectangle(canvas, (bx1, by1), (bx2, by2), txt_color, 1, cv2.LINE_AA)
    else:
        cv2.rectangle(canvas, (box_x1, box_y1), (box_x2, box_y2), (255, 255, 255), -1, cv2.LINE_AA)
        cv2.rectangle(canvas, (box_x1, box_y1), (box_x2, box_y2), txt_color, 1, cv2.LINE_AA)

    text_x = int(round(px - tw / 2.0))
    text_y = int(round(py + th / 2.0))
    cv2.putText(canvas, sym, (text_x, text_y), font, font_scale, txt_color, font_th, cv2.LINE_AA)

    if charge:
        chg_sign = "+" if charge > 0 else "-"
        chg_str = f"{abs(charge)}{chg_sign}" if abs(charge) > 1 else chg_sign
        chg_x = box_x2 + 1
        chg_y = box_y1 + 4
        chg_color = (0, 0, 220) if charge < 0 else (220, 0, 0)
        cv2.putText(canvas, chg_str, (chg_x, chg_y), cv2.FONT_HERSHEY_SIMPLEX, 0.38, chg_color, 1, cv2.LINE_AA)


__all__ = [
    "_to_bgr",
    "BOND_COLORS_BGR",
    "_BOND_COLORS_BGR",
    "ELEMENT_COLORS_BGR",
    "_ELEMENT_COLORS_BGR",
    "get_element_color",
    "_draw_single_bond",
    "_draw_double_triple_bond",
    "_draw_aromatic_bond",
    "_draw_dashed_line",
    "_draw_solid_wedge",
    "_draw_hashed_wedge",
    "_draw_carbon_node",
    "_draw_atom_node",
]
