# -*- coding: utf-8 -*-
"""MarkushReco 领域模型契约与类型定义模块 (Schemas & Contracts).

提供非侵入式的强类型保障 (Non-intrusive TypedDicts & Data Contracts):
1. 完全 100% 原生兼容现有字典访问语法 (mol_pred["atoms"], unit["inside_atoms"], etc.)
2. 在 IDE (VSCode / PyCharm) 中提供一流的代码补全、类型提示与静态类型检查
3. 提供轻量级运行时契约校验辅助函数 (validate_mol_pred, validate_repeat_unit 等)
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

try:
    from typing import TypedDict
except ImportError:
    from typing_extensions import TypedDict  # type: ignore

logger = logging.getLogger(__name__)


# ==============================================================================
# 1. 核心拓扑与原子 / 化学键字典契约 (Atom & Bond Contracts)
# ==============================================================================

class AtomDict(TypedDict, total=False):
    """分子原子节点契约 (Atom Node Contract).

    兼顾底层 OCSR 模型预测输出、后处理阶段修饰以及下游格式转换。
    """
    id: int
    x: float
    y: float
    coords: Tuple[float, float]
    atom_symbol: str
    symbol: str
    charge: int
    label: Optional[str]
    is_attachment: bool
    is_attachment_point: bool
    attachment_point: bool
    is_variable: bool
    ocr_overridden: bool
    radical: Optional[int]
    valence: Optional[int]
    isotope: Optional[int]
    text: Optional[str]


class BondDict(TypedDict, total=False):
    """分子化学键边契约 (Bond Edge Contract).

    兼容多种端点表示与键型/键级定义。
    """
    id: int
    endpoint_atoms: Tuple[int, int]
    atom1: int
    atom2: int
    u: int
    v: int
    source: int
    target: int
    order: Union[int, float]
    type: Union[int, str]
    bond_type: Union[str, int]


class CrossingBondDict(TypedDict, total=False):
    """穿越括号的化学键信息 (Crossing Bond Contract)."""
    bond_idx: int
    inside_atom: int
    outside_atom: int
    bond_type: Union[str, int]
    endpoint_atoms: Tuple[int, int]


# ==============================================================================
# 2. Markush 结构特有领域对象 (Repeat Units, Position Variations, Attachment Points)
# ==============================================================================

class RepeatUnitDict(TypedDict, total=False):
    """重复单元 (聚合物/括号频率变化) 字典契约 (Repeat Unit Contract)."""
    pair_name: str
    group_id: int
    bracket_type: str
    bracket_box: Union[List[int], List[float], Tuple[float, ...]]
    rotated_box: List[List[int]]
    subscript_box: Optional[Union[List[int], List[float]]]
    subscript_label: str
    index_text: str
    alias: str
    inside_atoms: List[int]
    inner_atom_indices: List[int]
    atoms: List[int]
    internal_bonds: List[int]
    crossing_bonds: List[Union[CrossingBondDict, Dict[str, Any], Tuple[int, int]]]
    cross_bonds: List[Union[CrossingBondDict, Dict[str, Any], Tuple[int, int]]]
    display_rects: List[Any]


class PositionVariationDict(TypedDict, total=False):
    """位置可变基团 (Position Variation / Variable Attachment) 字典契约."""
    ring_id: int
    anchor_idx: int
    placeholder_atom_idx: int
    ring_atoms: List[int]
    ring_atom_indices: List[int]
    branch_nodes: List[int]
    substituent_atom_indices: List[int]
    candidate_atoms: List[int]
    bond_type: Union[str, int]
    _placeholder_pruned: bool


class AttachmentPointDict(TypedDict, total=False):
    """连接点 (Attachment Point / R-Group Connection) 字典契约."""
    atom_idx: int
    label: str
    polygon: Union[List[List[float]], Any]
    score: float
    box: List[float]


# ==============================================================================
# 3. 整图预测与中间状态载荷 (Prediction & Debug Contracts)
# ==============================================================================

class MolPredDict(TypedDict, total=False):
    """单张图像的 OCSR 预测结果字典契约 (Molecule Prediction Contract)."""
    atoms: List[AtomDict]
    bonds: List[BondDict]
    image_size: Tuple[int, int]
    image_shape: Tuple[int, ...]
    scale: float


class SubstituentDebugDict(TypedDict, total=False):
    """取代基检测与修复调试信息契约."""
    text_only_image: Any
    ocr_boxes: List[Any]
    replaced_atom_indices: List[int]
    repair_mode: str


# ==============================================================================
# 4. 评测目标格式契约 (MolRecBench Contracts)
# ==============================================================================

class MolRecBenchCarbonDict(TypedDict, total=False):
    """MolRecBench-Wild CARBON 拓扑评测字典契约."""
    id: str
    symbols: List[str]
    charges: List[Optional[int]]
    radicals: List[Optional[int]]
    valences: List[Optional[int]]
    isotopes: List[Optional[int]]
    attach_points: List[Optional[int]]
    coords: List[List[float]]
    bonds: List[List[int]]
    brackets: List[Dict[str, Any]]


class MolRecBenchSmilesRecord(TypedDict):
    """MolRecBench-Wild SMILES 评测输出记录契约."""
    id: str
    smiles: str


# ==============================================================================
# 5. 契约校验与辅助工具函数 (Validation & Extraction Helpers)
# ==============================================================================

def get_atom_symbol(atom: Union[AtomDict, Dict[str, Any]], default: str = "C") -> str:
    """安全提取原子的符号，兼容 atom_symbol 与 symbol 键。"""
    sym = atom.get("atom_symbol", atom.get("symbol", default))
    return str(sym) if sym is not None else default


def get_atom_coords(
    atom: Union[AtomDict, Dict[str, Any]],
    image_shape: Optional[Tuple[int, int]] = None,
) -> Tuple[float, float]:
    """安全提取原子的坐标 (x, y)。若提供 image_shape 且坐标归一化在 [0, 1]，则转换为绝对像素坐标。"""
    if "coords" in atom and isinstance(atom["coords"], (list, tuple)) and len(atom["coords"]) >= 2:
        x, y = float(atom["coords"][0]), float(atom["coords"][1])
    else:
        x = float(atom.get("x", 0.0))
        y = float(atom.get("y", 0.0))

    if image_shape is not None:
        h, w = float(image_shape[0]), float(image_shape[1])
        if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 and w > 1.0 and h > 1.0:
            return x * w, y * h
    return x, y


def get_bond_endpoints(bond: Union[BondDict, Dict[str, Any], Sequence[Any]]) -> Optional[Tuple[int, int]]:
    """安全提取化学键的端点 (u, v)。"""
    if isinstance(bond, dict):
        if "endpoint_atoms" in bond and isinstance(bond["endpoint_atoms"], (list, tuple)) and len(bond["endpoint_atoms"]) >= 2:
            u, v = bond["endpoint_atoms"][0], bond["endpoint_atoms"][1]
        else:
            u = bond.get("source", bond.get("u", bond.get("atom1")))
            v = bond.get("target", bond.get("v", bond.get("atom2")))
    elif isinstance(bond, (list, tuple)) and len(bond) >= 2:
        u, v = bond[0], bond[1]
    else:
        return None

    if u is None or v is None:
        return None
    try:
        return int(u), int(v)
    except (ValueError, TypeError):
        return None


def validate_mol_pred(
    mol_pred: Any,
    strict: bool = False,
) -> Tuple[bool, List[str]]:
    """轻量级快速校验 mol_pred 契约结构，排查坏数据或格式异常。

    :param mol_pred: 待检查的分子预测字典
    :param strict: 若为 True，在发现致命错误时直接抛出 ValueError
    :return: (is_valid, errors_list)
    """
    errors: List[str] = []

    if not isinstance(mol_pred, dict):
        errors.append(f"mol_pred 必须是 dict 类型，收到: {type(mol_pred)}")
        if strict:
            raise ValueError("; ".join(errors))
        return False, errors

    atoms = mol_pred.get("atoms")
    bonds = mol_pred.get("bonds")

    if atoms is None:
        errors.append("mol_pred 缺少必填键 'atoms'")
    elif not isinstance(atoms, list):
        errors.append(f"mol_pred['atoms'] 必须是 list 类型，收到: {type(atoms)}")

    if bonds is None:
        errors.append("mol_pred 缺少必填键 'bonds'")
    elif not isinstance(bonds, list):
        errors.append(f"mol_pred['bonds'] 必须是 list 类型，收到: {type(bonds)}")

    num_atoms = len(atoms) if isinstance(atoms, list) else 0

    # 校验原子格式
    if isinstance(atoms, list):
        for idx, a in enumerate(atoms):
            if not isinstance(a, dict):
                errors.append(f"atoms[{idx}] 必须是 dict 类型")
                continue
            has_x = "x" in a or "coords" in a
            has_y = "y" in a or "coords" in a
            if not (has_x and has_y):
                errors.append(f"atoms[{idx}] 缺少坐标定义 (需 'x','y' 或 'coords')")
            if "atom_symbol" not in a and "symbol" not in a:
                errors.append(f"atoms[{idx}] 缺少元素符号定义 (需 'atom_symbol' 或 'symbol')")

    # 校验化学键格式
    if isinstance(bonds, list):
        for idx, b in enumerate(bonds):
            ep = get_bond_endpoints(b)
            if ep is None:
                errors.append(f"bonds[{idx}] 无法解析化学键端点")
                continue
            u, v = ep
            if u < 0 or u >= num_atoms or v < 0 or v >= num_atoms:
                errors.append(f"bonds[{idx}] 端点索引越界: ({u}, {v})，原子总数为 {num_atoms}")

    is_valid = len(errors) == 0
    if not is_valid and strict:
        raise ValueError("; ".join(errors))
    return is_valid, errors


def validate_repeat_unit(
    unit: Any,
    num_atoms: Optional[int] = None,
) -> Tuple[bool, List[str]]:
    """校验单个 RepeatUnitDict 契约有效性。"""
    errors: List[str] = []
    if not isinstance(unit, dict):
        return False, [f"RepeatUnit 必须是 dict，收到 {type(unit)}"]

    inside = unit.get("inside_atoms", unit.get("atoms", unit.get("inner_atom_indices")))
    if inside is None or not isinstance(inside, (list, tuple, set)):
        errors.append("RepeatUnit 缺少内部原子列表 (需 'inside_atoms' 或 'atoms')")
    elif num_atoms is not None:
        for a_idx in inside:
            try:
                if int(a_idx) < 0 or int(a_idx) >= num_atoms:
                    errors.append(f"inside_atoms 中的索引越界: {a_idx} >= {num_atoms}")
            except (ValueError, TypeError):
                errors.append(f"无法将 inside_atom 转换为整型: {a_idx}")

    return len(errors) == 0, errors


def validate_position_variation(
    pv: Any,
    num_atoms: Optional[int] = None,
) -> Tuple[bool, List[str]]:
    """校验单个 PositionVariationDict 契约有效性。"""
    errors: List[str] = []
    if not isinstance(pv, dict):
        return False, [f"PositionVariation 必须是 dict，收到 {type(pv)}"]

    anchor = pv.get("anchor_idx", pv.get("placeholder_atom_idx"))
    if anchor is not None and num_atoms is not None:
        try:
            if int(anchor) < 0 or int(anchor) >= num_atoms:
                errors.append(f"anchor_idx 越界: {anchor} >= {num_atoms}")
        except (ValueError, TypeError):
            errors.append(f"无法将 anchor_idx 转换为整型: {anchor}")

    ring = pv.get("ring_atoms", pv.get("ring_atom_indices"))
    if ring is None or not isinstance(ring, (list, tuple, set)):
        errors.append("PositionVariation 缺少母环原子列表 (需 'ring_atoms')")

    return len(errors) == 0, errors


def clone_mol_pred(mol_pred: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """快速结构化克隆 mol_pred，完全避免 copy.deepcopy 的巨大反射与递归开销。

    对关键的 atoms/bonds 字典列表执行一层深度的 dict 复制，
    即可确保下游如 pred_normalize 等就地修改不会污染原始备份。
    """
    if mol_pred is None:
        return None
    cloned = dict(mol_pred)
    if "atoms" in mol_pred and mol_pred["atoms"] is not None:
        cloned["atoms"] = [dict(a) for a in mol_pred["atoms"]]
    if "bonds" in mol_pred and mol_pred["bonds"] is not None:
        cloned["bonds"] = [dict(b) for b in mol_pred["bonds"]]
    return cloned

