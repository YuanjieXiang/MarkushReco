# -*- coding: utf-8 -*-
"""
MarkushReco - Molecular Graph to CXSMILES Converter.
Generates ChemAxon Extended SMILES (CXSMILES) supporting repeat units (Sg)
and variable position attachments (m: block).
"""

from __future__ import annotations
import logging
import re
from typing import Any, Dict, List, Optional
from rdkit import Chem
from rdkit import rdBase

from markushreco.chemistry.serialization.cxsmiles_helpers import (
    auto_fix_brackets,
    _is_markush_rgroup_label,
    _contains_rgroup,
    _normalize_atom_symbol,
    _is_valid_atom_token,
    _validate_formula_list,
    is_unresolvable_or_rgroup,
    _parse_superatom_repeat_variation,
    _try_expand_formula,
    _add_fragment_to_mol,
    _COMMON_SINGLE_ATOMS,
    _MARKUSH_FORCED_RLABEL,
    _RGROUP_VARIABLE_BASES,
)
from markushreco.chemistry.serialization.superatom_expander import (
    is_multi_attachment_superatom,
    get_superatom_spec,
    assign_external_bonds_by_geometry,
    expand_superatom_in_mol,
    extract_bond_endpoints,
    extract_atom_pos,
)

logger = logging.getLogger(__name__)


def convert_to_cxsmiles(
    prediction: Dict[str, Any],
    repeat_units: Optional[List[Any]] = None,
    position_variations: Optional[List[Any]] = None,
    attachment_points: Optional[List[Any]] = None,
    expand_superatoms: bool = True,
    b_as_element: bool = True,
    prune_placeholders: bool = True,
    connect_position_variations: bool = True,
) -> str:
    """
    外部调用的容错封装函数。
    调用内部的 _convert_to_cxsmiles，发生异常时记录日志并安全返回空字符串。
    """
    try:
        return _convert_to_cxsmiles(
            prediction,
            repeat_units=repeat_units or [],
            position_variations=position_variations or [],
            attachment_points=attachment_points,
            expand_superatoms=expand_superatoms,
            b_as_element=b_as_element,
            prune_placeholders=prune_placeholders,
            connect_position_variations=connect_position_variations,
        )
    except Exception as e:
        logger.error("convert_to_cxsmiles 发生异常, 返回空字符串: %s", e, exc_info=True)
        return ""


def _convert_to_cxsmiles(
    prediction: Dict[str, Any],
    repeat_units: List[Any],
    position_variations: List[Any],
    attachment_points: Optional[List[Any]] = None,
    expand_superatoms: bool = True,
    b_as_element: bool = True,
    prune_placeholders: bool = True,
    connect_position_variations: bool = True,
) -> str:
    """内部实际执行 CXSMILES 转换的核心实现。"""
    atoms = prediction.get('atoms', [])
    bonds = prediction.get('bonds', [])

    if prune_placeholders and position_variations:
        try:
            from markushreco.chemistry.variations.position_variation_prune import prune_position_variation_placeholders
            atoms, bonds, position_variations, _, repeat_units = prune_position_variation_placeholders(
                atoms,
                bonds,
                position_variations,
                repeat_units=repeat_units,
                attachment_points=attachment_points,
            )
        except Exception as e:
            logger.debug("prune_position_variation_placeholders in _convert_to_cxsmiles: %s", e)

    ap_label_by_orig_idx: Dict[int, str] = {}
    if attachment_points:
        for ap in attachment_points:
            idx = ap.get('atom_idx') if isinstance(ap, dict) else getattr(ap, 'atom_idx', None)
            if idx is None:
                continue
            label = (ap.get('label') if isinstance(ap, dict) else getattr(ap, 'label', None)) or '_AP'
            ap_label_by_orig_idx[int(idx)] = str(label)

    mol = Chem.RWMol()
    orig_to_main_idx: Dict[int, int] = {}
    orig_to_all_idx: Dict[int, List[int]] = {}
    bond_endpoint_remap: Dict[Tuple[int, int], int] = {}
    _superatom_repeat_units: List[Dict[str, Any]] = []

    # 2. 构建原子
    for i, a in enumerate(atoms):
        raw_symbol = str(a.get('symbol') or a.get('atom_symbol') or 'C').strip()
        raw_label = str(a.get('label') or '').strip()
        if raw_symbol in ('*', '[*]') and raw_label and raw_label.upper() not in ('*', '[*]', '_AP', '[_AP]', 'AP'):
            raw_symbol = raw_label
        repeat_var = _parse_superatom_repeat_variation(raw_symbol)
        if repeat_var is not None:
            inner_formula, subscript_label = repeat_var
            expanded_smi = _try_expand_formula(inner_formula) if not _is_markush_rgroup_label(inner_formula) else None
            if expanded_smi:
                all_new, ok = _add_fragment_to_mol(mol, expanded_smi, i, orig_to_main_idx, orig_to_all_idx)
                if ok:
                    _superatom_repeat_units.append({"rdkit_indices": all_new, "subscript_label": subscript_label})
                    continue

            atom = Chem.Atom("*")
            atom.SetProp("atomLabel", inner_formula)
            atom.SetIntProp("orig_idx", i)
            new_idx = mol.AddAtom(atom)
            orig_to_main_idx[i] = new_idx
            orig_to_all_idx[i] = [new_idx]
            _superatom_repeat_units.append({"rdkit_indices": [new_idx], "subscript_label": subscript_label})
            continue

        inner_symbol = raw_symbol[1:-1] if raw_symbol.startswith('[') and raw_symbol.endswith(']') else raw_symbol
        if inner_symbol.endswith('*') and inner_symbol[:-1].isdigit():
            inner_symbol = "R" + inner_symbol[:-1]

        m = re.match(r'^(\d+)(.+)$', inner_symbol)
        if m and _is_markush_rgroup_label(m.group(2)):
            inner_symbol = m.group(2)

        if i in ap_label_by_orig_idx:
            atom = Chem.Atom("*")
            atom.SetProp("atomLabel", ap_label_by_orig_idx[i])
            atom.SetIntProp("orig_idx", i)
            new_idx = mol.AddAtom(atom)
            orig_to_main_idx[i] = new_idx
            orig_to_all_idx[i] = [new_idx]
            continue

        if inner_symbol == "*":
            atom = Chem.Atom("*")
            atom.SetProp("atomLabel", "_AP")
            atom.SetIntProp("orig_idx", i)
            new_idx = mol.AddAtom(atom)
            orig_to_main_idx[i] = new_idx
            orig_to_all_idx[i] = [new_idx]
            continue

        if not (b_as_element and inner_symbol == "B") and _is_markush_rgroup_label(inner_symbol):
            atom = Chem.Atom("*")
            atom.SetProp("atomLabel", inner_symbol)
            atom.SetIntProp("orig_idx", i)
            new_idx = mol.AddAtom(atom)
            orig_to_main_idx[i] = new_idx
            orig_to_all_idx[i] = [new_idx]
            continue

        # 优先通过 RDKit 原生解析标准 SMILES 原子 (如 C, Cl, Br, O, N, [N+] 等)
        with rdBase.BlockLogs():
            try:
                atom = Chem.AtomFromSmiles(raw_symbol)
            except Exception:
                atom = None
        if atom is not None:
            chg_val = int(a.get("charge", 0) or 0)
            if chg_val != 0 and atom.GetFormalCharge() == 0:
                atom.SetFormalCharge(chg_val)
            atom.SetIntProp("orig_idx", i)
            new_idx = mol.AddAtom(atom)
            orig_to_main_idx[i] = new_idx
            orig_to_all_idx[i] = [new_idx]
            continue

        # 多连接点超原子展开 (例如 OSi 具有多个外接键)
        if expand_superatoms and is_multi_attachment_superatom(inner_symbol):
            spec = get_superatom_spec(inner_symbol)
            if spec:
                sub_indices = expand_superatom_in_mol(mol, i, spec, orig_to_main_idx, orig_to_all_idx)
                neighbor_items = []
                for b in bonds:
                    ep = extract_bond_endpoints(b)
                    if not ep:
                        continue
                    u, v = ep
                    if u == i and v != i:
                        nb_pos = extract_atom_pos(atoms[v]) if 0 <= v < len(atoms) else (0.0, 0.0)
                        neighbor_items.append((v, nb_pos))
                    elif v == i and u != i:
                        nb_pos = extract_atom_pos(atoms[u]) if 0 <= u < len(atoms) else (0.0, 0.0)
                        neighbor_items.append((u, nb_pos))

                superatom_pos = extract_atom_pos(a)
                allocations = assign_external_bonds_by_geometry(superatom_pos, neighbor_items, spec)
                for nb_idx, sub_idx in allocations.items():
                    target_rdkit_idx = sub_indices[sub_idx]
                    bond_endpoint_remap[(i, nb_idx)] = target_rdkit_idx
                continue

        expanded_smi = None
        if expand_superatoms:
            if not _contains_rgroup(inner_symbol):
                expanded_smi = _try_expand_formula(inner_symbol)
            else:
                m_single = re.match(r'^([A-Z][a-z]?)$', inner_symbol)
                if not m_single:
                    expanded_smi = _try_expand_formula(inner_symbol)
                    if expanded_smi:
                        frag = Chem.MolFromSmiles(expanded_smi)
                        if not (frag and frag.GetNumAtoms() == 1):
                            expanded_smi = None

        is_expanded = False
        if expanded_smi:
            all_new, ok = _add_fragment_to_mol(mol, expanded_smi, i, orig_to_main_idx, orig_to_all_idx)
            is_expanded = ok

        if not is_expanded:
            atom = Chem.Atom("*")
            atom.SetProp("atomLabel", inner_symbol)
            atom.SetIntProp("orig_idx", i)
            new_idx = mol.AddAtom(atom)
            orig_to_main_idx[i] = new_idx
            orig_to_all_idx[i] = [new_idx]

    # 3. 构建共价键
    for b in bonds:
        ep = extract_bond_endpoints(b)
        if ep is None or len(ep) < 2:
            continue
        u, v = ep[0], ep[1]
        u_new = bond_endpoint_remap.get((int(u), int(v)), orig_to_main_idx.get(int(u)))
        v_new = bond_endpoint_remap.get((int(v), int(u)), orig_to_main_idx.get(int(v)))
        if u_new is None or v_new is None or u_new == v_new:
            continue

        bond_type_str = str(b.get('bond_type', 'single') if isinstance(b, dict) else getattr(b, 'bond_type', 'single')).lower()
        if bond_type_str == 'double':
            bt = Chem.BondType.DOUBLE
        elif bond_type_str == 'triple':
            bt = Chem.BondType.TRIPLE
        elif bond_type_str == 'aromatic':
            bt = Chem.BondType.AROMATIC
        else:
            bt = Chem.BondType.SINGLE

        mol.AddBond(u_new, v_new, bt)
        if 'wedge' in bond_type_str or 'hash' in bond_type_str:
            b_obj = mol.GetBondBetweenAtoms(u_new, v_new)
            if b_obj is not None:
                if 'solid' in bond_type_str or bond_type_str == 'wedge':
                    b_obj.SetBondDir(Chem.BondDir.BEGINWEDGE)
                elif 'dash' in bond_type_str or 'hash' in bond_type_str:
                    b_obj.SetBondDir(Chem.BondDir.BEGINDASH)

    # 3.1 挂载 2D 坐标以感知立体手性
    conf = Chem.Conformer(mol.GetNumAtoms())
    has_coords = False
    for i, a in enumerate(atoms):
        main_idx = orig_to_main_idx.get(i)
        if main_idx is not None and main_idx < mol.GetNumAtoms():
            pos = extract_atom_pos(a) if isinstance(a, dict) else (0.0, 0.0)
            if pos != (0.0, 0.0):
                conf.SetAtomPosition(main_idx, (float(pos[0]) * 10.0, (1.0 - float(pos[1])) * 10.0, 0.0))
                has_coords = True
    if has_coords:
        mol.AddConformer(conf)

    # 4. 可选：为位置变异基团确保至少有一根代表性骨架键连接至候选环原子之一
    # ChemAxon / RDKit CXSMILES 规范要求：m: 扩展中的 anchor 必须在 SMILES 骨架中相连 (degree >= 1)
    if connect_position_variations:
        for pv in position_variations:
            anchor_orig_idx = pv.get('anchor_idx') if isinstance(pv, dict) else getattr(pv, 'anchor_idx', None)
            if anchor_orig_idx is None:
                continue
            anchor_new = orig_to_main_idx.get(int(anchor_orig_idx))
            if anchor_new is None:
                continue
            candidates = (pv.get('candidate_atoms') if isinstance(pv, dict) else getattr(pv, 'candidate_atoms', None)) or \
                         (pv.get('ring_atoms') if isinstance(pv, dict) else getattr(pv, 'ring_atoms', None)) or []
            if not candidates:
                continue
            has_conn = any(
                orig_to_main_idx.get(int(c)) is not None and
                mol.GetBondBetweenAtoms(anchor_new, orig_to_main_idx[int(c)]) is not None
                for c in candidates
            )
            if not has_conn:
                for c in candidates:
                    c_new = orig_to_main_idx.get(int(c))
                    if c_new is not None and c_new != anchor_new:
                        mol.AddBond(anchor_new, c_new, Chem.BondType.SINGLE)
                        break

    # 5. 处理频率变异 (Sg 结构)
    if repeat_units or _superatom_repeat_units:
        dummy_mol = Chem.MolFromSmiles("CC |Sg:n:0,1::ht|")
        template_sg = Chem.GetMolSubstanceGroups(dummy_mol)[0]

        for fv in repeat_units:
            sg = Chem.AddMolSubstanceGroup(mol, template_sg)
            mapped_inside = []
            ins = fv.get('inside_atoms', []) if isinstance(fv, dict) else getattr(fv, 'inside_atoms', [])
            for old_idx in ins:
                mapped_inside.extend(orig_to_all_idx.get(old_idx, []))
            sg.SetAtoms(mapped_inside)
            sg.SetProp("CONNECT", "ht")
            lbl = fv.get("subscript_label", "n") if isinstance(fv, dict) else getattr(fv, "subscript_label", "n")
            sg.SetProp("LABEL", str(lbl))

        for sr in _superatom_repeat_units:
            sg = Chem.AddMolSubstanceGroup(mol, template_sg)
            sg.SetAtoms(sr["rdkit_indices"])
            sg.SetProp("CONNECT", "ht")
            sg.SetProp("LABEL", str(sr["subscript_label"]))

    try:
        Chem.SanitizeMol(mol, sanitizeOps=Chem.SANITIZE_ALL ^ Chem.SANITIZE_KEKULIZE ^ Chem.SANITIZE_SETAROMATICITY)
        if mol.GetNumConformers() > 0:
            Chem.AssignChiralTypesFromBondDirs(mol)
            Chem.AssignStereochemistry(mol, force=True)
    except Exception as e:
        logger.debug("Chem.SanitizeMol failed: %s", e)
    finally:
        if mol.GetNumConformers() > 0:
            mol.RemoveAllConformers()

    # 6. 提取 m: 结构映射并生成 CXSMILES
    m_parts: List[str] = []
    if position_variations:
        try:
            Chem.MolToSmiles(mol)
            props_dict = mol.GetPropsAsDict(True, True)
            order_list = list(props_dict.get("_smilesAtomOutputOrder", []))
            if order_list:
                orig_to_smi: Dict[int, List[int]] = {}
                for smi_idx, rw_idx in enumerate(order_list):
                    atm = mol.GetAtomWithIdx(rw_idx)
                    if atm.HasProp("orig_idx"):
                        orig_to_smi.setdefault(atm.GetIntProp("orig_idx"), []).append(smi_idx)

                for pv in position_variations:
                    anchor_orig = pv.get('anchor_idx') if isinstance(pv, dict) else getattr(pv, 'anchor_idx', None)
                    if anchor_orig is None:
                        continue
                    target_ring_atoms = (pv.get('candidate_atoms') if isinstance(pv, dict) else getattr(pv, 'candidate_atoms', None)) or \
                                        (pv.get('ring_atoms') if isinstance(pv, dict) else getattr(pv, 'ring_atoms', None)) or []

                    anchor_smi = orig_to_smi.get(anchor_orig, [])
                    if not anchor_smi:
                        continue
                    anchor_smi_idx = anchor_smi[0]
                    ring_smi = []
                    for orig_idx in target_ring_atoms:
                        ring_smi.extend(orig_to_smi.get(orig_idx, []))
                    ring_smi = sorted(list(set(ring_smi)))
                    if ring_smi:
                        m_parts.append(f"m:{anchor_smi_idx}:{'.'.join(map(str, ring_smi))}")
        except Exception as e:
            logger.debug("Mapping Error (m: block): %s", e)

    for atm in mol.GetAtoms():
        if atm.HasProp("orig_idx"):
            atm.ClearProp("orig_idx")
        if atm.HasProp("dummyLabel"):
            atm.ClearProp("dummyLabel")

    base_cx_smi = Chem.MolToCXSmiles(mol)
    if m_parts:
        m_ext = ",".join(m_parts)
        if " |" in base_cx_smi:
            return base_cx_smi[:-1] + "," + m_ext + "|"
        return base_cx_smi + f" |{m_ext}|"
    return base_cx_smi