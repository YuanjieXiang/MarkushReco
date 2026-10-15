"""MolRecBench-Wild 数据集格式转换器。

将 MarkushReco 流水线生成的分子图、重复单元、位置可变片段、连接点与 OCR 识别结果，
转换为 MolRecBench-Wild (CARBON 标注规范与 SMILES 规范) 所需的字典结构。
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

# MolRecBench-Wild 官方希腊字母表（用于变位基团展开）
GREEK_LETTERS = list("αβγδεζηθικλμνξοπρστυφχψω")

# 键类型字符串到 MolRecBench 整数 ID 的映射
BOND_TYPE_MAP = {
    # 常用共价键
    "single": 1,
    "1": 1,
    1: 1,
    "double": 2,
    "2": 2,
    2: 2,
    "triple": 3,
    "3": 3,
    3: 3,
    "aromatic": 4,
    "4": 4,
    4: 4,
    # 手性/楔形键
    "wedge": 5,
    "solid_wedge": 5,
    "solid wedge": 5,
    5: 5,
    "dash": 6,
    "dashed_wedge": 6,
    "dashed wedge": 6,
    6: 6,
    # 变位/通配键
    "any": 7,
    "crossing": 7,
    7: 7,
    # 配位键
    "dative": 11,
    "dipolar": 11,
    11: 11,
    # 氢键
    "hydrogen": 12,
    12: 12,
    # 波浪键 (未知立体化学)
    "wavy": 13,
    13: 13,
    # 交叉双键
    "crossed_double": 14,
    "double either": 14,
    14: 14,
}

from markushreco.core.constants import ELEMENT_SYMBOLS as _PERIODIC_ELEMENTS


# 常见特定化学官能团集合（在变位引线中，单官能团未知位点取代，MolRecBench 官方 Case 4 规范记为与 [?] 单键相连）
SPECIFIC_FUNCTIONAL_GROUPS = {
    "NO2", "O2N", "OH", "HO", "OME", "MEO", "CF3", "ME", "ET", "PR", "IPR", "BU", "TBU",
    "CN", "NC", "NH2", "H2N", "COOH", "HOOC", "SO3H", "F", "CL", "BR", "I",
    "CLO", "OCL", "BRO", "OBR", "IO", "OI", "CO2ME", "CO2ET", "ACO", "OAC", "AC",
    "PO3H2", "PO4H2", "N3", "CHO", "COOME", "CO2H", "SO2ME", "SO2ET", "SME", "SET"
}


def _normalize_bond_type(raw_type: Any) -> int:
    """将各种表示形式的键类型标准化为 MolRecBench 的整数 ID (1..23)。"""
    if raw_type is None:
        return 1
    if isinstance(raw_type, int) and 1 <= raw_type <= 23:
        return raw_type
    key = str(raw_type).strip().lower()
    return BOND_TYPE_MAP.get(key, 1)


# 连接点伪原子标记: 本仓库微调后的 OCSR 常按图像直接输出 "_AP" (渲染为 [_AP])，
# 而 MolRecBench 规范要求连接点作为**母核真实原子上的属性** (attach_points) 记录，不能作为图节点。
# 因此 "_AP" 必须与 "*" 同等对待 (见 mol_pred_to_carbon_dict 步骤 1)。
_ATTACH_MARKERS = {"*", "[*]", "_AP", "[_AP]", "_ap", "[_ap]"}


def _is_attach_marker(sym: Any) -> bool:
    """判断原子符号是否为连接点伪原子 (星号 / _AP)。"""
    return str(sym).strip() in _ATTACH_MARKERS


# ---------------------------------------------------------------------------
# 位置可变取代基 (Position Variation) 辅助
# ---------------------------------------------------------------------------

# 常见"确定"的缩写/官能团标签：它们有明确化学含义，不该被当成可变位置取代基
KNOWN_ABBREVIATIONS = {
    "PH", "ME", "ET", "PR", "IPR", "NPR", "BU", "NBU", "TBU", "SBU", "IBU",
    "BN", "BZ", "AC", "ACO", "OAC", "BOC", "CBZ", "TS", "TF", "MS", "TMS",
    "TBS", "TBDMS", "TBDPS", "OME", "OET", "OPH", "OBN", "OTS", "OTF", "OMS",
    "CF3", "CCL3", "CBR3", "NO2", "CN", "NC", "COOH", "CO2H", "CO2ME", "CO2ET",
    "NH2", "OH", "SH", "CHO", "SO3H", "SO2ME", "BPIN", "PIN", "N3", "OTBS",
    "TFA", "DMSO", "THF", "DCM", "DMF", "EDG", "EWG", "PH2", "PY", "PYR",
}

# 泛指的可变位置变量字母 (与 Case 9 的归一化保持一致)
_GENERIC_VARIABLE_TOKENS = {
    "A", "B", "D", "E", "G", "J", "K", "L", "M", "Q", "R", "T", "U", "V",
    "W", "X", "Y", "Z", "AR", "HET", "R'", "R’", "*",
}


def _clean_label(sym: Any) -> str:
    s = str(sym).strip()
    return s[1:-1].strip() if s.startswith("[") and s.endswith("]") else s


def _is_plain_element(sym: str) -> bool:
    """是否为正常元素原子符号 (C / N / Cl / Fe / [O-] / [nH] / CH3 / [13CH4] ...)。"""
    s = sym.strip()
    if not s:
        return False
    if s in _PERIODIC_ELEMENTS:
        return True
    if len(s) == 1 and s.islower() and s.upper() in _PERIODIC_ELEMENTS:   # 芳香 c/n/o/s
        return True
    m = re.fullmatch(r"(\d+)?([A-Za-z]{1,2})(H\d*)?([+-]\d*)?", s)
    if not m:
        return False
    return m.group(2).capitalize() in _PERIODIC_ELEMENTS


def _is_generic_variable_label(sym: str) -> bool:
    """R / Ar / X / R1 / R' / A / B 这类**泛指**的可变位置标记。"""
    s = sym.strip()
    if s.upper() in _GENERIC_VARIABLE_TOKENS:
        return True
    # R1 / Ar1 / X2 / R1' 等带编号的泛指
    m = re.fullmatch(r"(R|AR|X|Y|Z|HET|E|L|M|A|B|G|D)['’]?\d*", s, re.IGNORECASE)
    return bool(m)


def _is_variable_position_label(sym: Any) -> bool:
    """判断一个取代基标签是否应当**视为该环上的可变位置取代基**。

    规则（用户 2026-09-29 补充条款）：
      - 正常元素原子 → 否；
      - 确知官能团/常见缩写 (NO2, CF3, Ph, OMe, ...) → 否；
      - 泛指变量 (R, Ar, X1, A, B, R') → 是；
      - 其余"不是正常原子、也无法解析"的未知超原子 (EoA, EnoA, FG, TTIF3 ...) → 是。
    """
    s = _clean_label(sym)
    if not s:
        return False
    if _is_attach_marker(sym):
        return False          # 连接点伪原子不是取代基
    if _is_plain_element(s):
        return False
    if s.upper() in SPECIFIC_FUNCTIONAL_GROUPS or s.upper() in KNOWN_ABBREVIATIONS:
        return False
    return True


def _bond_endpoints(bond: Any) -> Tuple[Optional[int], Optional[int]]:
    # CARBON 规范里 bond 是 [u, v, type] 列表；内部 mol_pred 里是 dict
    if isinstance(bond, (list, tuple)):
        if len(bond) >= 2:
            try:
                return int(bond[0]), int(bond[1])
            except (TypeError, ValueError):
                return None, None
        return None, None
    if "endpoint_atoms" in bond:
        u, v = bond["endpoint_atoms"]
    else:
        u, v = bond.get("source"), bond.get("target")
    try:
        return int(u), int(v)
    except (TypeError, ValueError):
        return None, None


def _build_adjacency(n_atoms: int, raw_bonds: Sequence[Any]) -> Dict[int, List[int]]:
    adj: Dict[int, List[int]] = {i: [] for i in range(n_atoms)}
    for b in raw_bonds:
        u, v = _bond_endpoints(b)
        if u is None or v is None or u == v:
            continue
        if 0 <= u < n_atoms and 0 <= v < n_atoms:
            adj[u].append(v)
            adj[v].append(u)
    return adj


def _find_rings(n_atoms: int, raw_bonds: Sequence[Any]) -> List[List[int]]:
    """找出分子中的所有环（用 networkx 的最小环基）。"""
    adj = _build_adjacency(n_atoms, raw_bonds)
    try:
        import networkx as nx
        g = nx.Graph()
        g.add_nodes_from(range(n_atoms))
        for u, vs in adj.items():
            for v in vs:
                if u < v:
                    g.add_edge(u, v)
        return [list(c) for c in nx.cycle_basis(g)]
    except Exception:
        return []


def _infer_ring_position_variations(
    raw_atoms: Sequence[Dict[str, Any]],
    raw_bonds: Sequence[Any],
    existing_pvs: Optional[Sequence[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """补充条款：环上没检测到变位基团时，用环上**唯一**的那个可变/未知取代基充当它。

    触发条件（两者同时满足）：
      1. 该环上原本没有位置可变取代基团 —— 既没有已检测到的 pv（穿环键/环内预测原子），
         也没有其它方式标出的环内锚点；
      2. 该环上恰好只有 **一个** 环外取代基，且它是泛指变量 (A/B/R/Ar/X1...) 或
         无法解析的未知超原子 (EoA/EnoA/FG...)。
    命中后按 Case 9 的语义把它展开成 [Xα], [Xβ]... 挂到母环各个空闲位置。
    """
    n_atoms = len(raw_atoms)
    if n_atoms == 0:
        return []

    rings = _find_rings(n_atoms, raw_bonds)
    if not rings:
        return []

    adj = _build_adjacency(n_atoms, raw_bonds)

    covered_ring_atoms: set[int] = set()
    for pv in (existing_pvs or []):
        covered_ring_atoms |= set(pv.get("ring_atoms") or [])
        anchor = pv.get("anchor_idx")
        if anchor is not None:
            covered_ring_atoms.add(int(anchor))

    inferred: List[Dict[str, Any]] = []
    for ring in rings:
        if len(ring) < 4:
            continue
        ring_set = set(ring)
        # 条件 1: 该环已有变位基团（穿环键 / 环内锚点 / 已检测到的 pv）
        if ring_set & covered_ring_atoms:
            continue
        # 环上已有原子落在别的环里（稠环）时不动，避免把稠环原子当取代基
        exterior = []
        for r in ring:
            for nb in adj[r]:
                if nb in ring_set:
                    continue
                if _is_attach_marker(raw_atoms[nb].get("atom_symbol", "")):
                    continue      # 连接点伪原子会被吸收掉，不算取代基
                exterior.append(nb)
        exterior = sorted(set(exterior))
        # 条件 2: 环上**恰好只有一个**环外取代基（用户的补充条款原文），
        # 且它必须是泛指变量 (A/B/R/Ar/X1...) 或无法解析的未知超原子 (EoA/EnoA/FG...)。
        # 实测放宽成"变量标签恰好一个、允许其它取代基共存"会过度展开合法 R 取代基，
        # 官方 Graph 147 -> 110 明显掉分，故保持严格口径。
        if len(exterior) != 1:
            continue
        sub = exterior[0]
        # 取代基必须是简单端基（只连母环 + 至多再连 1 个原子），复杂分支不动
        if len(adj[sub]) > 2:
            continue
        if not _is_variable_position_label(raw_atoms[sub].get("atom_symbol", "")):
            continue
        inferred.append({
            "ring_id": -1,
            "anchor_idx": sub,          # 该取代基自身作为 branch 根被移除
            "branch_nodes": [sub],
            "ring_atoms": list(ring),
            "inferred": True,
        })
    return inferred


# 常见元素的标准价键上限（只用于判断环上原子"还有没有空位"挂取代基）
_VALENCE_LIMIT = {
    "C": 4, "N": 3, "O": 2, "S": 2, "P": 3, "B": 3,
    "SI": 4, "SE": 2, "TE": 2, "F": 1, "CL": 1, "BR": 1, "I": 1,
}


def _bond_order(raw_type: Any) -> float:
    """键型 → 键级（用于价键占用计算）。"""
    bt = _normalize_bond_type(raw_type)
    if bt in (2, 14):
        return 2.0
    if bt == 3:
        return 3.0
    if bt == 4:
        return 1.5
    return 1.0


def _vacant_valence(idx: int, raw_atoms: Sequence[Dict[str, Any]],
                    raw_bonds: Sequence[Any], exclude: set) -> float:
    """该原子在忽略 exclude 里的邻居后，还剩几个可成键位。

    环上的杂原子（吡喃糖的环 O、吡啶 N 等）价键已经饱和，再挂一个变位基团
    在化学上就是超价 —— 这种原子不算"空位"。
    """
    if idx < 0 or idx >= len(raw_atoms):
        return 0.0
    limit = _VALENCE_LIMIT.get(_clean_label(raw_atoms[idx].get("atom_symbol", "")).upper(), 0)
    if limit <= 0:
        return 0.0
    used = 0.0
    for b in raw_bonds:
        u, v = _bond_endpoints(b)
        if u is None or v is None:
            continue
        other = v if u == idx else (u if v == idx else None)
        if other is None or other in exclude:
            continue
        bt = b.get("bond_type", b.get("bond", 1)) if isinstance(b, dict) else (
            b[2] if isinstance(b, (list, tuple)) and len(b) >= 3 else 1)
        used += _bond_order(bt)
    return limit - used


def _radial_outward_coord(    target_xy: Tuple[float, float],
    ring_xy: Sequence[Tuple[float, float]],
    step_ratio: float = 0.62,
    min_step: float = 14.0,
) -> Tuple[float, float]:
    """把伪原子放到母环**外侧**：沿「环心 → 目标环原子」方向再外推一段。

    这样变位基团标签会像 GT 那样挂在环外，而不是压在环原子上（看起来像替换了环原子）。
    """
    tx, ty = target_xy
    pts = [p for p in ring_xy if p is not None]
    if len(pts) < 2:
        return tx + min_step * 0.7, ty + min_step * 0.7
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    vx, vy = tx - cx, ty - cy
    norm = math.hypot(vx, vy)
    if norm < 1e-6:
        return tx + min_step * 0.7, ty + min_step * 0.7
    vx, vy = vx / norm, vy / norm
    radius = sum(math.hypot(p[0] - cx, p[1] - cy) for p in pts) / len(pts)
    ext = max(min_step, radius * step_ratio)
    return tx + vx * ext, ty + vy * ext


def _format_symbol_for_carbon(raw_symbol: str) -> str:
    """格式化原子符号为 MolRecBench CARBON 规范字符串。

    - 元素符号（如 C, N, O, Cl, Br）：保留无括号形式
    - 超原子 / 缩写（如 Ph, Me, Et, OTf, Ac, Boc）：转为 [Ph], [Me], [OTf] 等
    - R 基团 / 变量（如 R, R1, R2, X, Ar, Het）：转为 [R], [R1], [R2], [X], [Ar]
    - 连接点通配符：转为 *
    """
    if not raw_symbol:
        return "C"
    s = str(raw_symbol).strip()
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
    else:
        inner = s

    # 规范化 1* -> R1
    if inner.endswith("*") and inner[:-1].isdigit():
        inner = "R" + inner[:-1]

    # 去掉前导数字 (如 1R1 -> R1)
    m = re.match(r"^(\d+)([A-Za-z].*)$", inner)
    if m:
        prefix_num, rest = m.group(1), m.group(2)
        if rest.startswith(("R", "X", "Y", "Z", "Ar")) or rest in ("Me", "Et", "Ph"):
            inner = rest

    if inner in ("*", "_AP", "_ap"):
        return "*"

    # 如果是纯有机元素符号 (包含小写芳香符号转标准元素，如 'c' -> 'C', 'n' -> 'N')
    cap = inner.capitalize()
    if cap in _PERIODIC_ELEMENTS:
        return cap

    # 其余情况（超原子、官能团、R基团、复合分子式）均加上方括号
    return f"[{inner}]"


def mol_pred_to_carbon_dict(
    mol_pred: Dict[str, Any],
    repeat_units: Optional[List[Dict[str, Any]]] = None,
    position_variations: Optional[List[Dict[str, Any]]] = None,
    attachment_points: Optional[List[Dict[str, Any]]] = None,
    image_id: str = "",
    expand_position_variations: bool = True,
    image_size: Optional[Tuple[int, int]] = None,
) -> Dict[str, Any]:
    """将 MarkushReco 预测结果转换为 MolRecBench-Wild CARBON 格式字典。

    :param mol_pred: 包含 'atoms' 和 'bonds' 的分子识别预测字典
    :param repeat_units: 重复单元列表 (由 extract_repeat_units / _process_subscript_ocr 生成)
    :param position_variations: 位置可变片段列表 (由 extract_position_variations 生成)
    :param attachment_points: 连接点列表 (由 _match_attach_polygons_to_terminal_carbons 生成)
    :param image_id: 样本标识符 (如 "10.1002_anie...jpg")
    :param expand_position_variations: True 时将变位 R 基团按希腊字母展开并连接到各个候选母环原子
    :param image_size: (宽, 高)。mol_pred 的 x/y 是按图像宽高**分别**归一化的，
        传入后 coords 会还原成各向同性的像素坐标 —— 变位基团伪原子按"环心向外"的径向
        摆放必须依赖这个尺度，否则非正方形裁图上会摆歪。
    :return: CARBON 规范字典
    """
    raw_atoms = mol_pred.get("atoms", []) if mol_pred else []
    raw_bonds = mol_pred.get("bonds", []) if mol_pred else []

    _W = float(image_size[0]) if image_size else 1.0
    _H = float(image_size[1]) if image_size else 1.0

    def _atom_px(index: int) -> Tuple[float, float]:
        """原子坐标 → (像素 x, 像素 y)；未传 image_size 时退化为原始归一化坐标。"""
        if index < 0 or index >= len(raw_atoms):
            return 0.0, 0.0
        a = raw_atoms[index]
        return float(a.get("x", 0.0)) * _W, float(a.get("y", 0.0)) * _H

    # 1. 解析连接点索引与星号伪原子吸收 (MolRecBench 规范: 连接点以属性形式记录于真实母核原子上, 虚线/星号不作为图节点)
    absorbed_attach_map: Dict[int, int] = {}
    if attachment_points:
        for idx_order, ap in enumerate(attachment_points, start=1):
            idx = ap.get("atom_idx")
            if idx is not None and 0 <= idx < len(raw_atoms):
                absorbed_attach_map[int(idx)] = idx_order

    removed_atom_indices: set[int] = set()

    # 待吸收的伪原子集合必须**一次性固定**：吸收后写回 absorbed_attach_map 的"真实邻居"
    # 绝不能再进入这个集合，否则 -O-[_AP] 会被链式删除变成 _-[_AP]（O 连同后面的原子一路被吃掉）。
    marker_indices = sorted({
        idx for idx, a in enumerate(raw_atoms)
        if _is_attach_marker(a.get("atom_symbol", "")) or a.get("attachment_point") is True
    } | set(absorbed_attach_map))

    _next_ordinal = max(absorbed_attach_map.values()) if absorbed_attach_map else 0
    for idx in marker_indices:
        # 查找相连的非伪原子邻居
        real_neighbors = []
        for b in raw_bonds:
            if "endpoint_atoms" in b:
                u, v = b["endpoint_atoms"]
            else:
                u, v = b.get("source"), b.get("target")
            if u is None or v is None:
                continue
            try:
                u, v = int(u), int(v)
            except (ValueError, TypeError):
                continue
            if u == idx and v != idx and v < len(raw_atoms) and not _is_attach_marker(raw_atoms[v].get("atom_symbol", "")):
                real_neighbors.append(v)
            elif v == idx and u != idx and u < len(raw_atoms) and not _is_attach_marker(raw_atoms[u].get("atom_symbol", "")):
                real_neighbors.append(u)

        if len(real_neighbors) == 1 and real_neighbors[0] not in removed_atom_indices:
            nbr = real_neighbors[0]
            removed_atom_indices.add(idx)
            if nbr not in absorbed_attach_map:
                assigned = absorbed_attach_map.get(idx)
                if assigned is None:
                    _next_ordinal += 1
                    assigned = _next_ordinal
                absorbed_attach_map[nbr] = assigned

    # 2. 分析位置异变 (Uncertain Position Variations)
    # MolRecBench-Wild 规则：
    # A. 泛指变位基团 (R, Ar, * 等) 展开为 [Rα], [Rβ]... 对应连接到每个空闲母环碳上 (Case 9)
    # B. 具体确知官能团 (O2N, NO2, OH 等) 保持单基团并连接通配伪原子 [?] (Case 4)
    # C. 化学计量全卤素取代 (F8, F7 等) 按环碳实际空闲化合价展开为真实卤素原子 (8 个 F)
    # 并去除 OCSR 误在环内生成的假碳端点 (anchor_idx)
    expanded_additions: List[Tuple[str, int, List[int]]] = []  # [(symbol, target_ring_atom_idx, ring_atoms)]
    extra_atoms: List[Dict[str, Any]] = []           # [{'symbol': str, 'coord': [x, y]}]
    extra_bonds: List[Tuple[int, int, int]] = []     # [(old_u_idx, extra_atom_offset, bond_type)]

    # 补充条款 (用户 2026-09-29)：环上没有检测到变位基团时，
    # 若环上恰好只有一个"泛指变量/无法解析的未知超原子"取代基，就把它当作该环的可变位置取代基。
    if expand_position_variations:
        inferred_pvs = _infer_ring_position_variations(raw_atoms, raw_bonds, position_variations)
        if inferred_pvs:
            position_variations = list(position_variations or []) + inferred_pvs

    if expand_position_variations and position_variations:
        for pv in position_variations:
            anchor = pv.get("anchor_idx")
            ring = pv.get("ring_atoms", [])
            branch = [n for n in pv.get("branch_nodes", []) if n != anchor]

            if anchor is None or not ring:
                continue

            ring_set = set(ring)
            branch_set = set(pv.get("branch_nodes", []))

            # 统计母环上各原子连向环外且非本分支的外部键数目
            def ext_bonds_count(r: int) -> int:
                cnt = 0
                for b in raw_bonds:
                    if "endpoint_atoms" in b:
                        u, v = b["endpoint_atoms"]
                    else:
                        u, v = b.get("source"), b.get("target")
                    if u is None or v is None:
                        continue
                    try:
                        u, v = int(u), int(v)
                    except (ValueError, TypeError):
                        continue
                    if (u == r and v not in ring_set and v not in branch_set) or \
                       (v == r and u not in ring_set and u not in branch_set):
                        cnt += 1
                return cnt

            # 空位判定：① 环原子没有连向环外（非本分支）的外部键；
            #           ② 该原子去掉本分支后还有剩余价键位（环 O / 环 N 价位已满，不能挂变位基团）。
            free_ring_atoms = [
                r for r in ring
                if ext_bonds_count(r) == 0
                and _vacant_valence(r, raw_atoms, raw_bonds, branch_set) >= 1.0
            ]
            if not free_ring_atoms:
                # 环上没有任何空位 —— **不要**退化成"整环强行覆盖"，
                # 也不要动这个环（保持原样，anchor/branch 都不删）。
                continue

            # 提取取代基原始符号与规范化名称
            subst_root = branch[0] if branch else anchor
            orig_sym = raw_atoms[subst_root].get("atom_symbol", "R") if subst_root < len(raw_atoms) else "R"
            clean_sym = _format_symbol_for_carbon(orig_sym).strip("[]")

            # 无论何种情况，环内假碳锚点均需移除
            removed_atom_indices.add(anchor)

            # -------------------------------------------------------------
            # 情况 A: 化学计量卤素取代基（如 F8 跨环引线、F7 环烯烃跨环引线等）
            # -------------------------------------------------------------
            m_hal = re.match(r"^\[?(F|Cl|Br|I)(\d+)\]?$", clean_sym, re.IGNORECASE)
            if m_hal and ring:
                elem = m_hal.group(1).capitalize()
                hal_count = int(m_hal.group(2))
                if branch:
                    removed_atom_indices.add(subst_root)

                # 仅在环碳原子上分配卤素原子（排除金属催化剂 Ni/Fe 等与杂原子 N/O/S）
                carbon_ring = [
                    r for r in ring
                    if r < len(raw_atoms) and raw_atoms[r].get("atom_symbol", "C").strip("[]").capitalize() in ("C", "C")
                ]
                if not carbon_ring:
                    carbon_ring = ring

                # 1. 统计各环碳已使用的化学价键总和（双键计2，三键计3，单键计1）
                used_val: Dict[int, int] = {r: 0 for r in carbon_ring}
                for b in raw_bonds:
                    if "endpoint_atoms" in b:
                        u, v = b["endpoint_atoms"]
                    else:
                        u, v = b.get("source"), b.get("target")
                    if u is None or v is None:
                        continue
                    try:
                        u, v = int(u), int(v)
                    except (ValueError, TypeError):
                        continue
                    if u in branch_set or v in branch_set or u == anchor or v == anchor:
                        continue

                    # 注意: mol_pred 里 bond_type 可能是字符串 ('single'/'double'/'aromatic'),
                    # 必须走 _normalize_bond_type, 直接 int() 会抛 ValueError 并拖垮整批。
                    bt = _normalize_bond_type(
                        b.get("bond_type") if b.get("bond_type") is not None else b.get("bond", 1)
                    )
                    bo = 2 if bt in (2, 14) else (3 if bt == 3 else (4 if bt == 4 else 1))
                    if u in used_val:
                        used_val[u] += bo
                    if v in used_val:
                        used_val[v] += bo

                # 2. 计算每个环碳的标准剩余空闲价键: 碳标准饱和价键为 4
                free_val_map: Dict[int, int] = {
                    r: max(0, 4 - used_val[r]) for r in carbon_ring
                }
                total_free = sum(free_val_map.values())

                if hal_count == total_free and total_free > 0:
                    # 卤素数恰好等于全环空闲价键总和（如饱和环 F8、含单双键环 F7 等），按实际空闲价键精准填充真实卤素原子
                    for target_r in carbon_ring:
                        for _ in range(free_val_map[target_r]):
                            expanded_additions.append((elem, target_r, list(ring)))
                elif total_free > 0 and hal_count <= total_free:
                    # 卤素数小于空闲总数，优先填充空位较多的碳原子
                    rem = hal_count
                    for target_r in sorted(carbon_ring, key=lambda x: free_val_map[x], reverse=True):
                        alloc = min(rem, free_val_map[target_r])
                        for _ in range(alloc):
                            expanded_additions.append((elem, target_r, list(ring)))
                        rem -= alloc
                        if rem <= 0:
                            break
                elif total_free > 0 and hal_count > total_free:
                    # 卤素数超过当前识别的空闲数，均匀分配到各环碳
                    base_alloc = hal_count // len(carbon_ring)
                    rem = hal_count % len(carbon_ring)
                    for idx_c, target_r in enumerate(carbon_ring):
                        cnt_alloc = base_alloc + (1 if idx_c < rem else 0)
                        for _ in range(cnt_alloc):
                            expanded_additions.append((elem, target_r, list(ring)))
                else:
                    for k, target_r in enumerate(free_ring_atoms):
                        g_char = GREEK_LETTERS[k] if k < len(GREEK_LETTERS) else str(k)
                        expanded_additions.append((f"[{clean_sym}{g_char}]", target_r, list(ring)))

            # -------------------------------------------------------------
            # 情况 B: 具体确知化学官能团（如 O2N, NO2, OH, CF3 等）
            # MolRecBench Case 4: 单取代未知位点，保留官能团并与通配符 [?] 单键相连
            # 严禁在全环每个碳上多重复制展开！
            # -------------------------------------------------------------
            elif clean_sym.upper() in SPECIFIC_FUNCTIONAL_GROUPS:
                # 保留官能团自身节点，不放入 removed_atom_indices
                if subst_root in removed_atom_indices:
                    removed_atom_indices.remove(subst_root)
                formatted_fg = _format_symbol_for_carbon(orig_sym)
                if subst_root < len(raw_atoms):
                    raw_atoms[subst_root]["atom_symbol"] = formatted_fg

                # 增加通配符节点 [?] 与连接单键（沿环心向外摆，避免压在取代基上）
                fg_xy = _atom_px(subst_root) if subst_root < len(raw_atoms) else (0.0, 0.0)
                ring_xy = [_atom_px(r) for r in ring]
                q_coord = [round(v, 4) for v in
                           _radial_outward_coord(fg_xy, ring_xy, step_ratio=1.15, min_step=18.0)]
                extra_idx = len(extra_atoms)
                extra_atoms.append({"symbol": "[?]", "coord": q_coord})
                extra_bonds.append((subst_root, extra_idx, 1))

            # -------------------------------------------------------------
            # 情况 C: 通用变位 R 基团（R, Ar, * 等）
            # MolRecBench Case 9: 展开为 [Rα], [Rβ]... 对应连接到每个空闲母环碳上
            # -------------------------------------------------------------
            else:
                if branch:
                    removed_atom_indices.add(subst_root)

                # 通配符 *、通用泛指芳基 Ar、无字符等统一标准化为母词 'R'
                if clean_sym in ("C", "*", "", "Ar", "R", "Het", "X", "Y"):
                    clean_sym = "R"
                elif clean_sym.startswith("Ar") and clean_sym[2:].isdigit():
                    clean_sym = "R" + clean_sym[2:]
                elif pv.get("inferred") and not _is_generic_variable_label(clean_sym):
                    # 补充条款推断出来的"未知超原子"（EoA / EnoA / FG / TTIF3 ...）
                    # 不携带任何确定的化学身份，只表示"这里有可变取代位"，统一记为 R。
                    clean_sym = "R"

                for k, target_r in enumerate(free_ring_atoms):
                    g_char = GREEK_LETTERS[k] if k < len(GREEK_LETTERS) else str(k)
                    expanded_additions.append((f"[{clean_sym}{g_char}]", target_r, list(ring)))

    # 3. 基础原子属性提取与重新编号 (过滤掉 removed_atom_indices)
    old_to_new: Dict[int, int] = {}
    symbols: List[str] = []
    charges: List[Optional[int]] = []
    radicals: List[Optional[int]] = []
    valences: List[Optional[int]] = []
    isotopes: List[Optional[int]] = []
    attach_points: List[Optional[int]] = []
    coords: List[List[float]] = []

    for i, a in enumerate(raw_atoms):
        if i in removed_atom_indices:
            continue
        old_to_new[i] = len(symbols)
        sym = a.get("atom_symbol", "C")
        if _is_attach_marker(sym):
            sym = "C"

        symbols.append(_format_symbol_for_carbon(sym))
        attach_points.append(absorbed_attach_map.get(i))

        charge = a.get("charge")
        charges.append(int(charge) if charge is not None and charge != 0 else None)
        radicals.append(a.get("radical"))
        valences.append(a.get("valence"))
        isotopes.append(a.get("isotope"))

        x, y = _atom_px(i)
        coords.append([round(x, 4), round(y, 4)])

    # 4. 基础共价键构建
    bonds_list: List[List[int]] = []
    existing_edges = set()

    for b in raw_bonds:
        if "endpoint_atoms" in b:
            u, v = b["endpoint_atoms"]
        else:
            u, v = b.get("source"), b.get("target")

        if u is None or v is None:
            continue
        try:
            u, v = int(u), int(v)
        except (ValueError, TypeError):
            continue

        if u in removed_atom_indices or v in removed_atom_indices:
            continue
        if u not in old_to_new or v not in old_to_new or u == v:
            continue

        u_new, v_new = old_to_new[u], old_to_new[v]
        bond_type_int = _normalize_bond_type(b.get("bond_type", 1))
        edge_key = (min(u_new, v_new), max(u_new, v_new))
        if edge_key not in existing_edges:
            existing_edges.add(edge_key)
            bonds_list.append([u_new, v_new, bond_type_int])

    # 5. 添加展开后的变位基团伪原子与连接键
    for sym_greek, target_r_old, ring_old in expanded_additions:
        if target_r_old not in old_to_new:
            continue
        target_r_new = old_to_new[target_r_old]
        new_atom_idx = len(symbols)
        symbols.append(sym_greek)
        charges.append(None)
        radicals.append(None)
        valences.append(None)
        isotopes.append(None)
        attach_points.append(None)

        # 变位基团伪原子必须摆在**环外**（沿 环心→环原子 的径向再往外推一段），
        # 否则标签会压在环原子上，看起来像"把环原子替换掉了"。
        ra_coord = _radial_outward_coord(
            _atom_px(target_r_old),
            [_atom_px(r) for r in (ring_old or [])],
        )
        coords.append([round(ra_coord[0], 4), round(ra_coord[1], 4)])

        edge_key = (min(new_atom_idx, target_r_new), max(new_atom_idx, target_r_new))
        if edge_key not in existing_edges:
            existing_edges.add(edge_key)
            bonds_list.append([new_atom_idx, target_r_new, 1])

    # 6. 添加通配节点 [?] (如来自具体官能团变位取代)
    extra_base_idx = len(symbols)
    for ex_a in extra_atoms:
        symbols.append(ex_a["symbol"])
        charges.append(None)
        radicals.append(None)
        valences.append(None)
        isotopes.append(None)
        attach_points.append(None)
        coords.append(ex_a.get("coord", [0.0, 0.0]))

    for old_u, ex_offset, bt in extra_bonds:
        if old_u in old_to_new:
            u_new = old_to_new[old_u]
            v_new = extra_base_idx + ex_offset
            edge_key = (min(u_new, v_new), max(u_new, v_new))
            if edge_key not in existing_edges:
                existing_edges.add(edge_key)
                bonds_list.append([u_new, v_new, bt])

    # 7. 重复单元括号构建 (Brackets, 映射至重排后的索引)
    brackets_list: List[Dict[str, Any]] = []
    if repeat_units:
        for unit in repeat_units:
            atoms_inside = unit.get("inside_atoms") or unit.get("atoms") or []
            valid_inside = [
                old_to_new[int(idx)]
                for idx in atoms_inside
                if isinstance(idx, (int, str)) and str(idx).isdigit() and int(idx) in old_to_new
            ]
            if not valid_inside:
                continue

            alias = str(unit.get("subscript_label") or unit.get("alias") or "n").strip()
            if not alias:
                alias = "n"

            bracket_entry: Dict[str, Any] = {
                "alias": alias,
                "atoms": sorted(set(valid_inside)),
            }
            if "display_rects" in unit:
                bracket_entry["display_rects"] = unit["display_rects"]
            brackets_list.append(bracket_entry)

    return {
        "id": image_id,
        "symbols": symbols,
        "charges": charges,
        "radicals": radicals,
        "valences": valences,
        "isotopes": isotopes,
        "attach_points": attach_points,
        "coords": coords,
        "bonds": bonds_list,
        "brackets": brackets_list,
    }


def mol_pred_to_smiles_record(
    cxsmi: str,
    carbon_dict: Optional[Dict[str, Any]] = None,
    image_id: str = "",
) -> Dict[str, str]:
    """将管线结果转换为 MolRecBench-Wild SMILES 轨道的记录格式。

    优先使用 clean SMILES (去掉 CXSMILES 扩展尾部)，若 cxsmi 为空则尝试通过 carbon_to_smiles 转换。
    """
    clean_smiles = ""
    if cxsmi and not cxsmi.startswith("ERROR"):
        clean_smiles = cxsmi.split("|")[0].strip()

    if not clean_smiles and carbon_dict:
        try:
            from evaluate.utils import carbon_to_smiles  # type: ignore
            clean_smiles = carbon_to_smiles(carbon_dict)
        except Exception:
            clean_smiles = ""

    return {
        "id": image_id,
        "smiles": clean_smiles or "",
    }
