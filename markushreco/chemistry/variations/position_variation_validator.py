# -*- coding: utf-8 -*-
"""
Position Variation Constraint Validator.
Validates structural integrity and chemical constraints for variable position substituents.
"""

from __future__ import annotations
import logging
from typing import Any, Dict, List, Optional, Set, Tuple
from rdkit import Chem

log = logging.getLogger(__name__)


def _extract_bond_endpoints(b: Any) -> Optional[Tuple[int, int]]:
    """从字典、对象或元组中安全提取化学键的端点 (u, v)"""
    if isinstance(b, dict):
        ep = b.get("endpoint_atoms")
        if ep is not None and len(ep) >= 2:
            u, v = ep[0], ep[1]
        else:
            u = b.get("source", b.get("u"))
            v = b.get("target", b.get("v"))
    elif hasattr(b, "u") and hasattr(b, "v"):
        u, v = getattr(b, "u"), getattr(b, "v")
    elif isinstance(b, (list, tuple)) and len(b) >= 2:
        u, v = b[0], b[1]
    else:
        return None

    if u is None or v is None:
        return None
    try:
        return int(u), int(v)
    except (ValueError, TypeError):
        return None


def get_rings_for_graph(atoms: List[Any], bonds: List[Any]) -> List[List[int]]:
    """利用 RDKit 构建虚拟分子图以获取所有的环结构原子索引列表"""
    mol = Chem.RWMol()
    idx_map = {i: mol.AddAtom(Chem.Atom(6)) for i in range(len(atoms))}
    for b in bonds:
        ep = _extract_bond_endpoints(b)
        if ep is None:
            continue
        u, v = ep
        if u in idx_map and v in idx_map and u != v:
            try:
                mol.AddBond(idx_map[u], idx_map[v], Chem.BondType.SINGLE)
            except Exception:
                pass
    try:
        Chem.GetSymmSSSR(mol)
        return [list(r) for r in mol.GetRingInfo().AtomRings()]
    except Exception:
        return []


class ValidationResult(tuple):
    """兼容量词元组 (bool, str) 与字典属性获取 .get('valid')"""
    def __new__(cls, valid: bool, message: str = ""):
        return super().__new__(cls, (valid, message))

    @property
    def valid(self) -> bool:
        return self[0]

    @property
    def message(self) -> str:
        return self[1]

    def get(self, key: str, default: Any = None) -> Any:
        if key == "valid":
            return self[0]
        elif key in ("message", "reason", "error_code"):
            return self[1]
        return default


def validate_position_variation_atom(
    atoms: List[Any],
    bonds: List[Any],
    pv: Any = None,
    target_atom_idx: Optional[int] = None,
    candidate_atoms: Optional[List[int]] = None,
    rings: Optional[List[List[int]]] = None,
) -> ValidationResult:
    """
    校验单个可变位置基团的合法性与拓扑约束：
    1. 约束 1：可变位置原子化合价校验（正常键级之和 + 虚线群 1.0 <= 最大允许化合价）；
    2. 约束 2：必须连多个（>=2）候选虚线连接；
    3. 约束 3：候选虚线连接指定的原子必须全部属于同一个母环结构。
    """
    if pv is None:
        anchor_idx = target_atom_idx
        cands = candidate_atoms if candidate_atoms is not None else []
    elif isinstance(pv, dict):
        anchor_idx = pv.get("anchor_idx", target_atom_idx)
        cands = pv.get("candidate_atoms", candidate_atoms or [])
    else:
        anchor_idx = getattr(pv, "anchor_idx", target_atom_idx)
        cands = getattr(pv, "candidate_atoms", candidate_atoms or [])

    if anchor_idx is None:
        return ValidationResult(False, "可变位置基团缺少 anchor_idx 锚点原子定义 (missing bond anchor)")
    try:
        anchor_idx = int(anchor_idx)
    except (ValueError, TypeError):
        return ValidationResult(False, f"非法锚点索引类型: {anchor_idx}")

    if not (0 <= anchor_idx < len(atoms)):
        return ValidationResult(False, f"可变位置锚点索引 {anchor_idx} 超出原子列表范围 [0, {len(atoms) - 1}]")

    # --- 约束 1：普通原子引入虚线，多条虚线共占 1 条化学价，总键价不能超过元素化合价上限 ---
    DEFAULT_VALENCE_LIMITS = {
        "H": 1, "F": 1, "Cl": 1, "Br": 1, "I": 1,
        "O": 2, "S": 6, "Se": 4,
        "N": 3, "P": 5, "As": 5,
        "C": 4, "Si": 4, "B": 3,
    }

    normal_bond_order_sum = 0.0
    for b in bonds:
        ep = _extract_bond_endpoints(b)
        if ep is None:
            continue
        u, v = ep
        if u == anchor_idx or v == anchor_idx:
            order = 1.0
            if isinstance(b, dict):
                order = float(b.get("order", 1))
            elif hasattr(b, "order"):
                order = float(getattr(b, "order", 1))
            normal_bond_order_sum += order

    total_used_valence = normal_bond_order_sum + 1.0

    anchor_atom = atoms[anchor_idx]
    sym = ""
    if isinstance(anchor_atom, dict):
        sym = str(anchor_atom.get("atom_symbol", anchor_atom.get("symbol", "C"))).strip()
    elif hasattr(anchor_atom, "symbol"):
        sym = str(getattr(anchor_atom, "symbol", "C")).strip()
    elif hasattr(anchor_atom, "atom_symbol"):
        sym = str(getattr(anchor_atom, "atom_symbol", "C")).strip()

    import re
    if sym.startswith("[") and sym.endswith("]"):
        sym = sym[1:-1]
    m_sym = re.match(r"^([A-Z][a-z]?)", sym)
    elem = m_sym.group(1) if m_sym else sym

    max_val = DEFAULT_VALENCE_LIMITS.get(elem, 4)
    if total_used_valence > max_val:
        return ValidationResult(
            False,
            f"约束 1 校验失败（化合价超限 / normal bonds）：原子 {elem} (索引 {anchor_idx}) 允许化合价上限为 {max_val}，"
            f"当前已有正常键占 {normal_bond_order_sum} 价，多条虚线共占 1 价，总使用 {total_used_valence} 价 > {max_val}"
        )

    # --- 约束 2：必须连多个 (>=2) 候选虚线连接 ---
    cand_set: Set[int] = set()
    for c in cands:
        try:
            cand_set.add(int(c))
        except (ValueError, TypeError):
            continue

    if len(cand_set) < 2:
        return ValidationResult(
            False,
            f"约束 2 校验失败：可变位置原子必须连接多个 (>=2) 候选虚线连接，"
            f"当前候选位点数量仅为 {len(cand_set)}"
        )

    # --- 约束 3：候选虚线连接指定的原子必须全部属于同一个母环 ---
    if rings is None:
        rings = get_rings_for_graph(atoms, bonds)

    if rings:
        same_ring_found = False
        for ring in rings:
            ring_set = set(ring)
            if cand_set.issubset(ring_set):
                same_ring_found = True
                break

        if not same_ring_found:
            return ValidationResult(
                False,
                f"约束 3 校验失败：候选虚线连接指定的原子 {sorted(list(cand_set))} 必须全部属于同一个母环结构"
            )

    return ValidationResult(True, "")


def validate_all_position_variations(
    atoms: List[Any],
    bonds: List[Any],
    position_variations: List[Any],
) -> Tuple[bool, str]:
    """批量校验所有可变位置基团"""
    if not position_variations:
        return True, ""

    rings = get_rings_for_graph(atoms, bonds)
    for idx, pv in enumerate(position_variations):
        ok, reason = validate_position_variation_atom(atoms, bonds, pv, rings=rings)
        if not ok:
            return False, f"第 {idx + 1} 个可变位置基团校验失败: {reason}"

    return True, ""
