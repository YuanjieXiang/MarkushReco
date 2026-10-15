import logging
import math
import re
import cv2
import numpy as np
from rdkit import Chem
from PIL import Image

log = logging.getLogger(__name__)

from .position_variation_prune import prune_position_variation_placeholders
from .position_variation_validator import (
    get_rings_for_graph,
    validate_all_position_variations,
    validate_position_variation_atom,
)

# 常见元素的标准价键上限（用于判断母环原子是否存在可被取代的氢原子空位）
_VALENCE_LIMITS = {
    "C": 4, "N": 3, "O": 2, "S": 2, "P": 3, "B": 3,
    "SI": 4, "SE": 2, "TE": 2, "F": 1, "CL": 1, "BR": 1, "I": 1, "H": 1,
}


def _normalize_bond_order(raw_type):
    """键类型解析为数值键级 (1: 单键, 2: 双键, 3: 三键, 4: 芳香键 1.5, 5/6: 楔形单键 1.0)"""
    if raw_type is None:
        return 1.0
    if isinstance(raw_type, (int, float)):
        val = int(raw_type)
        if val in (2, 14):
            return 2.0
        elif val == 3:
            return 3.0
        elif val == 4:
            return 1.5
        return 1.0
    s = str(raw_type).strip().lower()
    if s in ("2", "double"):
        return 2.0
    elif s in ("3", "triple"):
        return 3.0
    elif s in ("4", "aromatic"):
        return 1.5
    return 1.0


def _get_atom_symbol_and_charge(atom):
    """从 atom 字典或对象中提取大写元素符号与电荷"""
    if isinstance(atom, dict):
        raw_sym = atom.get("atom_symbol", atom.get("symbol", "C"))
        charge = int(atom.get("charge", 0))
    else:
        raw_sym = getattr(atom, "atom_symbol", getattr(atom, "symbol", "C"))
        charge = int(getattr(atom, "charge", 0))
    s = str(raw_sym).strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1].strip()
    # 提取基本元素符号 (去掉 H 计数或电荷，如 CH, NH, N+, O-)
    m = re.match(r"^([A-Za-z][a-z]?)", s)
    elem = m.group(1).upper() if m else "C"
    # 若符号中含有 + 或 -，提取其电荷调整
    if "+" in s and charge == 0:
        charge = s.count("+")
    elif "-" in s and charge == 0:
        charge = -s.count("-")
    return elem, charge


def calculate_ring_vacancies(atoms, bonds, ring_atoms, branch_nodes=None):
    """
    计算母环上的每个原子的化合价空位数 (vacancy)。
    只有 vacancy > 0 (即存在可被取代的氢原子) 的原子才能作为候选连接位点。
    - 季碳 (如已连接其它取代基，价键已饱和) -> vacancy == 0，不可连接
    - 环上杂原子 (如吡啶 =N- 或呋喃 -O-) -> 无多余价态连接氢，不可连接
    - 剩余价键 (如芳环上带 H 的 CH、或者脂肪环上次甲基/亚甲基) -> vacancy > 0，可连接

    :param atoms: 原子列表
    :param bonds: 化学键列表
    :param ring_atoms: 母环原子索引列表
    :param branch_nodes: 可变取代基分支原子集合 (其与环原子的连接键不计入母环已有占用)
    :return: candidate_atoms (有空位的候选环原子索引列表，升序排序)
    """
    if not ring_atoms:
        return []

    branch_set = set(branch_nodes) if branch_nodes else set()
    ring_set = set(ring_atoms)

    used_orders = {r: 0.0 for r in ring_atoms}

    for b in bonds:
        if isinstance(b, dict):
            ep = b.get("endpoint_atoms", (b.get("source"), b.get("target")))
            bt = b.get("bond_type", b.get("order", b.get("type", 1)))
        elif isinstance(b, (list, tuple)) and len(b) >= 2:
            ep = (b[0], b[1])
            bt = b[2] if len(b) > 2 else 1
        else:
            continue

        if ep[0] is None or ep[1] is None:
            continue
        try:
            u, v = int(ep[0]), int(ep[1])
        except (ValueError, TypeError):
            continue

        # 如果连接的另一端在 branch_nodes 中，说明是可变取代基自身的连接键，不计入母核已占用化合价
        if u in ring_set and v not in branch_set:
            used_orders[u] += _normalize_bond_order(bt)
        if v in ring_set and u not in branch_set:
            used_orders[v] += _normalize_bond_order(bt)

    candidate_atoms = []
    for r in ring_atoms:
        if r < 0 or r >= len(atoms):
            continue
        elem, charge = _get_atom_symbol_and_charge(atoms[r])
        base_limit = _VALENCE_LIMITS.get(elem)
        if base_limit is None:
            base_limit = 4 if elem in ("*", "R") else 0

        # 电荷化合价调整: N+ 是 4 价, O- 是 1 价, C+ 是 3 价
        if elem in ("N", "P"):
            limit = base_limit + charge
        elif elem in ("O", "S", "SE"):
            limit = base_limit + charge
        elif elem == "C":
            limit = base_limit - abs(charge)
        else:
            limit = base_limit

        used = used_orders.get(r, 0.0)
        vacancy = limit - used

        # 浮点数容差判定: vacancy >= 0.5 (如芳香碳 4 - 3.0 = 1.0 >= 0.5; 季碳 4 - 4.0 = 0.0 < 0.5)
        if vacancy >= 0.5:
            candidate_atoms.append(r)

    # 关键防空兜底：若严格化学价判定因键级标注非标或芳香性判断导致 candidate_atoms 为空，
    # 绝不能返回空列表导致前端虚线可视化丢失！兜底回退为母环中未饱和原子，若仍为空则全量母环原子。
    if not candidate_atoms:
        fallback = [r for r in ring_atoms if 0 <= r < len(atoms) and used_orders.get(r, 0.0) < 4.0]
        candidate_atoms = fallback if fallback else list(ring_atoms)

    return sorted(list(set(candidate_atoms)))



def _get_rings(atoms, bonds):
    """利用 RDKit 构建虚拟分子图以获取所有的环结构"""
    mol = Chem.RWMol()
    idx_map = {i: mol.AddAtom(Chem.Atom(6)) for i in range(len(atoms))}
    for b in bonds:
        u, v = b.get('endpoint_atoms', (b.get('source'), b.get('target')))
        if u is not None and v is not None and u in idx_map and v in idx_map:
            try:
                mol.AddBond(idx_map[u], idx_map[v], Chem.BondType.SINGLE)
            except (RuntimeError, ValueError, KeyError) as e:
                log.debug("Failed to add bond between %s and %s in _get_rings: %s", u, v, e)
    try:
        Chem.GetSymmSSSR(mol)
        return [list(r) for r in mol.GetRingInfo().AtomRings()]
    except (RuntimeError, ValueError) as e:
        log.debug("Failed to calculate SSSR rings in _get_rings: %s", e)
        return []


def _get_connected_components(atoms, bonds):
    """构建邻接表并计算连通分支"""
    adj = {i: [] for i in range(len(atoms))}
    for b in bonds:
        u, v = b.get('endpoint_atoms', (b.get('source'), b.get('target')))
        if u is not None and v is not None:
            adj[int(u)].append(int(v))
            adj[int(v)].append(int(u))

    visited = set()
    components = []
    comp_map = {}
    for i in range(len(atoms)):
        if i not in visited:
            c_id = len(components)
            comp = []
            q = [i]
            visited.add(i)
            while q:
                curr = q.pop(0)
                comp.append(curr)
                comp_map[curr] = c_id
                for n in adj[curr]:
                    if n not in visited:
                        visited.add(n)
                        q.append(n)
            components.append(comp)
    return components, comp_map, adj


def extract_position_variations(image, prediction, x_offset=0, y_offset=0, prune_placeholders=False):
    """
    位置可变片段提取逻辑。
    兼容传入 image 获取宽高，支持 normalized [0, 1] 与 pixel 坐标自适应。
    保证稳定返回 candidate_atoms，确保前端虚线高亮可视化持久保留。
    :param prune_placeholders: 若为 True，则就地剪除环内占位碳原子并重映射 prediction['atoms']/['bonds']
    """
    if isinstance(image, Image.Image):
        img_np = np.array(image)
        h, w = img_np.shape[:2]
    elif image is not None and hasattr(image, "shape"):
        h, w = image.shape[:2]
    else:
        h, w = 1000, 1000

    atoms = prediction.get('atoms', [])
    bonds = prediction.get('bonds', [])
    if not atoms:
        return []

    # 1. 预计算所有原子的像素坐标与归一化坐标，自适应处理 [0, 1] 归一化与绝对像素
    atom_coords = []
    norm_coords = []
    for a in atoms:
        ax = float(a.get('x', 0.0))
        ay = float(a.get('y', 0.0))
        if 0.0 <= ax <= 1.0 and 0.0 <= ay <= 1.0 and w > 1 and h > 1:
            px = int(round(ax * w + x_offset))
            py = int(round(ay * h + y_offset))
            nx, ny = ax, ay
        else:
            px = int(round(ax + x_offset))
            py = int(round(ay + y_offset))
            nx = ax / max(1.0, float(w))
            ny = ay / max(1.0, float(h))
        atom_coords.append((px, py))
        norm_coords.append((nx, ny))

    # 2. 探测环与连通分支
    rings = _get_rings(atoms, bonds)
    components, comp_map, adj = _get_connected_components(atoms, bonds)

    isolated_nodes = {i for i in range(len(atoms)) if len(adj[i]) == 0}
    processed_anchors = set()
    position_variations = []

    # 3. 寻找锚点
    for ring_idx, ring in enumerate(rings):
        if not ring:
            continue
        ring_comp_id = comp_map[ring[0]]

        # 构建环的多边形
        poly = np.array([atom_coords[r_idx] for r_idx in ring], dtype=np.int32)

        for idx, atom in enumerate(atoms):
            if idx in processed_anchors or comp_map[idx] == ring_comp_id:
                continue

            if cv2.pointPolygonTest(poly, atom_coords[idx], False) >= 0:
                processed_anchors.add(idx)

                branch_nodes = list(components[comp_map[idx]])
                branch_nodes_set = set(branch_nodes)

                leaves = [n for n in branch_nodes if len(adj[n]) <= 1] or [idx]
                for leaf in leaves:
                    curr_nx, curr_ny = norm_coords[leaf]
                    best_candidate = -1
                    best_dist = 0.12

                    for iso_idx in isolated_nodes:
                        if iso_idx in branch_nodes_set:
                            continue
                        iso_nx, iso_ny = norm_coords[iso_idx]
                        dist = math.hypot(curr_nx - iso_nx, curr_ny - iso_ny)
                        if dist < best_dist:
                            best_dist = dist
                            best_candidate = iso_idx

                    if best_candidate != -1:
                        branch_nodes.append(best_candidate)
                        branch_nodes_set.add(best_candidate)

                candidate_atoms = calculate_ring_vacancies(
                    atoms, bonds, ring, branch_nodes
                )

                position_variations.append({
                    'ring_id': ring_idx,  # 母环的id
                    'anchor_idx': idx,  # 环内原子的id
                    'branch_nodes': branch_nodes,  # 碎片分子的所有原子索引
                    'ring_atoms': ring,  # 母环包含的原子列表
                    'candidate_atoms': candidate_atoms,  # 有空位的候选环原子列表 (稳定非空)
                })

    if prune_placeholders and position_variations:
        atoms_pruned, bonds_pruned, position_variations = prune_position_variation_placeholders(
            prediction.get('atoms', []),
            prediction.get('bonds', []),
            position_variations,
        )
        prediction['atoms'] = atoms_pruned
        prediction['bonds'] = bonds_pruned

    return position_variations
