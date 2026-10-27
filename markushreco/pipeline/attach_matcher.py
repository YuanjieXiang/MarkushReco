# -*- coding: utf-8 -*-
"""Geometric Adaptive Snapping for Attachment Points and Substituent Cleavage Bonds.

Unifies:
1. Mode A (Parallel/Overlapping, e.g. dashed bond): detection box parallel/collinear with terminal bond;
2. Mode B (Perpendicular/Cleavage, e.g. wavy line): detection box cleaves terminal bond perpendicularly;
3. Mode C (Local Terminal Carbon): restricts search radius to immediate single-bond neighborhood.
"""

from typing import Any, List, Optional, Sequence, Tuple
import cv2
import numpy as np

from markushreco.pipeline.schemas import AttachmentPointDict, MolPredDict


def match_attach_polygons_to_terminal_atoms(
    polygons: Sequence[Any],
    mol_pred: MolPredDict,
    image_shape: Tuple[int, int],
) -> List[AttachmentPointDict]:
    """Match terminal attachment atoms to attachment point/cleavage polygons; returns [{atom_idx, label}]."""
    if not polygons:
        return []

    atoms = mol_pred.get("atoms", [])
    bonds = mol_pred.get("bonds", [])
    if not atoms:
        return []

    h, w = image_shape[:2]

    # 1. Build atom adjacency list and baseline bond length
    adj = {i: [] for i in range(len(atoms))}
    bond_lens: List[float] = []
    bond_types: Dict[Tuple[int, int], str] = {}
    for b in bonds:
        ep = b.get("endpoint_atoms", (b.get("source"), b.get("target")))
        try:
            u, v = int(ep[0]), int(ep[1])
        except (TypeError, ValueError, IndexError):
            continue
        if 0 <= u < len(atoms) and 0 <= v < len(atoms) and u != v:
            adj[u].append(v)
            adj[v].append(u)
            btype = str(b.get("bond_type", "single")).lower()
            bond_types[(min(u, v), max(u, v))] = btype
            pu = (float(atoms[u].get("x", 0.0)) * w, float(atoms[u].get("y", 0.0)) * h)
            pv = (float(atoms[v].get("x", 0.0)) * w, float(atoms[v].get("y", 0.0)) * h)
            bond_lens.append(float(np.hypot(pu[0] - pv[0], pu[1] - pv[1])))

    med_bond_len = float(np.median(bond_lens)) if bond_lens else 45.0
    med_bond_len = max(20.0, min(120.0, med_bond_len))

    atom_xy = [
        (float(a.get("x", 0.0)) * w, float(a.get("y", 0.0)) * h)
        for a in atoms
    ]

    # Allowed terminal attachment atom symbols (C, *, D/H artifacts, protected N cleavage endpoints)
    # Strictly exclude heteroatoms (O, S, P, halogens) to prevent converting carbonyl/hydroxyl into attachments
    ALLOWED_CARBON_SYMBOLS = {"C", "*", "D", "H", "2H", "3H", "CH", "CH2", "CH3", "_AP"}
    ALLOWED_NITROGEN_SYMBOLS = {"N", "NH", "NH2"}
    ALLOWED_SYMBOLS = ALLOWED_CARBON_SYMBOLS | ALLOWED_NITROGEN_SYMBOLS

    used = set()
    results: List[AttachmentPointDict] = []

    for poly in polygons:
        if poly is None:
            continue
        if isinstance(poly, dict):
            poly = poly.get("polygon") or poly.get("corners") or []
        if len(poly) == 0:
            continue
        pts = np.array(poly, dtype=np.float32)
        if len(pts) < 2:
            continue

        cx, cy = float(np.mean(pts[:, 0])), float(np.mean(pts[:, 1]))

        # Compute polygon principal axis and dimensions
        diffs = pts - np.roll(pts, -1, axis=0)
        edge_lens = np.hypot(diffs[:, 0], diffs[:, 1])
        max_edge_idx = int(np.argmax(edge_lens))
        major_span = float(edge_lens[max_edge_idx])

        # Unit vector along principal axis
        v_major = diffs[max_edge_idx]
        norm_v = float(np.hypot(v_major[0], v_major[1]))
        u_major = v_major / norm_v if norm_v > 1e-4 else np.array([1.0, 0.0], dtype=np.float32)

        # Dynamic search radius with safe ceiling to prevent snapping distant groups
        max_allowed_dist = min(max(major_span * 0.9, med_bond_len * 1.5, 35.0), med_bond_len * 2.2, 120.0)

        best_idx = -1
        best_priority = (99, float("inf"))

        for idx, (ax, ay) in enumerate(atom_xy):
            if idx in used:
                continue

            a = atoms[idx]
            sym = str(a.get("atom_symbol", a.get("symbol", ""))).strip("[]").strip().upper()
            deg = len(adj[idx])
            dist_to_c = float(np.hypot(ax - cx, ay - cy))

            # Priority 0: Atoms already marked as * or attachment points reused directly within radius
            if (sym in ("*", "_AP") or a.get("attachment_point") is True) and dist_to_c <= max(major_span * 0.7, 35.0):
                priority = (0, dist_to_c)
                if priority < best_priority:
                    best_priority = priority
                    best_idx = idx
                continue

            # Only consider terminal atoms with degree 1
            if deg != 1:
                continue

            # Core Guard 1: Symbol filter, reject unauthorized heteroatoms (O, S, P, halogens) as attachments
            if sym not in ALLOWED_SYMBOLS:
                continue

            is_nitrogen = sym in ALLOWED_NITROGEN_SYMBOLS

            nbr_idx = adj[idx][0]
            # Core Guard 2: Must be single/floating bond; double bonds (=O, =S, =N) or triple bonds rejected
            bkey = (min(idx, nbr_idx), max(idx, nbr_idx))
            btype = bond_types.get(bkey, "single")
            if btype in ("double", "triple", "aromatic", "2", "3", 2, 3):
                continue

            nbr_a = atoms[nbr_idx]
            nbr_sym = str(nbr_a.get("atom_symbol", nbr_a.get("symbol", ""))).strip("[]").strip().upper()
            is_nn_cut = is_nitrogen and (nbr_sym in ALLOWED_NITROGEN_SYMBOLS)

            nx, ny = atom_xy[nbr_idx]
            v_bond = np.array([ax - nx, ay - ny], dtype=np.float32)
            norm_b = float(np.hypot(v_bond[0], v_bond[1]))
            u_bond = v_bond / norm_b if norm_b > 1e-4 else np.array([1.0, 0.0], dtype=np.float32)

            # Absolute dot product (|cos theta|): 1.0 is collinear/parallel, 0.0 is perpendicular
            alignment = float(abs(np.dot(u_major, u_bond)))

            # Distance from point to polygon (>= 0 indicates containment inside polygon)
            inside_dist = float(cv2.pointPolygonTest(pts, (ax, ay), True))

            # Special case: N-N cleavage artifact (OCSR hallucinating [N] at cleavage terminal)
            # Degree-1 nitrogen bonded to another nitrogen near cleavage box is reliable evidence
            if is_nn_cut:
                if (inside_dist >= -15.0) or (dist_to_c <= min(major_span * 0.7, med_bond_len * 1.5)):
                    priority = (2, dist_to_c)
                    if priority < best_priority:
                        best_priority = priority
                        best_idx = idx
                    continue

            # Mode A: Parallel/overlapping (e.g. dashed bond, angle <= 35 deg)
            if alignment >= 0.819:
                if dist_to_c <= max_allowed_dist or inside_dist >= -15.0:
                    priority = (1, dist_to_c)
                    if priority < best_priority:
                        best_priority = priority
                        best_idx = idx
                    continue

            # Mode B: Perpendicular cross-cutting (e.g. wavy cleavage line, angle >= 55 deg)
            if alignment <= 0.573:
                if (inside_dist >= -10.0) or (dist_to_c <= min(major_span * 0.5, med_bond_len * 1.1)):
                    priority = (2, dist_to_c)
                    if priority < best_priority:
                        best_priority = priority
                        best_idx = idx
                    continue

            # Mode C: Fallback to nearest terminal carbon (non-carbon/non-star atoms strictly disallowed)
            if sym in ("C", "*") and dist_to_c <= min(med_bond_len * 1.2, 45.0):
                priority = (3, dist_to_c)
                if priority < best_priority:
                    best_priority = priority
                    best_idx = idx

        if best_idx != -1:
            used.add(best_idx)
            results.append({"atom_idx": best_idx, "label": "_AP"})

    return results
