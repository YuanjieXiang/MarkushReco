"""噪声片段过滤。

MolScribe 对图像噪声敏感，会在主结构外"幻觉"出孤立的小片段。假设每张图只有
一个分子结构：除主结构 + 可变位置取代基外，其余连通分量视为噪声。为保护
"主结构被 MolScribe 断成两段"的场景，只删除"严格小纯碳链"（单点 C 或 1-4 个
原子的纯碳线性链，无支链、无环）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

_MAX_CHAIN_ATOMS = 4
_CHARGE_CHARS = set("+-")


def _is_carbon_symbol(symbol: Any) -> bool:
    """去方括号/电荷规范化后是否仍为碳符号 (C/c/[CH2]/[C+]/CH3 等)。"""
    s = str(symbol).strip()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    if s in ("C", "c"):
        return True
    if not s.startswith("C"):
        return False
    return all(ch.isdigit() or ch in _CHARGE_CHARS or ch in "Hh" for ch in s[1:])


def _component_degrees(comp: List[int], bonds: List[Dict[str, Any]]):
    """返回 (分量内每个原子的度数 dict, 分量内键数)。"""
    idx_set = set(comp)
    deg = {i: 0 for i in comp}
    edge_count = 0
    for b in bonds:
        ep = b.get("endpoint_atoms")
        if ep is None:
            continue
        u, v = int(ep[0]), int(ep[1])
        if u in idx_set and v in idx_set:
            deg[u] += 1
            deg[v] += 1
            edge_count += 1
    # 自环 (u==v) 会使度数 +2、键数 +1, 导致 E==V-1 不成立, 该原子被保守保留。
    return deg, edge_count


def _is_small_pure_carbon_chain(comp: List[int], atoms: List[Dict[str, Any]],
                                bonds: List[Dict[str, Any]]) -> bool:
    """严格线性纯碳链判定: 1<=V<=4, 全碳, 每原子度数<=2, 无环(E==V-1)。

    单点 C (V=1, E=0) 满足条件。支链 (某碳度数 3) 与环 (E==V) 均不满足。
    """
    v = len(comp)
    if not (1 <= v <= _MAX_CHAIN_ATOMS):
        return False
    if not all(_is_carbon_symbol(a.get("atom_symbol"))
               for a in (atoms[i] for i in comp)):
        return False
    deg, edge_count = _component_degrees(comp, bonds)
    if any(d > 2 for d in deg.values()):
        return False
    return edge_count == v - 1


def _connected_components(atoms: List[Dict[str, Any]],
                          bonds: List[Dict[str, Any]]) -> List[List[int]]:
    """BFS 求连通分量，返回原子索引列表的列表。"""
    n = len(atoms)
    adj = [[] for _ in range(n)]
    for b in bonds:
        ep = b.get("endpoint_atoms")
        if ep is None:
            continue
        u, v = int(ep[0]), int(ep[1])
        if 0 <= u < n and 0 <= v < n:
            adj[u].append(v)
            adj[v].append(u)

    comps: List[List[int]] = []
    visited = [False] * n
    for i in range(n):
        if visited[i]:
            continue
        stack = [i]
        visited[i] = True
        nodes: List[int] = []
        while stack:
            cur = stack.pop()
            nodes.append(cur)
            for nb in adj[cur]:
                if not visited[nb]:
                    visited[nb] = True
                    stack.append(nb)
        comps.append(nodes)
    return comps


def filter_noise_fragments(mol_pred: Dict[str, Any],
                           position_variations: List[Dict[str, Any]]):
    """过滤噪声片段并同步重映射 position_variations 下标。

    规则:
      - 主结构 = 最大的、不含任何可变原子的连通分量。
      - 可变取代基分量 = 含 position_variation 的 anchor/branch_nodes 的分量。
      - 删除 = 其余分量中满足"严格小纯碳链"者; 其余一律保留。

    返回 (mol_pred, position_variations, debug)。
    debug = {"removed_atom_count", "removed_component_count", "removed_symbols"}。
    无候选删除时原样返回 (零额外开销)。
    """
    if not isinstance(mol_pred, dict):
        return mol_pred, position_variations, {}
    atoms: List[Dict[str, Any]] = mol_pred.get("atoms") or []
    bonds: List[Dict[str, Any]] = mol_pred.get("bonds") or []
    if not atoms:
        return mol_pred, position_variations, {}

    comps = _connected_components(atoms, bonds)

    variable_atoms = set()
    for pv in position_variations:
        anchor = pv.get("anchor_idx")
        if anchor is not None:
            variable_atoms.add(int(anchor))
        for b in pv.get("branch_nodes", []):
            variable_atoms.add(int(b))

    # 主结构 = 最大的非可变分量
    main_cid: Optional[int] = None
    main_size = -1
    for cid, comp in enumerate(comps):
        if any(i in variable_atoms for i in comp):
            continue
        if len(comp) > main_size:
            main_size = len(comp)
            main_cid = cid
    if main_cid is None:
        # 全为可变分量 (病态) → 不过滤
        return mol_pred, position_variations, {}

    keep = set(comps[main_cid])
    for cid, comp in enumerate(comps):
        if any(i in variable_atoms for i in comp):
            keep.update(comp)

    # 候选删除: 非主结构、非可变，且是严格小纯碳链
    dead = set()
    removed_symbols: List[str] = []
    for comp in comps:
        if all(i in keep for i in comp):
            continue
        if not _is_small_pure_carbon_chain(comp, atoms, bonds):
            continue
        dead.update(comp)
        removed_symbols.extend(str(atoms[i].get("atom_symbol", "?")) for i in comp)

    if not dead:
        return mol_pred, position_variations, {}

    # 紧凑化 atoms: 丢弃死原子, 构建 old_to_new
    old_to_new: Dict[int, int] = {}
    new_atoms: List[Dict[str, Any]] = []
    for i, a in enumerate(atoms):
        if i in dead:
            continue
        old_to_new[i] = len(new_atoms)
        new_atoms.append(a)
    mol_pred["atoms"] = new_atoms

    # 重写 bonds: 丢弃含死原子的键, 端点映射到新下标
    new_bonds: List[Dict[str, Any]] = []
    for b in bonds:
        ep = b.get("endpoint_atoms")
        if ep is None:
            continue
        u, v = int(ep[0]), int(ep[1])
        if u in dead or v in dead:
            continue
        nu, nv = old_to_new.get(u), old_to_new.get(v)
        if nu is None or nv is None:
            continue
        b["endpoint_atoms"] = (nu, nv) if isinstance(ep, tuple) else [nu, nv]
        new_bonds.append(b)
    mol_pred["bonds"] = new_bonds

    # 重映射 position_variations (anchor/branch/ring 均只指向保留原子)
    def _remap_idx_list(indices, mapping):
        out = []
        for i in indices or []:
            try:
                out.append(mapping[int(i)])
            except (KeyError, TypeError, ValueError):
                continue
        return out

    new_pv: List[Dict[str, Any]] = []
    for pv in position_variations:
        anchor = pv.get("anchor_idx")
        anchor_new = None
        if anchor is not None:
            try:
                anchor_new = old_to_new.get(int(anchor))
            except (TypeError, ValueError):
                anchor_new = None
        branch_new = _remap_idx_list(pv.get("branch_nodes", []), old_to_new)
        ring_new = _remap_idx_list(pv.get("ring_atoms", []), old_to_new)
        if anchor_new is None or not branch_new:
            continue  # 防御: 引用已消失原子 → 丢弃该变化条目
        pv["anchor_idx"] = anchor_new
        pv["branch_nodes"] = branch_new
        pv["ring_atoms"] = ring_new
        if "candidate_atoms" in pv:
            pv["candidate_atoms"] = _remap_idx_list(pv.get("candidate_atoms", []), old_to_new)
        new_pv.append(pv)

    debug = {
        "removed_atom_count": len(dead),
        "removed_component_count": len({cid for cid, comp in enumerate(comps)
                                        if any(i in dead for i in comp)}),
        "removed_symbols": "".join(removed_symbols),
    }
    return mol_pred, new_pv, debug
