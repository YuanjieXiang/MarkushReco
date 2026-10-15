import cv2
import numpy as np
from collections import deque
from typing import Dict, Any, List, Set, Tuple, Optional


def _build_adjacency(atoms: List[Dict], bonds: List[Dict]) -> Dict[int, Set[int]]:
    """构建分子图的邻接表"""
    adj = {i: set() for i in range(len(atoms))}
    for b in bonds:
        if 'endpoint_atoms' in b:
            u, v = b['endpoint_atoms']
            if u < len(atoms) and v < len(atoms):
                adj[u].add(v)
                adj[v].add(u)
    return adj


def _traverse_connected_subgraph(
    adj: Dict[int, Set[int]],
    start_nodes: Set[int],
    forbidden_nodes: Set[int],
) -> Set[int]:
    """受限 BFS：从 start_nodes 出发，遇到 forbidden_nodes 即停止。"""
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


def _get_bracket_outer_edge(
    corners: np.ndarray, is_left: bool
) -> Tuple[np.ndarray, np.ndarray]:
    """提取括号 OBB 的外侧长边。

    左括号 '(' 的外侧边为 OBB 的左边（远离重复单元内容的一侧），
    右括号 ')' 的外侧边为 OBB 的右边。穿越括号的键必然从外侧进入 → 内侧
    穿出，因此用外侧长边作为检测门即可捕获穿越键，且覆盖括号全高，
    不会像中线那样因键偏离几何中心几像素就漏检。

    :param corners: (4, 2) 定向边界框四角点
    :param is_left: True 表示左括号，False 表示右括号
    :return: (pt1, pt2) 外侧长边的两个端点
    """
    # 四条边: 0→1, 1→2, 2→3, 3→0
    edges = [
        (corners[0], corners[1]),
        (corners[1], corners[2]),
        (corners[2], corners[3]),
        (corners[3], corners[0]),
    ]
    lengths = [float(np.linalg.norm(e[0] - e[1])) for e in edges]

    # 确定哪组对边是长边
    if lengths[0] + lengths[2] >= lengths[1] + lengths[3]:
        # 长边: (0→1) 和 (2→3)
        edge_a, edge_b = edges[0], edges[2]
    else:
        # 长边: (1→2) 和 (3→0)
        edge_a, edge_b = edges[1], edges[3]

    # 按 x 坐标中点区分左/右边
    mid_a_x = (edge_a[0][0] + edge_a[1][0]) / 2.0
    mid_b_x = (edge_b[0][0] + edge_b[1][0]) / 2.0

    if is_left:
        # 左括号：取 x 较小的长边（左边线）
        pt1, pt2 = edge_a if mid_a_x <= mid_b_x else edge_b
    else:
        # 右括号：取 x 较大的长边（右边线）
        pt1, pt2 = edge_a if mid_a_x >= mid_b_x else edge_b

    return np.asarray(pt1), np.asarray(pt2)


def _build_edge_line_mask(
    h: int, w: int, pt1: np.ndarray, pt2: np.ndarray, thickness: int = 8
) -> np.ndarray:
    """在 (h,w) 画布上绘制括号外侧长边的线段掩膜，用于检测穿越键。"""
    mask = np.zeros((h, w), dtype=np.uint8)
    p1 = (int(round(pt1[0])), int(round(pt1[1])))
    p2 = (int(round(pt2[0])), int(round(pt2[1])))
    cv2.line(mask, p1, p2, 255, thickness=thickness)
    return mask


def extract_repeat_units(
    image: np.ndarray,
    prediction: dict,
    pairs_dict: Dict[str, Any],
    edge_thickness: int = 8,
    position_variations: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    重复单元提取：用括号 OBB 外侧长边替代完整边界框命中穿越键。

    :param image: 原始图像 (H, W, C)
    :param prediction: OCSR 分子预测结果，含 atoms 和 bonds
    :param pairs_dict: erase_bracket 返回的配对信息
    :param edge_thickness: 外侧边线绘制线宽（像素）
    :param position_variations: 提前提取的位置异变结果，用于桥接断开的图拓扑
    :return: repeat_units 列表
    """
    repeat_units: List[Dict[str, Any]] = []
    h, w = image.shape[:2]
    atoms = prediction.get('atoms', [])
    bonds = prediction.get('bonds', [])

    if not atoms or not bonds:
        return repeat_units

    adj = _build_adjacency(atoms, bonds)

    # ==========================================================
    # 修复 Bug：为位置异变（悬浮的马库什取代基）建立虚拟拓扑连接
    # ==========================================================
    if position_variations:
        for pv in position_variations:
            anchor = pv.get('anchor_idx')
            ring_atoms = pv.get('ring_atoms', [])
            if anchor is not None and ring_atoms:
                # 将悬浮锚点与它的母环的所有原子在图中打通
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

        # 计算左右括号的外侧长边（检测门）
        l_pt1, l_pt2 = _get_bracket_outer_edge(left_corners, is_left=True)
        r_pt1, r_pt2 = _get_bracket_outer_edge(right_corners, is_left=False)

        # 绘制外侧边掩膜
        L_mask = _build_edge_line_mask(h, w, l_pt1, l_pt2, thickness=edge_thickness)
        R_mask = _build_edge_line_mask(h, w, r_pt1, r_pt2, thickness=edge_thickness)

        # 计算配对中心点
        pair_center = (
            (float(left_item["center"][0]) + float(right_item["center"][0])) / 2.0,
            (float(left_item["center"][1]) + float(right_item["center"][1])) / 2.0,
        )

        # 计算合并旋转框
        combined_pts = np.vstack((left_corners, right_corners)).astype(np.float32)
        rect = cv2.minAreaRect(combined_pts)
        rotated_box = np.int32(np.round(cv2.boxPoints(rect)))

        # 计算下标的 AABB
        subscript_box: Optional[List[int]] = None
        if subscript_items:
            all_sub_corners = np.vstack([s["corners"] for s in subscript_items])
            sx1 = int(all_sub_corners[:, 0].min())
            sy1 = int(all_sub_corners[:, 1].min())
            sx2 = int(all_sub_corners[:, 0].max())
            sy2 = int(all_sub_corners[:, 1].max())
            subscript_box = [sx1, sy1, sx2, sy2]

        # ==========================================================
        # 第一阶段：外侧边命中键检测
        # ==========================================================
        left_hits: List[int] = []
        right_hits: List[int] = []

        for b_idx, bond in enumerate(bonds):
            if 'endpoint_atoms' not in bond:
                continue
            u, v = bond['endpoint_atoms']
            if u >= len(atoms) or v >= len(atoms):
                continue
            pt1 = (int(atoms[u]['x'] * w), int(atoms[u]['y'] * h))
            pt2 = (int(atoms[v]['x'] * w), int(atoms[v]['y'] * h))

            line_mask = np.zeros((h, w), dtype=np.uint8)
            cv2.line(line_mask, pt1, pt2, 255, 1)

            if cv2.countNonZero(cv2.bitwise_and(L_mask, line_mask)) > 0:
                left_hits.append(b_idx)
            if cv2.countNonZero(cv2.bitwise_and(R_mask, line_mask)) > 0:
                right_hits.append(b_idx)

        # ==========================================================
        # 第二阶段：穿越键检测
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
        # 第三阶段：决策树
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

        def _nearest_crossing_to(ref: Tuple[float, float]) -> int:
            best_idx = -1
            best_dist = float('inf')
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
        # 图遍历扩张
        # ==========================================================
        final_inside_atoms_idx = _traverse_connected_subgraph(adj, start_nodes, forbidden_nodes)

        # ==========================================================
        # 后处理：分类内部键 vs 穿越键
        # ==========================================================
        crossing_bonds = []
        internal_bonds = []

        # 注意：此处遍历的是原始 bonds 数组，虚拟连接不会被误识别为内部键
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