"""
Geometry-only resolution of the atoms enclosed by a bracket pair.

A Markush repeat unit is the fragment between the two bracket strokes: cut the
molecular graph at both bracket planes, then keep the connected component seeded by
the atoms that lie between the strokes. Pendant side chains stay inside because they
never cross a bracket plane, while neighbouring units are cut away.

This module is used by :func:`resolve_brackets_to_repeat_units` and mirrors the
frontend implementation in
``tools/pipeline_annotator/frontend/js/modules/mol_bracket_region.js``.
"""

from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

Point = Tuple[float, float]

SEED_AXIAL_PAD = 2.0   # 括号线正好压在原子上时仍算带区内
SEED_PERP_PAD = 8.0    # 垂直容差只用于找种子，侧链靠连通性纳入
CUT_PERP_PAD = 8.0     # 交点必须落在括号跨度内才切断该键
BFS_AXIAL_PAD = 25.0   # 连通扩展的轴向安全边界
BAND_MARGIN_RATIO = 0.35  # 无键信息（旧行为）时沿垂直方向放宽的框选比例


def _centroid(pts: Sequence[Point]) -> Point:
    return (
        float(sum(p[0] for p in pts)) / len(pts),
        float(sum(p[1] for p in pts)) / len(pts),
    )


def _extent(pts: Sequence[Point], axis: int) -> Tuple[float, float]:
    values = [p[axis] for p in pts]
    return float(min(values)), float(max(values))


def pair_group_brackets(
    left_items: Sequence[Dict[str, Any]],
    right_items: Sequence[Dict[str, Any]],
    extract_pts,
) -> List[Dict[str, Any]]:
    """
    Pair the left/right brackets of ONE group by nearest neighbour.

    A group can legitimately (historically it happened by accident) hold more than one
    bracket pair; pairing them geometrically lets each pair be resolved on its own
    instead of always taking the first left/right of the group.
    """
    lefts: List[Dict[str, Any]] = []
    for item in left_items:
        pts = extract_pts(item.get("polygon"))
        if len(pts) < 3:
            continue
        cx, cy = _centroid(pts)
        lefts.append({"item": item, "pts": pts, "cx": cx, "cy": cy})

    rights: List[Dict[str, Any]] = []
    for item in right_items:
        pts = extract_pts(item.get("polygon"))
        if len(pts) < 3:
            continue
        cx, cy = _centroid(pts)
        rights.append({"item": item, "pts": pts, "cx": cx, "cy": cy})

    if not lefts or not rights:
        return []

    used: set = set()
    pairs: List[Dict[str, Any]] = []
    for left in lefts:
        lw = _extent(left["pts"], 0)[1] - _extent(left["pts"], 0)[0]
        lh = _extent(left["pts"], 1)[1] - _extent(left["pts"], 1)[0]
        best_idx: Optional[int] = None
        best_dist = float("inf")
        for idx, right in enumerate(rights):
            if idx in used:
                continue
            dx = abs(right["cx"] - left["cx"])
            dy = abs(right["cy"] - left["cy"])
            rw = _extent(right["pts"], 0)[1] - _extent(right["pts"], 0)[0]
            rh = _extent(right["pts"], 1)[1] - _extent(right["pts"], 1)[0]
            is_horiz = dx >= dy
            same_row = dy <= max(lh, rh, 40.0) * 0.75
            same_col = dx <= max(lw, rw, 40.0) * 0.75
            if (is_horiz and not same_row) or ((not is_horiz) and not same_col):
                continue
            dist = (dx * dx + dy * dy) ** 0.5
            if dist < best_dist:
                best_dist = dist
                best_idx = idx
        if best_idx is None:
            continue
        used.add(best_idx)
        pairs.append({
            "left": left["item"],
            "left_pts": left["pts"],
            "right": rights[best_idx]["item"],
            "right_pts": rights[best_idx]["pts"],
        })
    return pairs


def inside_atoms_for_pair(
    atom_coords: Sequence[Point],
    bonds: Optional[Iterable[Any]],
    left_pts: Sequence[Point],
    right_pts: Sequence[Point],
) -> List[int]:
    """
    Atoms of the repeat unit enclosed by one bracket pair.

    Returns an empty list when no bond information is available, so callers can fall
    back to :func:`band_inside_atoms`.
    """
    bond_pairs = normalize_bonds(bonds)
    if not atom_coords or not bond_pairs:
        return []

    l_cx, l_cy = _centroid(left_pts)
    r_cx, r_cy = _centroid(right_pts)
    is_horiz = abs(r_cx - l_cx) >= abs(r_cy - l_cy)

    if is_horiz:
        ax_min, ax_max = min(l_cx, r_cx), max(l_cx, r_cx)
        perp_lo, perp_hi = min(_extent(left_pts, 1)[0], _extent(right_pts, 1)[0]), \
            max(_extent(left_pts, 1)[1], _extent(right_pts, 1)[1])
    else:
        ax_min, ax_max = min(l_cy, r_cy), max(l_cy, r_cy)
        perp_lo, perp_hi = min(_extent(left_pts, 0)[0], _extent(right_pts, 0)[0]), \
            max(_extent(left_pts, 0)[1], _extent(right_pts, 0)[1])

    def axial(idx: int) -> float:
        return atom_coords[idx][0] if is_horiz else atom_coords[idx][1]

    def perp(idx: int) -> float:
        return atom_coords[idx][1] if is_horiz else atom_coords[idx][0]

    seeds = [
        i for i in range(len(atom_coords))
        if ax_min - SEED_AXIAL_PAD <= axial(i) <= ax_max + SEED_AXIAL_PAD
        and perp_lo - SEED_PERP_PAD <= perp(i) <= perp_hi + SEED_PERP_PAD
    ]
    if not seeds:
        return []

    cut_planes = (l_cx, r_cx) if is_horiz else (l_cy, r_cy)

    def is_cut(u: int, v: int) -> bool:
        au, av = axial(u), axial(v)
        for plane in cut_planes:
            if (au - plane) * (av - plane) >= 0:
                continue
            t = (plane - au) / (av - au)
            cross = perp(u) + t * (perp(v) - perp(u))
            if perp_lo - CUT_PERP_PAD <= cross <= perp_hi + CUT_PERP_PAD:
                return True
        return False

    adjacency: Dict[int, List[int]] = {}
    for u, v in bond_pairs:
        if u >= len(atom_coords) or v >= len(atom_coords):
            continue
        if is_cut(u, v):
            continue
        adjacency.setdefault(u, []).append(v)
        adjacency.setdefault(v, []).append(u)

    contained = set(seeds)
    stack = list(seeds)
    while stack:
        cur = stack.pop()
        for nb in adjacency.get(cur, ()):
            if nb in contained:
                continue
            if axial(nb) < ax_min - BFS_AXIAL_PAD or axial(nb) > ax_max + BFS_AXIAL_PAD:
                continue
            contained.add(nb)
            stack.append(nb)
    return sorted(contained)


def band_inside_atoms(
    atom_coords: Sequence[Point],
    left_pts: Sequence[Point],
    right_pts: Sequence[Point],
) -> List[int]:
    """Legacy box fallback (no bond graph): axial band between strokes plus 35% margin."""
    if not atom_coords:
        return []
    l_cx, l_cy = _centroid(left_pts)
    r_cx, r_cy = _centroid(right_pts)
    is_horiz = abs(r_cx - l_cx) >= abs(r_cy - l_cy)

    inside: List[int] = []
    if is_horiz:
        x_min, x_max = min(l_cx, r_cx), max(l_cx, r_cx)
        y_min = min(_extent(left_pts, 1)[0], _extent(right_pts, 1)[0])
        y_max = max(_extent(left_pts, 1)[1], _extent(right_pts, 1)[1])
        margin_y = max(y_max - y_min, 10.0) * BAND_MARGIN_RATIO
        for i, (ax, ay) in enumerate(atom_coords):
            if x_min <= ax <= x_max and (y_min - margin_y) <= ay <= (y_max + margin_y):
                inside.append(i)
    else:
        y_min, y_max = min(l_cy, r_cy), max(l_cy, r_cy)
        x_min = min(_extent(left_pts, 0)[0], _extent(right_pts, 0)[0])
        x_max = max(_extent(left_pts, 0)[1], _extent(right_pts, 0)[1])
        margin_x = max(x_max - x_min, 10.0) * BAND_MARGIN_RATIO
        for i, (ax, ay) in enumerate(atom_coords):
            if y_min <= ay <= y_max and (x_min - margin_x) <= ax <= (x_max + margin_x):
                inside.append(i)
    return inside


def normalize_bonds(bonds: Optional[Iterable[Any]]) -> List[Tuple[int, int]]:
    """Normalize any bond record shape to (u, v) integer pairs.

    Delegates to :func:`markushreco.chemistry.graph_utils.extract_bond_endpoints`, which
    understands (u, v) sequences and dicts keyed by endpoint_atoms / source-target / u-v /
    atom1-atom2 / begin-end, so every caller of the region resolver feeds the same graph.
    """
    from markushreco.chemistry.graph_utils import extract_bond_endpoints

    out: List[Tuple[int, int]] = []
    for bond in bonds or ():
        endpoints = extract_bond_endpoints(bond)
        if endpoints is not None:
            out.append(endpoints)
    return out
