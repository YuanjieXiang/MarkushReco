import cv2
import numpy as np
from collections import deque
from typing import Dict, Any, List, Set, Tuple, Optional

from markushreco.core.utils.geometry import dist_segment_to_segment
from markushreco.chemistry.graph_utils import build_adjacency


def _build_adjacency(atoms: List[Dict], bonds: List[Dict]) -> Dict[int, Set[int]]:
    """Build molecular graph adjacency list"""
    return build_adjacency(len(atoms), bonds, as_set=True)


def _traverse_connected_subgraph(
    adj: Dict[int, Set[int]],
    start_nodes: Set[int],
    forbidden_nodes: Set[int],
) -> Set[int]:
    """Constrained BFS: traverse from start_nodes, stopping upon encountering forbidden_nodes."""
    visited: Set[int] = set()
    queue = deque()

    for node in start_nodes:
        if node not in forbidden_nodes:
            visited.add(node)
            queue.append(node)

    while queue:
        u = queue.popleft()
        for v in adj[u]:
            if v not in visited and v not in forbidden_nodes:
                visited.add(v)
                queue.append(v)
    return visited


def _get_bracket_midline(
    corners: np.ndarray, extend_ratio: float = 0.10
) -> Tuple[np.ndarray, np.ndarray]:
    """Extract midline of bracket OBB, extending endpoints slightly for robustness.

    Connect midpoints of long edges to form a detection midline traversing the bracket arc.
    Reliably intersects both standard bonds and terminal attachment (* / _AP) bonds.

    :param corners: (4, 2) Oriented bounding box corner coordinates
    :param extend_ratio: Extension ratio along midline endpoints (default 10%)
    :return: (pt1, pt2) Endpoints of central midline segment
    """
    # Four edges: 0->1, 1->2, 2->3, 3->0
    edges = [
        (corners[0], corners[1]),
        (corners[1], corners[2]),
        (corners[2], corners[3]),
        (corners[3], corners[0]),
    ]
    lengths = [float(np.linalg.norm(e[0] - e[1])) for e in edges]

    # Determine which edge pair corresponds to long edges
    if lengths[0] + lengths[2] >= lengths[1] + lengths[3]:
        # Long edges: (0->1) and (2->3)
        edge_a, edge_b = edges[0], edges[2]
    else:
        # Long edges: (1->2) and (3->0)
        edge_a, edge_b = edges[1], edges[3]

    # Connect midpoints of long edges to form central axis
    mid1 = (edge_a[0] + edge_b[1]) / 2.0
    mid2 = (edge_a[1] + edge_b[0]) / 2.0

    # Extend slightly along midline to avoid misses due to angle or pixel rounding
    vec = mid2 - mid1
    ext1 = mid1 - vec * (extend_ratio / 2.0)
    ext2 = mid2 + vec * (extend_ratio / 2.0)

    return np.asarray(ext1), np.asarray(ext2)


def extract_repeat_units(
    image: np.ndarray,
    prediction: dict,
    pairs_dict: Dict[str, Any],
    edge_thickness: int = 8,
    position_variations: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Repeat unit extraction: use bracket OBB outer long edges to detect crossing bonds.

    :param image: Original image (H, W, C)
    :param prediction: OCSR molecular prediction containing atoms and bonds
    :param pairs_dict: Bracket pairing information from bracket matching
    :param edge_thickness: Drawing thickness (pixels) for outer edge lines
    :param position_variations: Pre-extracted position variations to bridge graph topology
    :return: List of repeat_units
    """
    repeat_units: List[Dict[str, Any]] = []
    h, w = image.shape[:2]
    atoms = prediction.get('atoms', [])
    bonds = prediction.get('bonds', [])

    if not atoms or not bonds:
        return repeat_units

    adj = _build_adjacency(atoms, bonds)

    # ==========================================================
    # Bridge disconnected graph topology for position variations (floating Markush substituents)
    # ==========================================================
    if position_variations:
        for pv in position_variations:
            anchor = pv.get('anchor_idx')
            ring_atoms = pv.get('ring_atoms', [])
            if anchor is not None and ring_atoms:
                # Connect floating anchor with all parent ring atoms in graph
                for r_idx in ring_atoms:
                    if anchor < len(atoms) and r_idx < len(atoms):
                        adj[anchor].add(r_idx)
                        adj[r_idx].add(anchor)

    for pair_name, pair_info in pairs_dict.items():
        left_item = pair_info.get("left")
        right_item = pair_info.get("right")
        subscript_items: List[Dict] = pair_info.get("subscripts", [])

        if left_item is None or right_item is None:
            continue

        left_corners: np.ndarray = left_item["corners"]
        right_corners: np.ndarray = right_item["corners"]

        # Calculate midline (detection gate) of bracket glyph centers
        l_pt1, l_pt2 = _get_bracket_midline(left_corners)
        r_pt1, r_pt2 = _get_bracket_midline(right_corners)

        # Midline detection tolerance to capture closely adhering bonds
        eff_thickness = max(edge_thickness, 10)
        half_thick = eff_thickness / 2.0 + 0.5

        # Calculate pair center point
        pair_center = (
            (float(left_item["center"][0]) + float(right_item["center"][0])) / 2.0,
            (float(left_item["center"][1]) + float(right_item["center"][1])) / 2.0,
        )

        # Calculate merged rotated bounding box
        combined_pts = np.vstack((left_corners, right_corners)).astype(np.float32)
        rect = cv2.minAreaRect(combined_pts)
        rotated_box = np.int32(np.round(cv2.boxPoints(rect)))

        # Calculate subscript AABB
        subscript_box: Optional[List[int]] = None
        if subscript_items:
            all_sub_corners = np.vstack([s["corners"] for s in subscript_items])
            sx1 = int(all_sub_corners[:, 0].min())
            sy1 = int(all_sub_corners[:, 1].min())
            sx2 = int(all_sub_corners[:, 0].max())
            sy2 = int(all_sub_corners[:, 1].max())
            subscript_box = [sx1, sy1, sx2, sy2]

        # ==========================================================
        # Stage 1: Outer edge hit bond detection
        # ==========================================================
        left_hits: List[int] = []
        right_hits: List[int] = []

        for b_idx, bond in enumerate(bonds):
            if 'endpoint_atoms' not in bond:
                continue
            u, v = bond['endpoint_atoms']
            if u >= len(atoms) or v >= len(atoms):
                continue
            pt1 = (float(atoms[u]['x'] * w), float(atoms[u]['y'] * h))
            pt2 = (float(atoms[v]['x'] * w), float(atoms[v]['y'] * h))

            if dist_segment_to_segment(pt1, pt2, l_pt1, l_pt2) <= half_thick:
                left_hits.append(b_idx)
            if dist_segment_to_segment(pt1, pt2, r_pt1, r_pt2) <= half_thick:
                right_hits.append(b_idx)

        # ==========================================================
        # Stage 2: Crossing bond detection
        # ==========================================================
        explicit_set = set(left_hits + right_hits)
        crossing_bonds: List[int] = []
        for b_idx, bond in enumerate(bonds):
            if b_idx in explicit_set:
                continue
            if 'endpoint_atoms' not in bond:
                continue
            u, v = bond['endpoint_atoms']
            if u >= len(atoms) or v >= len(atoms):
                continue
            u_inside = cv2.pointPolygonTest(
                rotated_box, (atoms[u]['x'] * w, atoms[u]['y'] * h), False) >= 0
            v_inside = cv2.pointPolygonTest(
                rotated_box, (atoms[v]['x'] * w, atoms[v]['y'] * h), False) >= 0
            if u_inside != v_inside:
                crossing_bonds.append(b_idx)

        # ==========================================================
        # Stage 3: Decision tree
        # ==========================================================
        all_hits = list(explicit_set)
        total_hits = len(all_hits)

        start_nodes: Set[int] = set()
        forbidden_nodes: Set[int] = set()

        left_center = (float(left_item["center"][0]), float(left_item["center"][1]))
        right_center = (float(right_item["center"][0]), float(right_item["center"][1]))

        def _bond_midpoint(bi: int) -> Tuple[float, float]:
            u, v = bonds[bi]['endpoint_atoms']
            return ((atoms[u]['x'] + atoms[v]['x']) / 2.0 * w,
                    (atoms[u]['y'] + atoms[v]['y']) / 2.0 * h)

        def _dist(bi: int, ref: Tuple[float, float]) -> float:
            mx, my = _bond_midpoint(bi)
            return float(np.hypot(mx - ref[0], my - ref[1]))

        def _bond_to_boundary(bond_idx: int):
            u, v = bonds[bond_idx]['endpoint_atoms']
            u_in = cv2.pointPolygonTest(
                rotated_box, (atoms[u]['x'] * w, atoms[u]['y'] * h), False) >= 0
            v_in = cv2.pointPolygonTest(
                rotated_box, (atoms[v]['x'] * w, atoms[v]['y'] * h), False) >= 0
            if u_in and not v_in:
                start_nodes.add(u)
                forbidden_nodes.add(v)
            elif v_in and not u_in:
                start_nodes.add(v)
                forbidden_nodes.add(u)
            else:
                dist_u = np.hypot(atoms[u]['x'] * w - pair_center[0],
                                  atoms[u]['y'] * h - pair_center[1])
                dist_v = np.hypot(atoms[v]['x'] * w - pair_center[0],
                                  atoms[v]['y'] * h - pair_center[1])
                if dist_u < dist_v:
                    start_nodes.add(u)
                    forbidden_nodes.add(v)
                else:
                    start_nodes.add(v)
                    forbidden_nodes.add(u)

        # Constrain maximum crossing bond candidate distance using bracket height scale
        bracket_h = max(
            float(np.linalg.norm(l_pt1 - l_pt2)),
            float(np.linalg.norm(r_pt1 - r_pt2)),
            30.0,
        )
        max_crossing_dist = bracket_h * 1.5

        def _nearest_crossing_to(ref: Tuple[float, float]) -> int:
            best_idx = -1
            best_dist = max_crossing_dist
            for cb in crossing_bonds:
                d = _dist(cb, ref)
                if d < best_dist:
                    best_dist = d
                    best_idx = cb
            return best_idx

        if total_hits == 2 and len(left_hits) == 1 and len(right_hits) == 1:
            _bond_to_boundary(left_hits[0])
            _bond_to_boundary(right_hits[0])
        elif total_hits >= 2:
            if left_hits and right_hits:
                picked_left = min(left_hits, key=lambda bi: _dist(bi, left_center))
                picked_right = min(right_hits, key=lambda bi: _dist(bi, right_center))
                _bond_to_boundary(picked_left)
                _bond_to_boundary(picked_right)
            else:
                hits_pool = left_hits if left_hits else right_hits
                ref_center = left_center if left_hits else right_center
                sorted_hits = sorted(hits_pool, key=lambda bi: _dist(bi, ref_center))
                for bi in sorted_hits[:2]:
                    _bond_to_boundary(bi)
        elif total_hits == 1:
            the_hit = all_hits[0]
            hit_side = 'left' if the_hit in left_hits else 'right'
            opposite_center = right_center if hit_side == 'left' else left_center
            _bond_to_boundary(the_hit)

            if len(crossing_bonds) == 1:
                _bond_to_boundary(crossing_bonds[0])
            elif len(crossing_bonds) >= 2:
                nearest = _nearest_crossing_to(opposite_center)
                if nearest >= 0:
                    _bond_to_boundary(nearest)
        else:
            if len(crossing_bonds) == 0:
                for i, atom in enumerate(atoms):
                    px, py = atom['x'] * w, atom['y'] * h
                    if cv2.pointPolygonTest(rotated_box, (px, py), False) >= 0:
                        start_nodes.add(i)
            elif len(crossing_bonds) == 1:
                _bond_to_boundary(crossing_bonds[0])
            else:
                nearest_left = _nearest_crossing_to(left_center)
                nearest_right = _nearest_crossing_to(right_center)
                if nearest_left >= 0 and nearest_right >= 0 and nearest_left != nearest_right:
                    _bond_to_boundary(nearest_left)
                    _bond_to_boundary(nearest_right)
                else:
                    for cb in crossing_bonds[:2]:
                        _bond_to_boundary(cb)

        if not start_nodes:
            continue

        # ==========================================================
        # Graph traversal expansion
        # ==========================================================
        final_inside_atoms_idx = _traverse_connected_subgraph(adj, start_nodes, forbidden_nodes)

        # ==========================================================
        # Post-processing: classify internal bonds vs crossing bonds
        # ==========================================================
        crossing_bonds = []
        internal_bonds = []

        # Note: traverses original bonds array; virtual connections are not recognized as internal
        for b_idx, bond in enumerate(bonds):
            if 'endpoint_atoms' not in bond:
                continue
            u, v = bond['endpoint_atoms']
            u_in = u in final_inside_atoms_idx
            v_in = v in final_inside_atoms_idx

            if u_in and v_in:
                internal_bonds.append(b_idx)
            elif u_in != v_in:
                crossing_bonds.append({
                    'bond_idx': b_idx,
                    'inside_atom': u if u_in else v,
                    'outside_atom': v if u_in else u,
                    'bond_type': bond.get('bond_type', 'single'),
                })

        repeat_units.append({
            "pair_name": pair_name,
            "inside_atoms": list(final_inside_atoms_idx),
            "internal_bonds": internal_bonds,
            "crossing_bonds": crossing_bonds,
            "rotated_box": rotated_box.tolist(),
            "subscript_box": subscript_box,
        })

    return repeat_units